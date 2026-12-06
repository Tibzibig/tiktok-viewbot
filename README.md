# TikTool

Outil personnel de statistiques TikTok.

TikTool est un outil personnel pour consulter les **vraies** statistiques TikTok
(vues, likes, commentaires, partages, abonnés) via les **API officielles** de TikTok.

- Aucun mot de passe TikTok n'est demandé ni stocké.
- Aucune fausse vue, aucun faux like ou abonné n'est envoyé.
- Aucun service tiers : l'outil ne contacte que `tiktok.com` et `open.tiktokapis.com`.

## Installation

Python 3.10 ou plus récent.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows : .venv\Scripts\activate
pip install -r requirements.txt
```

## Lancement

```bash
python -m tiktool                  # interface sur http://127.0.0.1:8000
python -m tiktool --mobile         # aussi accessible depuis ton téléphone (même Wi-Fi)
python -m tiktool analyze --video "https://vm.tiktok.com/…" --profile @pseudo
```

Avec `--mobile`, l'adresse à ouvrir sur le téléphone s'affiche dans le terminal.
Dans le navigateur du téléphone, « Ajouter à l'écran d'accueil » installe TikTool
comme une application. N'utilise `--mobile` que sur un Wi-Fi de confiance.

## Ce que tu obtiens

| Situation | Informations affichées |
|---|---|
| Sans compte connecté | Aperçu public : titre, auteur, miniature (API oEmbed) |
| Compte connecté, ta propre vidéo | Vues, likes, commentaires, partages |
| Compte connecté, ton propre profil | Abonnés, abonnements, likes reçus, nombre de vidéos |
| Vidéo ou profil de quelqu'un d'autre | Aperçu public seulement : l'API officielle ne donne les compteurs qu'à leur propriétaire |

L'onglet **Mes vidéos** liste tes vidéos récentes avec leurs statistiques.

## Connecter ton compte TikTok (API officielle)

1. Crée un compte développeur sur <https://developers.tiktok.com> et une application.
2. Ajoute les produits **Login Kit** et **Display API**, avec les autorisations
   `user.info.basic`, `user.info.profile`, `user.info.stats` et `video.list`.
3. Déclare l'URL de redirection, par exemple `http://127.0.0.1:8000/auth/callback`.
   Si TikTok exige une adresse en HTTPS, utilise un tunnel HTTPS vers ton ordinateur
   et reporte la même adresse dans les réglages de TikTool.
4. Dans TikTool, onglet **Réglages**, saisis le *client key*, le *client secret* et
   l'URL de redirection, puis clique sur **Connecter mon compte TikTok**.
5. Tu te connectes sur le site de TikTok et tu acceptes : TikTool reçoit un jeton
   d'accès en lecture, que tu peux retirer à tout moment (bouton **Déconnecter**,
   ou depuis les paramètres de ton compte TikTok).

Selon le statut de ton application, TikTok peut demander une validation avant
d'autoriser certaines permissions.

Plutôt que d'écrire les secrets dans `config.json`, tu peux utiliser les variables
d'environnement `TIKTOOL_CLIENT_KEY` et `TIKTOOL_CLIENT_SECRET`.

## Configuration

Tous les réglages se modifient dans l'onglet **Réglages**, ou dans `config.json`
(modèle : `config.example.json`) : thème, délai des requêtes, nouvelles tentatives,
taille de l'historique, adresse, port et niveau du journal.

## Données locales

Tout est rangé dans le dossier `data/` (ignoré par Git) :

- `history.db` : historique des analyses (SQLite) ;
- `tokens.json` : jetons de connexion TikTok (lisibles par toi seul) ;
- `logs/tiktool.log` : journal, avec les jetons et secrets masqués ;
- `secret_key` : clé de session de l'interface.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Les tests simulent les réponses de TikTok : ils n'envoient aucune requête réelle.

## Organisation du code

```
tiktool/
  __main__.py          lancement (interface web ou terminal)
  web.py               interface Flask, CSRF, en-têtes de sécurité
  service.py           analyse d'une vidéo et d'un profil, en parallèle
  links.py             lecture des liens et pseudos, résolution des liens courts
  http.py              requêtes avec délai max., nouvelles tentatives, Retry-After
  providers/oembed.py  aperçu public officiel
  providers/display_api.py  connexion OAuth et statistiques officielles
  history.py           historique SQLite
  config.py            configuration validée
  logging_setup.py     journaux (fichier + console colorée)
  templates/, static/  pages, style mobile, manifeste d'application
tests/                 tests automatisés
```

## Ancien bot archivé

Le script d'origine (`archive/main.py`) est gardé uniquement comme sauvegarde.
Il envoyait de fausses vues, likes, abonnés et partages via un service tiers
(zefame-free.com), ce qui enfreint les règles de TikTok. **Ne le lance pas.**
TikTool n'en dépend pas et ne l'importe nulle part.
