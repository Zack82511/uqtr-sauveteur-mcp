"""Serveur MCP local : horaire Agendrix (lecture seule) et feuilles de temps SAFIRH de l'UQTR, pour les
sauveteurs du CAPS (un seul contrat). Configuration : python configurer.py"""
import asyncio
import datetime
import json
import os
import re
from urllib.parse import urlparse

from mcp.server import MCPServer
from playwright.async_api import async_playwright

DATA = os.environ.get("UQTR_SAUVETEUR_DATA", os.path.join(os.path.expanduser("~"), ".uqtr-sauveteur"))
CONFIG = os.path.join(DATA, "config.json")
PAS_CONFIGURE = ("Pas encore configuré. Lance `python configurer.py` dans le dossier du projet (avec le Python de "
                 "son .venv) : une page web s'ouvre où l'utilisateur entre ses identifiants Agendrix et UQTR.")
MAX_CHARS = 30000


def config() -> dict:
    try:
        with open(CONFIG) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


_cfg = config()
AGENDRIX_EMAIL = _cfg.get("agendrix_email")
AGENDRIX_PASS = _cfg.get("agendrix_pass")
UQTR_EMAIL = _cfg.get("uqtr_email")
UQTR_PASS = _cfg.get("uqtr_pass")

mcp = MCPServer(
    "uqtr-sauveteur",
    instructions=(
        "Outils pour un sauveteur du CAPS (UQTR) : lire son horaire Agendrix et gérer ses feuilles de temps SAFIRH. "
        "Sois minutieux : pour savoir quoi déclarer, utilise uqtr_quarts_non_declares (il compare Agendrix et SAFIRH, "
        "exclut les quarts « Sur appel » déjà payés et arrondit au quart d'heure) ; montre la liste en tableau "
        "jour / heures et laisse l'utilisateur CHOISIR les jours à déclarer. N'appelle uqtr_valider puis uqtr_transmettre qu'après son accord explicite "
        "pour CETTE feuille ; ne transmets jamais de quarts qui n'ont pas encore eu lieu sans le lui signaler. Laisse "
        "les commentaires vides. Si un outil demande une VALIDATION MICROSOFT, donne le nombre à l'utilisateur "
        "dans ta réponse AVANT d'appeler uqtr_attendre_validation. L'utilisateur n'est pas informaticien : parle "
        "en français simple, sans jargon (pas de noms d'outils, de fichiers, de commandes ni de messages d'erreur "
        "bruts) ; dis ce que tu fais pour lui, par ex. « j'ai préparé ta feuille, elle n'est pas encore envoyée »."),
)
_lock = asyncio.Lock()
_page = None


def clean(text: str) -> str:
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:MAX_CHARS]


async def page():
    global _page
    if _page is None:
        os.makedirs(DATA, exist_ok=True)
        pw = await async_playwright().start()
        # Profil persistant : garde les connexions Agendrix et Microsoft entre les redémarrages.
        # shortcut: un seul serveur à la fois peut ouvrir ce profil ; à revoir si deux sessions IA le lancent ensemble
        ctx = await pw.chromium.launch_persistent_context(os.path.join(DATA, "profile"), headless=True, locale="fr-CA")
        _page = ctx.pages[0] if ctx.pages else await ctx.new_page()
    return _page


# ---------- Agendrix (lecture seule : uniquement les quarts de travail) ----------

_agendrix = None


async def agendrix_page():
    """Onglet Agendrix connecté, sur « Mon horaire »."""
    global _agendrix
    if not (AGENDRIX_EMAIL and AGENDRIX_PASS):
        raise RuntimeError(PAS_CONFIGURE)
    if _agendrix is None:
        _agendrix = await (await page()).context.new_page()  # même profil : les cookies Agendrix y sont gardés
    a = _agendrix
    await a.goto("https://app.agendrix.com/fr/connexion")
    await a.wait_for_load_state()
    if "/connexion" in a.url:
        try:  # bannière de cookies (apparaît après le chargement) : on refuse le non essentiel
            await a.locator(".cky-btn-reject:visible").first.click(timeout=8000)
            await a.locator(".cky-overlay").wait_for(state="hidden", timeout=5000)
        except Exception:
            pass
        await a.fill("input[type=email]", AGENDRIX_EMAIL)
        await a.fill("input[type=password]", AGENDRIX_PASS)
        if await a.locator("#remember-me").count():
            await a.locator("#remember-me").check(force=True)
        await a.get_by_role("button", name="Se connecter").click()
        await a.wait_for_url(lambda u: "/connexion" not in u, timeout=20000)
    if "/my/schedule" not in a.url:
        await a.goto(re.sub(r"(/o/[^/]+/).*", r"\1my/schedule/", a.url))
    await a.get_by_role("button", name=re.compile("Quarts à venir")).wait_for(timeout=20000)
    return a


