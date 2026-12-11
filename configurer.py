"""Page web locale pour entrer ses identifiants Agendrix et UQTR. Ouvre le navigateur, attend l'envoi du
formulaire, enregistre ~/.uqtr-sauveteur/config.json (lisible par toi seul), puis s'arrête."""
import html
import json
import os
import secrets
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

DATA = os.environ.get("UQTR_SAUVETEUR_DATA", os.path.join(os.path.expanduser("~"), ".uqtr-sauveteur"))
CONFIG = os.path.join(DATA, "config.json")
TOKEN = secrets.token_urlsafe(16)  # seule la page ouverte par ce script peut envoyer le formulaire
CHAMPS = ["agendrix_email", "agendrix_pass", "uqtr_email", "uqtr_pass"]


def lire() -> dict:
    try:
        with open(CONFIG) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def ecrire(cfg: dict):
    os.makedirs(DATA, exist_ok=True)
    fd = os.open(CONFIG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f)


def valider(form: dict, ancien: dict) -> tuple[dict, list[str]]:
    """Fusionne le formulaire avec l'ancienne config (mot de passe vide = garder l'ancien)."""
    cfg, erreurs = dict(ancien), []
    for c in CHAMPS:
        v = form.get(c, "").strip() if c.endswith("email") else form.get(c, "")
        if v:
            cfg[c] = v
    for c, nom in [("agendrix_email", "Courriel Agendrix"), ("agendrix_pass", "Mot de passe Agendrix"),
                   ("uqtr_email", "Courriel UQTR"), ("uqtr_pass", "Mot de passe UQTR")]:
        if not cfg.get(c):
            erreurs.append(f"{nom} manquant.")
    if cfg.get("uqtr_email") and not cfg["uqtr_email"].lower().endswith("@uqtr.ca"):
        erreurs.append("Le courriel UQTR doit finir par @uqtr.ca.")
    if form.get("sauveteur") != "oui":
        erreurs.append("Cet outil est pour l'instant réservé aux sauveteurs du CAPS avec un seul contrat.")
    return cfg, erreurs


assert valider({"agendrix_email": "a@b.c", "agendrix_pass": "x", "uqtr_email": "p.n@uqtr.ca",
                "uqtr_pass": "y", "sauveteur": "oui"}, {})[1] == []
assert valider({"uqtr_email": "p.n@uqtr.ca", "sauveteur": "oui"},
               {"agendrix_email": "a", "agendrix_pass": "x", "uqtr_pass": "y"})[1] == []
assert len(valider({}, {})[1]) == 5


def page(cfg: dict, erreurs: list[str] = (), ok: bool = False) -> str:
    e = lambda k: html.escape(cfg.get(k, ""), quote=True)
    deja = lambda k: "(déjà enregistré : laisse vide pour le garder)" if cfg.get(k) else ""
    if ok:
        corps = """<h1>C'est enregistré ✔</h1>
        <p>Tes identifiants sont sur ton ordinateur seulement, dans un fichier lisible par toi seul.</p>
        <p><strong>Tu peux fermer cette page et retourner dans ton IA.</strong></p>"""
    else:
        err = "".join(f"<li>{html.escape(x)}</li>" for x in erreurs)
        corps = f"""<h1>Configuration – feuilles de temps sauveteur</h1>
        <p>Ces identifiants restent sur ton ordinateur. L'IA s'en sert pour lire ton horaire Agendrix et
        remplir tes feuilles de temps SAFIRH. Elle te demandera toujours avant de transmettre une feuille.</p>
        {f'<ul class="err" role="alert">{err}</ul>' if err else ''}
        <form method="post" action="/{TOKEN}">
          <fieldset><legend>Agendrix</legend>
            <label for="ae">Courriel</label>
            <input id="ae" name="agendrix_email" type="email" autocomplete="username" value="{e('agendrix_email')}" required>
            <label for="ap">Mot de passe <small>{deja('agendrix_pass')}</small></label>
            <input id="ap" name="agendrix_pass" type="password" autocomplete="current-password" {'' if cfg.get('agendrix_pass') else 'required'}>
          </fieldset>
          <fieldset><legend>UQTR (compte Microsoft)</legend>
            <label for="ue">Courriel UQTR</label>
            <input id="ue" name="uqtr_email" type="email" placeholder="prenom.nom@uqtr.ca" value="{e('uqtr_email')}" required>
            <label for="up">Mot de passe <small>{deja('uqtr_pass')}</small></label>
            <input id="up" name="uqtr_pass" type="password" {'' if cfg.get('uqtr_pass') else 'required'}>
            <p class="aide">À la première utilisation, l'IA te donnera un nombre à entrer dans Microsoft Authenticator.</p>
          </fieldset>
          <label class="case"><input type="checkbox" name="sauveteur" value="oui" required>
            Je suis sauveteur au CAPS et j'ai un seul contrat dans SAFIRH.</label>
          <button type="submit">Enregistrer</button>
        </form>"""
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Configuration sauveteur</title>
<style>
 body{{font:16px/1.5 system-ui,sans-serif;max-width:34rem;margin:2rem auto;padding:0 1rem;color:#1b1b1b}}
 h1{{font-size:1.4rem}} fieldset{{border:1px solid #ccc;border-radius:8px;margin:0 0 1rem;padding:.5rem 1rem 1rem}}
 legend{{font-weight:600}} label{{display:block;margin-top:.75rem}} small,.aide{{color:#555}}
 input[type=email],input[type=password]{{width:100%;box-sizing:border-box;padding:.5rem;font:inherit;border:1px solid #888;border-radius:6px}}
 .case{{display:flex;gap:.5rem;align-items:flex-start;margin:1rem 0}}
 button{{font:inherit;font-weight:600;padding:.6rem 1.4rem;border:0;border-radius:6px;background:#0b5;color:#fff;cursor:pointer}}
 button:focus,input:focus{{outline:3px solid #06c;outline-offset:2px}} .err{{color:#a00}}
</style></head><body>{corps}</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def envoyer(self, code: int, contenu: str):
        b = contenu.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path != f"/{TOKEN}":
            return self.envoyer(404, "Introuvable")
        self.envoyer(200, page(lire()))

    def do_POST(self):
        if self.path != f"/{TOKEN}":
            return self.envoyer(404, "Introuvable")
        n = min(int(self.headers.get("Content-Length", 0)), 10000)
        form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(n).decode()).items()}
        cfg, erreurs = valider(form, lire())
        if erreurs:
            return self.envoyer(400, page(cfg, erreurs))
        ecrire(cfg)
        self.envoyer(200, page(cfg, ok=True))
        print("CONFIGURATION ENREGISTRÉE dans", CONFIG, flush=True)
        threading.Thread(target=self.server.shutdown).start()

    def log_message(self, *args):  # pas de journal : rien de sensible dans le terminal
        pass


if __name__ == "__main__":
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{srv.server_address[1]}/{TOKEN}"
    print("Page de configuration :", url, flush=True)
    webbrowser.open(url)
    srv.serve_forever()
