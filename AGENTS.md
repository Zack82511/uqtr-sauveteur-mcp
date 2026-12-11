# Instructions pour l'agent IA (Claude Code, Codex…)

Ce projet est un serveur MCP **local** pour les sauveteurs du CAPS (UQTR) qui ont **un seul contrat** :
lire son horaire Agendrix et gérer ses feuilles de temps SAFIRH. Tu installes le projet pour l'utilisateur,
puis tu l'aides à remplir ses feuilles. L'utilisateur n'est pas développeur : parle-lui simplement, en
français, et ne lui demande pas de taper de commandes. Fais-les toi-même.

## Installation (fais chaque étape, vérifie qu'elle a marché avant la suivante)

`<DOSSIER>` = chemin absolu de ce projet. Sous Windows, remplace `.venv/bin/python` par `.venv\Scripts\python.exe`.

1. **Python 3.10 ou plus.** `python3 --version` (Windows : `py -3 --version`). S'il manque ou est trop
   vieux, dis à l'utilisateur de l'installer depuis https://www.python.org/downloads/ (Windows : cocher
   « Add python.exe to PATH »), puis réessaie.
2. **Environnement et dépendances**, dans `<DOSSIER>` :
   ```
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   .venv/bin/python -m playwright install chromium
   ```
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
5. **Redémarrage.** Dis à l'utilisateur de démarrer une nouvelle conversation (ou de redémarrer l'app) pour
   que les outils apparaissent.
6. **Premier test** (dans la nouvelle conversation) : `uqtr_periode_paie`, puis `agendrix_quarts`, puis
   `uqtr_feuilles`. La première connexion UQTR demande une **validation Microsoft** : donne à l'utilisateur
   le nombre renvoyé par l'outil **dans ton message**, puis appelle `uqtr_attendre_validation` (3 min max).

Changer ses identifiants plus tard : relancer l'étape 3. Les données sont dans `~/.uqtr-sauveteur/`
(config, cookies, profil du navigateur) ; ne supprime pas ce dossier sans le demander.

## Règles d'utilisation (à suivre à chaque fois)

- **Sois minutieux.** Avant de déclarer des heures, lis **les deux** sources pour la période :
  `agendrix_semaine` (quarts prévus) et `uqtr_heures_declarees` (heures déjà dans SAFIRH). Un quart marqué
  « Sur appel » dans Agendrix est **déjà payé** : ne le redéclare pas. Ne déclare jamais deux fois le même jour.
- **Heures en quarts d'heure** : 2 h 15 = 2.25 ; 3 h 30 = 3.5 ; 45 min = 0.75. Calcule à partir des heures
  de début et de fin du quart, et additionne les quarts d'une même journée.
- `uqtr_declarer` : **une semaine (dimanche → samedi) par appel**. Il refuse les dates après la période de
  paie actuelle (`uqtr_periode_paie`). Pour ajouter une semaine à une feuille existante, passe son `numero`.
- **Montre toujours un tableau** jour / heures / source à l'utilisateur et fais-le vérifier.
- **Demande la permission** avant `uqtr_valider`, puis **demande-la de nouveau** avant `uqtr_transmettre`,
  en nommant la feuille (numéro, période, total d'heures). Une feuille transmise ne peut plus être corrigée
  par l'employé. Signale-le si des quarts n'ont pas encore eu lieu : mieux vaut transmettre après le dernier
  quart de la période (date limite : mercredi midi de la semaine de paie).
- **Laisse les commentaires vides.**
- Si un outil répond « Étape inattendue (choix de contrat ?) », arrête-toi : l'utilisateur a plusieurs
  contrats, ce qui n'est pas encore pris en charge. Rien n'a été enregistré.
- Agendrix est en **lecture seule** : ne tente rien d'autre que lire l'horaire.