async def agendrix_texte_semaine(a, cible: datetime.date, affichee: datetime.date) -> str:
    """Texte de l'horaire Agendrix de la semaine de `cible`, en partant de la semaine `affichee` à l'écran."""
    dim = lambda d: d - datetime.timedelta(days=(d.weekday() + 1) % 7)
    ecart = (dim(cible) - dim(affichee)).days // 7
    bouton = a.get_by_test_id("previous-week-button" if ecart < 0 else "next-week-button")
    async def jour_dimanche():
        m = re.search(r"Dim\.\s*(\d+)", await a.locator("main").inner_text())
        return m and int(m[1])
    for _ in range(abs(ecart)):  # un clic à la fois : attendre que le dimanche affiché change
        avant = await jour_dimanche()
        await bouton.click()
        for _ in range(40):
            await a.wait_for_timeout(250)
            if await jour_dimanche() not in (None, avant):
                break
    await a.wait_for_timeout(800)
    if await jour_dimanche() != dim(cible).day:
        raise RuntimeError(f"Agendrix n'affiche pas la semaine du {dim(cible)} ; réessaie.")
    texte = clean(await a.locator("main").inner_text())
    return texte.split("Planificateur de vacances", 1)[-1].strip()


JOURS_AGENDRIX = ["Dim.", "Lun.", "Mar.", "Mer.", "Jeu.", "Ven.", "Sam."]


def quarts_agendrix(texte: str, dim: datetime.date) -> list[dict]:
    """Quarts du texte d'une semaine Agendrix (dimanche `dim`) : date, début, fin, heures, sur_appel."""
    lignes = [l.strip() for l in texte.split("\n") if l.strip()]
    out, jour, i = [], None, 0
    while i < len(lignes):
        l = lignes[i]
        if l in JOURS_AGENDRIX:
            jour = dim + datetime.timedelta(days=JOURS_AGENDRIX.index(l))
            i += 3  # nom du jour, numéro, total du jour
            continue
        m = re.fullmatch(r"(\d\d):(\d\d)-", l)
        f = i + 1 < len(lignes) and re.fullmatch(r"(\d\d):(\d\d)", lignes[i + 1])
        if m and f and jour:
            minutes = int(f[1]) * 60 + int(f[2]) - int(m[1]) * 60 - int(m[2])
            minutes += 24 * 60 if minutes < 0 else 0  # quart qui finit après minuit
            j, appel = i + 2, False
            while j < len(lignes) and lignes[j] not in JOURS_AGENDRIX and not re.fullmatch(r"\d\d:\d\d-", lignes[j]):
                appel |= lignes[j] == "Sur appel"
                j += 1
            out.append({"date": jour.isoformat(), "debut": l[:-1], "fin": lignes[i + 1],
                        "heures": round(minutes / 60 * 4) / 4, "sur_appel": appel})  # au quart d'heure
            i = j
            continue
        i += 1
    return out


assert quarts_agendrix("Dim.\n1\n0h\nMer.\n4\n0h\n19:30-\n21:00\nCAPS\nSauveteur\nSur appel\nVen.\n6\n0h\n18:05-\n21:20\nCAPS\nSauveteur",
                       datetime.date(2026, 11, 1)) == [
    {"date": "2026-11-04", "debut": "19:30", "fin": "21:00", "heures": 1.5, "sur_appel": True},
    {"date": "2026-11-06", "debut": "18:05", "fin": "21:20", "heures": 3.25, "sur_appel": False}]


@mcp.tool()
async def agendrix_semaine(date: str) -> str:
    """Horaire Agendrix (lecture seule) de la semaine (dimanche à samedi) qui contient `date` (AAAA-MM-JJ),
    passée ou future : jours, heures, durée, lieu, poste. Utile pour remplir une feuille de temps ; pour savoir
    si ces quarts sont déjà déclarés ou payés, compare avec uqtr_heures_declarees. Un quart marqué « Sur appel »
    est un quart DÉJÀ PAYÉ (le CAPS le marque ainsi après la paie) : ne pas le redéclarer."""
    async def go():
        cible = datetime.date.fromisoformat(date)
        return await agendrix_texte_semaine(await agendrix_page(), cible, datetime.date.today())
    return await run_uqtr(go())


