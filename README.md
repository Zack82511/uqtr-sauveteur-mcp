# Feuilles de temps sauveteur (UQTR) – assistant IA

Un outil pour les **sauveteurs du CAPS (UQTR)** qui ont **un seul contrat** : ton IA lit ton horaire
**Agendrix** et remplit tes **feuilles de temps SAFIRH**, en te demandant la permission avant de valider puis avant de transmettre.

## Installation (2 minutes, sans terminal)

1. Ouvre **Claude Code** ou **Codex**.
2. Colle ce message :
   > Installe ce projet pour moi en suivant son AGENTS.md : https://github.com/Zack82511/uqtr-sauveteur-mcp
3. Une page web s'ouvre : entre tes identifiants Agendrix et UQTR, puis clique **Enregistrer**.
4. Ouvre une nouvelle conversation et demande par exemple :
   « Quels quarts de la période de paie ne sont pas encore déclarés ? »

À la première connexion à l'UQTR, l'IA te donne un **nombre à entrer dans Microsoft Authenticator**.

## Ce que l'IA peut faire

- Lire tes quarts Agendrix, passés ou à venir (lecture seule).
- Voir tes feuilles SAFIRH et les heures déjà déclarées (brouillon, transmis, payé).
- Créer un brouillon de feuille de temps, puis la valider et la transmettre **seulement avec ton accord**.
- Refuser les dates après la période de paie actuelle.

## Sécurité

- Tes identifiants restent **sur ton ordinateur** (`~/.uqtr-sauveteur/config.json`, lisible par toi seul).
  Ils ne sont envoyés qu'à Agendrix et à l'UQTR.
- Outil non officiel, ni de l'UQTR ni d'Agendrix. Vérifie toujours tes feuilles avant de les transmettre.

## Pour l'agent IA

Clone ce dépôt dans le dossier personnel de l'utilisateur (`~/uqtr-sauveteur-mcp`), puis suis **AGENTS.md**.
