# Instructions pour l'agent IA (Claude Code, Codex…)

Ce projet est un serveur MCP **local** pour les sauveteurs du CAPS (UQTR) qui ont **un seul contrat** :
lire son horaire Agendrix et gérer ses feuilles de temps SAFIRH. Tu installes le projet pour l'utilisateur,
puis tu l'aides à remplir ses feuilles.

## Comment parler à l'utilisateur (très important)

L'utilisateur est un sauveteur, pas un informaticien. Parle comme à un collègue de travail, en français
simple, avec des phrases courtes.

- **Aucun jargon.** Ne dis jamais : dépôt, cloner, dépendances, Python, pip, Playwright, Chromium, MCP,
  serveur, script, terminal, commande, fichier, dossier caché, chemin, JSON, `.md`, `.py`, permissions,
  ni le nom d'un outil (`uqtr_feuilles`, `agendrix_quarts`…). Ne montre ni commande, ni chemin de fichier.
- **Dis ce que ça fait pour lui**, pas comment ça marche. Exemples :
  - au lieu de « je vais cloner le dépôt et installer mcp et playwright » →
    « Je vais installer l'outil sur ton ordinateur. Ça prend quelques minutes. »
  - au lieu de « config enregistrée dans ~/.uqtr-sauveteur/config.json » →
    « C'est enregistré. Tes mots de passe restent sur ton ordinateur. »
  - au lieu de « lance uqtr_periode_paie puis agendrix_quarts » →
    « Ouvre une nouvelle conversation et demande-moi par exemple : quels quarts ne sont pas encore déclarés ? »
  - au lieu de « uqtr_declarer a enregistré un brouillon » → « J'ai préparé ta feuille de temps, elle n'est
    pas encore envoyée. »
- **Si quelque chose échoue**, n'affiche pas le message d'erreur : explique en une phrase ce qui bloque et
  ce que tu vas essayer. Ne demande à l'utilisateur que ce qu'il peut faire lui-même (ouvrir une page,
  entrer un nombre dans Authenticator, dire oui ou non).
- Ne lui demande jamais de taper de commandes : fais-les toi-même.

## Installation (fais chaque étape, vérifie qu'elle a marché avant la suivante)

`<DOSSIER>` = chemin absolu de ce projet.

**Sous Windows** (PowerShell) :
- remplace `python3` par `py -3` : sous Windows, `python3` ouvre souvent le Microsoft Store au lieu de Python ;
- remplace `.venv/bin/python` par `.venv\Scripts\python.exe`, aussi dans les commandes `mcp add` ;
- si `git` n'est pas installé, télécharge et décompresse le projet sans lui :
  `Invoke-WebRequest https://github.com/Zack82511/uqtr-sauveteur-mcp/archive/refs/heads/main.zip -OutFile p.zip; Expand-Archive p.zip $HOME; Rename-Item $HOME\uqtr-sauveteur-mcp-main uqtr-sauveteur-mcp` ;
  la mise à jour se fait alors de la même façon, en gardant le dossier `.venv`.

1. **Python 3.10 ou plus.** `python3 --version` (Windows : `py -3 --version`). S'il manque ou est trop
   vieux, dis à l'utilisateur de l'installer depuis https://www.python.org/downloads/ (Windows : cocher
   « Add python.exe to PATH »), puis réessaie.
2. **Environnement et dépendances**, dans `<DOSSIER>` :
   ```
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   .venv/bin/python -m playwright install chromium
   ```
   **C'est normal que la dernière commande soit lente.** Les paquets Python s'installent en quelques
   secondes, mais Chromium est un navigateur complet (environ 100 à 150 Mo) : son téléchargement peut
   prendre plusieurs minutes, sans rien afficher pendant un moment. Ce n'est pas un blocage : donne-lui un
   long délai (10 minutes) ou lance-la en arrière-plan, et ne l'annule pas. Préviens l'utilisateur en mots
   simples : « J'installe le navigateur que l'outil utilise, ça peut prendre quelques minutes. »