@mcp.tool()
async def agendrix_quarts() -> list[dict] | str:
    """Mes quarts de travail à venir dans Agendrix : date, heures, durée, lieu, poste, note du quart.
    Lecture seule ; ne donne accès à rien d'autre dans Agendrix."""
    async def go():
        a = await agendrix_page()
        await a.get_by_role("button", name=re.compile("Quarts à venir")).click()
        dialog = a.locator("[role=dialog]").filter(has=a.locator("[data-testid=shift-card]"))
        await dialog.locator("[data-testid=shift-card]").first.wait_for(timeout=15000)
        shifts = []
        for _ in range(50):  # 5 quarts par page
            texts = await dialog.locator("[data-testid=shift-card]").evaluate_all("cs => cs.map(c => c.innerText)")
            for t in texts:
                lines = [l.strip() for l in t.split("\n") if l.strip()]
                if len(lines) < 2:
                    continue
                heures, date, *rest = lines
                duree = next((l for l in rest if re.fullmatch(r"\d+h\d*", l)), None)
                autres = [l for l in rest if l != duree][1:]  # [0] = ton nom
                shifts.append({"date": date, "heures": heures, "duree": duree,
                               "lieu": autres[0] if autres else None, "poste": autres[1] if len(autres) > 1 else None,
                               "note": " ".join(autres[2:]) or None})
            m = re.search(r"(\d+)-(\d+) de (\d+)", await dialog.inner_text())
            if not m or int(m[2]) >= int(m[3]):
                break
            first = texts[0]
            await dialog.get_by_role("button", name="Suivant").click()
            await a.wait_for_function(
                "([sel, old]) => { const c = document.querySelector(sel); return c && c.innerText !== old; }",
                arg=["[role=dialog] [data-testid=shift-card]", first], timeout=10000)
        await a.keyboard.press("Escape")
        return shifts
    return await run_uqtr(go())


# ---------- UQTR / SAFIRH (feuilles de temps) ----------

SAFIRH_ENTREE = "https://oraprdnt.uqtr.uquebec.ca/portail/prlw004.afficher_recherche?owa_recherche=safir"
_uqtr = None
UQTR_COOKIES = os.path.join(DATA, "uqtr_cookies.json")


class NeedApproval(Exception):
    pass


async def uqtr_page():
    global _uqtr
    if not (UQTR_EMAIL and UQTR_PASS):
        raise RuntimeError(PAS_CONFIGURE)
    if _uqtr is None:
        ctx = (await page()).context
        if os.path.exists(UQTR_COOKIES):  # Chromium ne garde pas les cookies de session au redémarrage
            await ctx.add_cookies(json.load(open(UQTR_COOKIES)))
        _uqtr = await ctx.new_page()
    return _uqtr


async def microsoft_login(u):
    """Connexion Microsoft (Entra) de l'UQTR. Lève NeedApproval avec le nombre à taper dans Authenticator."""
    number = u.locator("#idRichContext_DisplaySign")
    for _ in range(45):
        # l'hôte seulement : l'adresse Microsoft contient « uqtr.uquebec.ca » dans son paramètre de retour
        if "microsoftonline" not in (urlparse(u.url).hostname or ""):
            return
        if await number.count() and (await number.inner_text()).strip():
            raise NeedApproval((await number.inner_text()).strip())
        if await u.locator("#KmsiCheckboxField, #KmsiDescription").count():
            await finish_kmsi(u)
            return
        if await u.locator("#passwordError, #usernameError").count():
            raise RuntimeError("Microsoft refuse la connexion : refais la configuration (python configurer.py).")
        tuile = u.locator("[role=button], [role=listitem], .table").filter(has_text=UQTR_EMAIL).first
        if await u.locator("input[name=loginfmt]:visible").count():
            await u.fill("input[name=loginfmt]", UQTR_EMAIL)
            await u.click("#idSIButton9")
        elif await u.locator("input[name=passwd]:visible").count():
            await u.fill("input[name=passwd]", UQTR_PASS)
            await u.click("#idSIButton9")
        elif await tuile.count() and await tuile.is_visible():  # « Choisir un compte »
            await tuile.click()
        else:
            await u.wait_for_timeout(1000)
            continue
        await u.wait_for_timeout(2000)
    raise RuntimeError("Connexion Microsoft bloquée sur : " + clean(await u.inner_text("body"))[:800])


async def finish_kmsi(u):
    """Page « Rester connecté ? » : oui, pour garder la session longtemps sur le serveur."""
    box = u.locator("#KmsiCheckboxField")
    if await box.count():
        await box.check(force=True)
    await u.click("#idSIButton9")
    await u.wait_for_url(lambda x: "microsoftonline" not in x, timeout=30000)


async def safirh(reessai=True):
    """SAFIRH connecté, sur « Mes feuilles de temps »."""
    u = await uqtr_page()
    if "safirh.uqtr.ca/ords" not in u.url or not await u.get_by_text("Déconnexion").count():
        await u.goto(SAFIRH_ENTREE)
        link = u.locator("a").filter(has_text=re.compile(r"^SAFIRH : Portail des employés\s*(\(nouvelle fenêtre\))?\s*$")).first
        if not await link.count():  # le lien employé n'apparaît qu'une fois connecté au portail
            await u.locator("a").filter(has_text=re.compile(r"^\s*Connexion\s*$")).first.click()
            await u.wait_for_load_state()
            if await u.locator("input[name=owa_cd_usager]").count():  # page d'authentification UQTR : identifiant
                await u.fill("input[name=owa_cd_usager]", UQTR_EMAIL)
                await u.locator("form[action*=casw001] input[type=submit]").click()
                await u.wait_for_load_state()
            if "login.microsoftonline.com" in u.url:
                await microsoft_login(u)
            await u.goto(SAFIRH_ENTREE)
        if not await link.count():
            raise RuntimeError("Lien SAFIRH introuvable. Page : " + u.url.split("?")[0] + "\n" + clean(await u.inner_text("body"))[:1200])
        await u.goto(await link.evaluate("a => a.href"))
        await u.wait_for_load_state()
        if "login.microsoftonline.com" in u.url:
            await microsoft_login(u)
        await u.wait_for_url(lambda x: "safirh.uqtr.ca/ords" in x, timeout=30000)
        cookies = [c for c in await u.context.cookies() if re.search(r"microsoftonline|uqtr", c["domain"])]
        with open(UQTR_COOKIES, "w") as fh:
            json.dump(cookies, fh)
        os.chmod(UQTR_COOKIES, 0o600)
    mes = u.locator("a").filter(has_text=re.compile(r"^\s*Mes feuilles de temps\s*$")).first
    if not await mes.count():  # pas de menu sur les autres pages : repasser par l'accueil
        try:
            await u.locator("a").filter(has_text=re.compile(r"^\s*Accueil\s*$")).first.click(timeout=10000)
            await u.wait_for_load_state()
        except Exception:
            pass
        if not await mes.count() and reessai:  # session SAFIRH expirée (page restée ouverte) : on repart de l'entrée
            await u.goto("about:blank")
            return await safirh(reessai=False)
    await mes.click()
    await u.wait_for_load_state()
    return u


async def run_uqtr(coro):
    async with _lock:
        try:
            return await coro
        except NeedApproval as e:
            return (f"VALIDATION MICROSOFT REQUISE : demande à l'utilisateur d'ouvrir Microsoft Authenticator et "
                    f"d'entrer le nombre {e} , puis appelle uqtr_attendre_validation.")
        except Exception as e:  # le SDK masque le message des exceptions : on le renvoie en texte pour l'IA
            return f"ERREUR : {e}"[:1500]


@mcp.tool()
async def uqtr_attendre_validation() -> str:
    """Après une VALIDATION MICROSOFT REQUISE : attend (jusqu'à 3 min) que l'utilisateur approuve dans Authenticator."""
    async def go():
        u = await uqtr_page()
        for _ in range(180):
            if "microsoftonline" not in u.url:
                return "Connecté à l'UQTR. Relance l'outil voulu."
            if await u.locator("#KmsiCheckboxField, #KmsiDescription").count():
                await finish_kmsi(u)
                return "Connecté à l'UQTR. Relance l'outil voulu."
            await u.wait_for_timeout(1000)
        return "Pas encore approuvé. Réessaie uqtr_attendre_validation après l'approbation, ou relance l'outil voulu."
    return await run_uqtr(go())


@mcp.tool()
async def uqtr_feuilles() -> list[dict] | str:
    """Mes feuilles de temps SAFIRH (UQTR) : période, numéro, type, état (ex. Officiel, Transmis au superviseur)."""
    async def go():
        u = await safirh()
        return await u.evaluate("""() => [...document.querySelectorAll('tr')]
            .filter(r => r.querySelector('a[href*="OUVRIR_ATF"]') && !r.querySelector('table'))
            .map(r => { const c = [...r.children].map(td => td.innerText.trim());
                return {periode: c[0], numero: c[1], type: c[2], etat: c[3], commentaire: c.slice(4).join(' ').trim() || null}; })""")
    return await run_uqtr(go())


@mcp.tool()
async def uqtr_feuille(numero: str) -> str:
    """Détail d'une feuille de temps SAFIRH (heures par jour, contrat, état) par son numéro (voir uqtr_feuilles)."""
    async def go():
        u = await safirh()
        if not await ouvrir_feuille(u, numero):
            return f"Feuille {numero} introuvable."
        return clean(await u.inner_text("body")).replace("Documentation - Réclamations de dépenses", "").strip()
    return await run_uqtr(go())