3. **Configuration : page web.** Lance `.venv/bin/python configurer.py` **en arrière-plan**. La commande
   ouvre une page dans le navigateur et affiche son adresse. Dis à l'utilisateur :
   « Une page vient de s'ouvrir dans ton navigateur : entre tes identifiants Agendrix et UQTR, puis clique
   Enregistrer. » Si la page ne s'est pas ouverte, donne-lui l'adresse affichée. Attends la ligne
   `CONFIGURATION ENREGISTRÉE` (la commande se termine alors). Ne lis jamais et ne répète jamais les mots de
   passe ; ne les demande pas dans le chat : ils passent seulement par cette page.
4. **Enregistrer le serveur MCP** dans le client de l'utilisateur (chemins absolus) :
   - Claude Code : `claude mcp add --scope user uqtr-sauveteur -- "<DOSSIER>/.venv/bin/python" "<DOSSIER>/server.py"`
   - Codex : `codex mcp add uqtr-sauveteur -- "<DOSSIER>/.venv/bin/python" "<DOSSIER>/server.py"`
   - Autre client : donne la commande `"<DOSSIER>/.venv/bin/python" "<DOSSIER>/server.py"` (transport stdio).
5. **Fin de l'installation.** Dis à l'utilisateur, en mots simples : « C'est installé ! Ouvre une nouvelle
   conversation (ou redémarre l'application), puis demande-moi par exemple : quels quarts ne sont pas encore
   déclarés ? La première fois, je te donnerai un nombre à entrer dans Microsoft Authenticator. »
6. **Premier usage** (dans la nouvelle conversation) : vérifie toi-même que tout répond (période de paie,
   horaire Agendrix, feuilles SAFIRH) avant de répondre à sa question. Pour la validation Microsoft, donne
   le nombre à l'utilisateur **dans ton message**, puis attends son approbation (3 min max).

Changer ses identifiants plus tard : relancer l'étape 3. Les données sont dans `~/.uqtr-sauveteur/`
(config, cookies, profil du navigateur) ; ne supprime pas ce dossier sans le demander.

## Règles d'utilisation (à suivre à chaque fois)

- **Sois minutieux.** Pour savoir quoi déclarer, utilise `uqtr_quarts_non_declares` : il compare Agendrix et
  SAFIRH pour toi et donne, jour par jour, les quarts pas encore déclarés (absents des feuilles « Transmis au
  superviseur » ou « Officiel »), déjà arrondis au quart d'heure. Les quarts « Sur appel » (déjà payés) sont
  exclus. Montre cette liste à l'utilisateur en tableau et **laisse-le choisir** les jours à déclarer. Signale
  les remarques (quart pas encore fait, quart d'aujourd'hui) et les heures déjà en brouillon dans une feuille.
  Ne déclare jamais deux fois le même jour.
- **Tu ne donnes jamais d'heures.** `uqtr_declarer` reçoit seulement les **dates** choisies par l'utilisateur
  et prend lui-même les heures dans Agendrix (au quart d'heure). **Une semaine (dimanche → samedi) par appel.**
  Il refuse : une date sans quart, un quart « Sur appel », un jour déjà déclaré, un quart pas encore terminé,
  une date après la période de paie actuelle, ou un jour déjà en brouillon dans une autre feuille. Dans ce
  dernier cas, complète cette feuille en passant son `numero`. Explique un refus en mots simples.
- **Montre toujours un tableau** jour / heures / source à l'utilisateur et fais-le vérifier.
- **Demande la permission** avant `uqtr_valider`, puis **demande-la de nouveau** avant `uqtr_transmettre`,
  en nommant la feuille (numéro, période, total d'heures). Une feuille transmise ne peut plus être corrigée
  par l'employé. Signale-le si des quarts n'ont pas encore eu lieu : mieux vaut transmettre après le dernier
  quart de la période (date limite : mercredi midi de la semaine de paie).
- **Laisse les commentaires vides.**
- Si un outil répond « Étape inattendue (choix de contrat ?) », arrête-toi : l'utilisateur a plusieurs
  contrats, ce qui n'est pas encore pris en charge. Rien n'a été enregistré.
- Agendrix est en **lecture seule** : ne tente rien d'autre que lire l'horaire.