async def apex_click(u, label: str):
    """Clique un bouton/lien APEX par son texte (page ou dialogue en iframe), puis attend le chargement."""
    pat = re.compile(rf"^\s*{re.escape(label)}\s*$")
    for fr in [u.main_frame, *u.frames[1:]]:
        loc = fr.locator("a:visible, button:visible, input[type=button]:visible, input[type=submit]:visible").filter(has_text=pat)
        if await loc.count():
            await loc.first.click()
            await u.wait_for_load_state()
            await u.wait_for_timeout(1200)
            return
    raise ValueError(f"Bouton « {label} » introuvable sur : " + clean(await u.inner_text("body"))[:800])


async def body_safirh(u) -> str:
    return clean(await u.inner_text("body")).replace("Documentation - Réclamations de dépenses", "").strip()


async def ouvrir_feuille(u, numero: str) -> bool:
    row = u.locator("tr:not(:has(table))").filter(has_text=numero).filter(has=u.locator('a[href*="OUVRIR_ATF"]')).first
    if not await row.count():
        return False
    async with u.expect_navigation():
        await row.locator('a[href*="OUVRIR_ATF"]').first.click()
    await u.wait_for_load_state()
    return True


async def onglet_semaine(u, dim: str) -> bool:
    """Sur une feuille, affiche l'onglet « Semaine du <dim> » (seule la semaine active montre sa grille)."""
    tab = u.get_by_text(f"Semaine du {dim}", exact=True)
    if not await tab.count():
        return False
    await tab.first.click()
    await u.wait_for_load_state()
    await u.wait_for_timeout(1200)
    return True


def dimanche(d: datetime.date) -> datetime.date:
    return d - datetime.timedelta(days=(d.weekday() + 1) % 7)


async def heures_declarees(d0: datetime.date, d1: datetime.date) -> list[dict]:
    """Heures SAFIRH jour par jour entre d0 et d1 : date, heures, feuille, état de la feuille."""
    debut, fin = d0.isoformat(), d1.isoformat()
    u = await safirh()
    feuilles = await u.evaluate("""() => [...document.querySelectorAll('tr')]
        .filter(r => r.querySelector('a[href*="OUVRIR_ATF"]') && !r.querySelector('table'))
        .map(r => [...r.children].map(td => td.innerText.trim()))""")
    res = []
    for c in feuilles:
        m = re.search(r"Du (\d{4}-\d\d-\d\d) au (\d{4}-\d\d-\d\d)", c[0])
        if not m or m[2] < debut or m[1] > fin:
            continue
        u = await safirh()
        await ouvrir_feuille(u, c[1])
        semaines = re.findall(r"Semaine du (\d{4}-\d\d-\d\d)", await u.inner_text("body"))
        p0 = datetime.date.fromisoformat(m[1])
        for sem in dict.fromkeys(semaines):  # une semaine = un onglet ; seul l'onglet actif montre sa grille
            await onglet_semaine(u, sem)
            # date de chaque case = en-tête de sa colonne (« Vendredi 12-04 »)
            jours = await u.evaluate("""() => [...document.querySelectorAll('td[headers^=DTJQTE]')].map(td => {
                    const col = td.getAttribute('headers');
                    const th = td.closest('table').querySelector(`th[id="${col}"]`);
                    const md = th && /(\\d\\d)-(\\d\\d)/.exec(th.innerText);
                    const v = (td.querySelector('input') ? td.querySelector('input').value : td.innerText).trim();
                    return md && v && /^DTJQTE[1-7]$/.test(col) ? [+md[1], +md[2], v] : null;
                }).filter(Boolean)""")
            for mois, jr, v in jours:
                jour = datetime.date(p0.year + (mois < p0.month), mois, jr)  # période à cheval sur janvier
                deja = any(r["date"] == jour.isoformat() and r["feuille"] == c[1] for r in res)
                if d0 <= jour <= d1 and not deja:
                    res.append({"date": jour.isoformat(), "heures": float(v.replace(",", ".")),
                                "feuille": c[1], "etat": c[3]})
    return sorted(res, key=lambda r: r["date"])


@mcp.tool()
async def uqtr_heures_declarees(debut: str, fin: str) -> list[dict] | str:
    """Heures déjà déclarées dans SAFIRH, jour par jour, entre `debut` et `fin` (AAAA-MM-JJ, 10 semaines max),
    avec la feuille et son état. Pour savoir quels quarts restent à déclarer, utilise plutôt uqtr_quarts_non_declares.
    États : « Officiel » = approuvé et envoyé à la paie (payé) ; « Transmis au superviseur » = en attente
    d'approbation ; « Initial » ou « Formulaire de temps validé » = pas encore transmis. Dans Agendrix, les
    quarts payés sont marqués « Sur appel ». Un quart Agendrix sans
    heures ici n'a pas été déclaré, donc pas payé."""
    async def go():
        try:
            d0, d1 = datetime.date.fromisoformat(debut), datetime.date.fromisoformat(fin)
        except ValueError:
            return "Dates invalides : format AAAA-MM-JJ."
        if not 0 <= (d1 - d0).days <= 70:
            return "Intervalle invalide : fin après début, 10 semaines au maximum."
        return await heures_declarees(d0, d1) or "Aucune heure déclarée dans cet intervalle."
    return await run_uqtr(go())


PAIE_REF = datetime.date(2026, 11, 1)  # début de la période 2026-23 dans SAFIRH ; périodes de 14 jours


def periode_paie(d: datetime.date) -> tuple[datetime.date, datetime.date]:
    debut = PAIE_REF + datetime.timedelta(days=(d - PAIE_REF).days // 14 * 14)
    return debut, debut + datetime.timedelta(days=13)


assert periode_paie(datetime.date(2026, 11, 14)) == (datetime.date(2026, 11, 1), datetime.date(2026, 11, 14))
assert periode_paie(datetime.date(2026, 12, 10)) == (datetime.date(2026, 11, 29), datetime.date(2026, 12, 12))
assert periode_paie(datetime.date(2026, 10, 31))[0] == datetime.date(2026, 10, 18)


@mcp.tool()
def uqtr_periode_paie() -> dict:
    """Période de paie UQTR actuelle (celle qui contient aujourd'hui) et la précédente. Les périodes durent
    14 jours, du dimanche au samedi. On ne peut pas déclarer d'heures après la fin de la période actuelle."""
    auj = datetime.date.today()
    debut, fin = periode_paie(auj)
    p_debut, p_fin = periode_paie(debut - datetime.timedelta(days=1))
    return {"aujourdhui": auj.isoformat(), "actuelle": {"debut": debut.isoformat(), "fin": fin.isoformat()},
            "precedente": {"debut": p_debut.isoformat(), "fin": p_fin.isoformat()}}


def remarque_aujourdhui(qs: list[dict], maintenant: str | None = None) -> str | None:
    """Quart(s) d'aujourd'hui : pas commencé, en cours ou terminé, selon l'heure (HH:MM)."""
    h = maintenant or datetime.datetime.now().strftime("%H:%M")
    fin = max(q["fin"] for q in qs) if all(q["fin"] > q["debut"] for q in qs) else "24:00"  # fin après minuit
    if h < min(q["debut"] for q in qs):
        return "quart pas encore fait (aujourd'hui)"
    return "quart en cours" if h < fin else None


assert remarque_aujourdhui([{"debut": "18:05", "fin": "21:05"}], "12:00") == "quart pas encore fait (aujourd'hui)"
assert remarque_aujourdhui([{"debut": "18:05", "fin": "21:05"}], "19:00") == "quart en cours"
assert remarque_aujourdhui([{"debut": "18:05", "fin": "21:05"}], "21:30") is None
assert remarque_aujourdhui([{"debut": "22:00", "fin": "02:00"}], "23:30") == "quart en cours"

DECLARE = ("Transmis au superviseur", "Officiel")  # états où les heures sont déclarées pour de bon


async def non_declares(d0: datetime.date, d1: datetime.date) -> tuple[list[dict], list[str]]:
    """Compare Agendrix et SAFIRH entre d0 et d1 : (jours pas encore déclarés, jours « Sur appel » déjà payés)."""
    auj = datetime.date.today()
    p_fin = periode_paie(auj)[1]
    a = await agendrix_page()
    affichee, quarts = auj, []
    d = dimanche(d0)
    while d <= d1:
        quarts += quarts_agendrix(await agendrix_texte_semaine(a, d, affichee), d)
        affichee, d = d, d + datetime.timedelta(days=7)
    declare = await heures_declarees(d0, d1)
    res, sur_appel = [], []
    for jour in sorted({q["date"] for q in quarts if d0.isoformat() <= q["date"] <= d1.isoformat()}):
        qs = [q for q in quarts if q["date"] == jour]
        if all(q["sur_appel"] for q in qs):
            sur_appel.append(jour)
            continue
        a_payer = sum(q["heures"] for q in qs if not q["sur_appel"])
        ok = sum(r["heures"] for r in declare if r["date"] == jour and r["etat"] in DECLARE)
        if ok >= a_payer:
            continue
        date = datetime.date.fromisoformat(jour)
        res.append({
            "date": jour, "jour": JOURS_AGENDRIX[(date.weekday() + 1) % 7],
            "quarts": [f"{q['debut']}-{q['fin']}" + (" (sur appel)" if q["sur_appel"] else "") for q in qs],
            "heures_agendrix": a_payer, "deja_declare": ok, "a_declarer": a_payer - ok,
            "brouillon": [{"feuille": r["feuille"], "heures": r["heures"], "etat": r["etat"]}
                          for r in declare if r["date"] == jour and r["etat"] not in DECLARE],
            "remarque": "après la période de paie actuelle : pas encore déclarable" if date > p_fin else
                        "quart pas encore fait" if date > auj else
                        remarque_aujourdhui(qs) if date == auj else None})
    return res, sur_appel


@mcp.tool()
async def uqtr_quarts_non_declares(debut: str | None = None, fin: str | None = None) -> dict | str:
    """Quarts Agendrix PAS ENCORE DÉCLARÉS dans SAFIRH, jour par jour, entre `debut` et `fin` (AAAA-MM-JJ,
    10 semaines max ; par défaut : de la période de paie précédente à la fin de la période actuelle).
    Un jour est déclaré quand ses heures sont dans une feuille « Transmis au superviseur » ou « Officiel ».
    Les heures sont déjà au quart d'heure. Les quarts « Sur appel » (déjà payés) sont exclus et listés à part.
    `brouillon` = heures déjà dans une feuille pas encore transmise (« Initial », « Formulaire de temps validé »).
    Montre la liste à l'utilisateur et laisse-le CHOISIR quels jours déclarer ; ensuite uqtr_declarer avec ces dates
    seulement (le code reprend lui-même les heures d'Agendrix)."""
    async def go():
        auj = datetime.date.today()
        p_debut, p_fin = periode_paie(auj)
        try:
            d0 = datetime.date.fromisoformat(debut) if debut else periode_paie(p_debut - datetime.timedelta(days=1))[0]
            d1 = datetime.date.fromisoformat(fin) if fin else p_fin
        except ValueError:
            return "Dates invalides : format AAAA-MM-JJ."
        if not 0 <= (d1 - d0).days <= 70:
            return "Intervalle invalide : fin après début, 10 semaines au maximum."
        res, sur_appel = await non_declares(d0, d1)
        return {"du": d0.isoformat(), "au": d1.isoformat(),
                "periode_paie_actuelle": {"debut": p_debut.isoformat(), "fin": p_fin.isoformat()},
                "a_declarer": res, "total_heures": sum(r["a_declarer"] for r in res),
                "sur_appel_deja_payes": sur_appel}
    return await run_uqtr(go())


async def heures_a_declarer(jours: list[str], numero: str | None) -> list[tuple[datetime.date, float]] | str:
    """Heures Agendrix à déclarer pour ces dates (une semaine), ou la raison du refus."""
    try:
        dates = sorted({datetime.date.fromisoformat(d) for d in jours})
    except ValueError:
        return "Dates invalides : format AAAA-MM-JJ."
    if not dates or len({dimanche(d) for d in dates}) != 1:
        return "Donne au moins une date, toutes dans la même semaine (dimanche à samedi)."
    fin = periode_paie(datetime.date.today())[1]
    if dates[-1] > fin:
        return f"Refusé : {dates[-1]} est après la fin de la période de paie actuelle ({fin}). Voir uqtr_periode_paie."
    dim = dimanche(dates[0])
    res, sur_appel = await non_declares(dim, dim + datetime.timedelta(days=6))
    par_date = {r["date"]: r for r in res}
    refus, ok = [], []
    for d in dates:
        r = par_date.get(d.isoformat())
        autres = [b["feuille"] for b in (r or {}).get("brouillon", []) if b["feuille"] != numero]
        if d.isoformat() in sur_appel:
            refus.append(f"{d} : quart « Sur appel », déjà payé.")
        elif r is None:
            refus.append(f"{d} : aucun quart à déclarer (pas de quart dans Agendrix, ou déjà déclaré).")
        elif r["remarque"] in ("quart pas encore fait", "quart pas encore fait (aujourd'hui)", "quart en cours"):
            refus.append(f"{d} : {r['remarque']} ; à déclarer une fois terminé.")
        elif autres:
            refus.append(f"{d} : déjà en brouillon dans la feuille {', '.join(autres)} ; complète cette feuille (numero).")
        else:
            ok.append((d, r["a_declarer"]))
    if refus:
        return "Refusé, rien n'est enregistré :\n" + "\n".join(refus)
    for d, h in ok:  # garde-fou : Agendrix est arrondi au quart d'heure
        assert 0 < h <= 16 and h * 4 == round(h * 4), (d, h)
    return ok


@mcp.tool()
async def uqtr_declarer(dates: list[str], numero: str | None = None) -> str:
    """ÉTAPE 1/3 – Déclare dans SAFIRH les quarts Agendrix des `dates` choisies par l'utilisateur (AAAA-MM-JJ,
    toutes dans UNE semaine, dimanche à samedi) et ENREGISTRE un brouillon (état « Initial » : ni validé, ni
    transmis). Les heures ne se donnent pas : le code les prend dans Agendrix (au quart d'heure), comme
    uqtr_quarts_non_declares. Refuse une date sans quart, « Sur appel » (déjà payée), déjà déclarée, pas encore
    terminée ou après la période de paie actuelle. Sans `numero`, crée une nouvelle feuille ; avec `numero`,
    complète cette feuille. Montre le résultat à l'utilisateur et obtiens son accord avant uqtr_valider."""
    dates_choisies = dates

    async def go():
        dates = await heures_a_declarer(dates_choisies, numero)
        if isinstance(dates, str):
            return dates
        u = await safirh()
        first = dates[0][0].isoformat()
        assistant = True
        if numero:
            if not await ouvrir_feuille(u, numero):
                return f"Feuille {numero} introuvable."
            await onglet_semaine(u, dimanche(dates[0][0]).isoformat())
            if await u.locator(f'[id="DEB{first}1"]').count():
                assistant = False
            else:  # semaine pas encore présente sur la feuille (ex. 2e semaine de la période)
                await apex_click(u, "Ajouter temps")
        else:
            await apex_click(u, "Nouvelle feuille de temps")
        if assistant:
            cell = u.locator(f'td[data-date="{first}"]')
            for _ in range(12):  # navigue de mois en mois jusqu'à la date
                if await cell.count():
                    break
                shown = await u.locator("td[data-date]").first.get_attribute("data-date")
                await u.click(".fc-next-button" if first > shown else ".fc-prev-button")
                await u.wait_for_timeout(500)
            await cell.locator(".fc-daygrid-day-frame").click()  # vrai clic : le calendrier ignore les clics JavaScript
            await u.wait_for_timeout(800)
            if await u.input_value("#P501_T_DATE_DEBUT") != first:
                return "La date n'a pas pu être sélectionnée dans le calendrier."
            await apex_click(u, "Continuer")
            if not await u.locator("#P521_DTJQTE").count():
                return "Étape inattendue (choix de contrat ?), rien n'est enregistré :\n" + await body_safirh(u)
            await u.fill("#P521_DTJQTE", f"{dates[0][1]:.2f}".replace(".", ","))
            await apex_click(u, "Continuer")
        await onglet_semaine(u, dimanche(dates[0][0]).isoformat())  # l'assistant rouvre parfois une autre semaine
        for d, h in dates:  # grille de la semaine : une case par jour
            case = u.locator(f'[id="DEB{d.isoformat()}1"]')
            if not await case.count():
                return f"Pas de case pour {d} sur cette feuille (autre semaine ?). Rien d'autre n'a été enregistré :\n" + await body_safirh(u)
            await case.fill(f"{h:.2f}".replace(".", ","))
        await apex_click(u, "Enregistrer")
        saisi = ", ".join(f"{d} : {h:.2f} h" for d, h in dates)
        return f"BROUILLON ENREGISTRÉ (ni validé, ni transmis) – heures d'Agendrix saisies : {saisi}\n" + await body_safirh(u)
    return await run_uqtr(go())


@mcp.tool()
async def uqtr_valider(numero: str) -> str:
    """ÉTAPE 2/3 – Valide la feuille `numero` (« Valider et poursuivre » puis « Confirmer »). Elle n'est PAS
    transmise. N'appeler qu'après l'accord explicite de l'utilisateur sur les heures."""
    async def go():
        u = await safirh()
        if not await ouvrir_feuille(u, numero):
            return f"Feuille {numero} introuvable."
        await apex_click(u, "Valider et poursuivre")
        if await u.get_by_text(re.compile(r"^\s*Confirmer\s*$")).count():
            await apex_click(u, "Confirmer")
        return await body_safirh(u)
    return await run_uqtr(go())


@mcp.tool()
async def uqtr_transmettre(numero: str) -> str:
    """ÉTAPE 3/3 – Transmet au superviseur la feuille validée `numero` (voir uqtr_feuilles). Irréversible côté
    employé : n'appeler qu'après l'accord explicite de l'utilisateur pour CETTE feuille."""
    async def go():
        u = await safirh()
        if not await ouvrir_feuille(u, numero):
            return f"Feuille {numero} introuvable."
        await apex_click(u, "Transmettre au superviseur")
        if await u.get_by_text(re.compile(r"^\s*Confirmer\s*$")).count():
            await apex_click(u, "Confirmer")
        return await body_safirh(u)
    return await run_uqtr(go())



if __name__ == "__main__":
    mcp.run()  # stdio : lancé par Claude Code / Codex
