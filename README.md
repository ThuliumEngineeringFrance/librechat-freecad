# LibreChat FreeCAD

**Phase 0 — boîte de démonstration fixe (20 × 15 × 10 mm).** L’agent donne accès depuis le chat à trois téléchargements, sans envoyer les fichiers au modèle : **STL** pour le trancheur (le format n’encode pas les unités ; importer en millimètres), **STEP** pour l’échange CAO et **FCStd** pour l’édition paramétrique dans FreeCAD. Il ne s’agit pas de pièces jointes natives LibreChat. La [génération paramétrique](#générer-une-pièce-paramétrique-hors-de-librechat) est disponible en local et via MCP. En Docker, le [partage temporaire](#partager-et-renouveler-les-liens-docker-optionnel) permet de télécharger les pièces générées depuis le chat.

## Installation native dans LibreChat, sans Docker ni nouveau proxy

Pour une installation LibreChat native qui prend en charge les [Agent Plugins](https://www.librechat.ai/docs/configuration/agent_plugins) (chargement présent dans `v0.8.9`). Exécuter la commande depuis la racine du LibreChat déjà compilé, avec le compte qui le fait tourner et peut écrire dans ses dossiers. Sur Debian, installer `git`, `python3` (3.10+) et `python3-venv` s’ils ne sont pas déjà présents.

Après publication de l’installateur dans le dépôt, remplacer `PROPRIETAIRE` par le propriétaire GitHub :

```sh
(set -e; tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' EXIT; git clone --depth 1 https://github.com/PROPRIETAIRE/librechat-freecad.git "$tmp"; sh "$tmp/deploy/native/install-plugin.sh")
```

Depuis un clone du plugin, `sh deploy/native/install-plugin.sh /chemin/vers/LibreChat` installe le même paquet. L’installateur utilise `./plugin` par défaut. Si LibreChat utilise un `DEPLOYMENT_PLUGINS_DIR` personnalisé, transmettre la même variable à la commande. Le script ne modifie ni `librechat.yaml`, ni le proxy et n’installe pas FreeCAD.

Redémarrer LibreChat avec la méthode habituelle. Dans l’Agent Builder, ajouter `freecad3d` → `get_demo_downloads` et la Skill `freecad-3d`, puis demander : « Donne-moi les trois liens directs de téléchargement de la boîte FreeCAD de démonstration. » L’agent affiche un lien **STL**, un lien **STEP** et un lien **FCStd** dans la réponse. Si le navigateur ouvre un fichier au lieu de le télécharger, demander la page de secours (champ `download_page`), dont les liens forcent le téléchargement côté navigateur. Ces fichiers publics ne sont pas des pièces jointes natives ; ne jamais mettre de fichiers privés dans `client/dist/librechat-freecad-demo/`. Relancer l’installateur après une mise à jour ou une recompilation qui efface `client/dist`.

Le serveur MCP utilise `stdio`, sans port ni URL à renseigner. Les fichiers sont servis par le serveur statique déjà intégré à LibreChat, pas par `127.0.0.1` côté navigateur. Ce mode ne dépend pas des MCP Apps : sur `v0.8.9`, leur iframe n’autorise pas les téléchargements directs et l’activation de leur sandbox demande une origine distincte.

## Repli : service HTTP séparé sur un VPS Linux, sans Docker

Prérequis : Linux avec `systemd`, Git, Python 3.10+ avec `venv`, OpenSSL et un reverse proxy HTTPS. Si LibreChat et le service MCP tournent sur le même VPS, réutiliser le domaine de LibreChat sous le préfixe `/freecad` ; aucun sous-domaine supplémentaire n’est nécessaire. Sur Debian/Ubuntu, `sudo apt install git python3 python3-venv openssl curl` installe les prérequis. **Ni Docker ni FreeCAD ne sont nécessaires** : les trois exports sont fournis dans `deploy/native/demo/`.

1. **Installer depuis GitHub en une commande**, avec un compte Linux non-root. Remplacer `PROPRIETAIRE` par le propriétaire du dépôt indiqué par **Code → HTTPS** sur GitHub, et `chat.example.com` par le domaine de LibreChat. Garder `/freecad`, sans ajouter `/mcp` :

   ```sh
   (set -e; tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' EXIT; git clone --depth 1 https://github.com/PROPRIETAIRE/librechat-freecad.git "$tmp"; FREECAD_PUBLIC_URL=https://chat.example.com/freecad sh "$tmp/deploy/native/install.sh" --start)
   ```

   La commande utilise la branche par défaut de GitHub et supprime le clone temporaire. Elle installe et démarre le service `systemd` utilisateur. Relancer la même commande met à jour le service sans écraser `~/.config/librechat-freecad/service.env`, qui contient le domaine et la clé MCP. Ne pas partager cette clé. Si tu passes d’un sous-domaine à `/freecad`, modifie `FREECAD_PUBLIC_URL` dans ce fichier avant de redémarrer : la réinstallation ne change pas une configuration existante. Depuis un clone existant, `FREECAD_PUBLIC_URL=https://chat.example.com/freecad sh deploy/native/install.sh --start` fait la même installation sans recloner.

2. Vérifier que `curl -fsS http://127.0.0.1:8000/freecad/healthz` répond `ok`. En cas d’erreur, consulter `journalctl --user -u librechat-freecad.service -n 50`. Pour que le service reste actif après déconnexion et démarre au redémarrage du VPS, exécuter `sudo loginctl enable-linger "$(id -un)"`. Après un changement de configuration, lancer `systemctl --user restart librechat-freecad.service`.

3. Dans le bloc HTTPS existant de LibreChat, ajouter une règle pour `/freecad/*`. Exemple avec Caddy, **sans** `handle_path` (le service attend le préfixe) :

   ```caddyfile
   handle /freecad/* {
       reverse_proxy 127.0.0.1:8000
   }
   ```

   Conserver la route de LibreChat pour les autres chemins. Le proxy doit être sur le même hôte que le service et conserver le chemin, `Host` et `Authorization`. Vérifier que `https://chat.example.com/freecad/healthz` répond `ok`. Ne pas exposer le port `8000` : `127.0.0.1` est la cible du proxy, pas l’adresse de téléchargement à donner au navigateur. Si le port est occupé, ajouter `FREECAD_BIND_PORT=8766` à `service.env`, relancer le service et adapter la cible du proxy et l’URL de vérification locale. Un sous-domaine dédié reste possible en configurant `FREECAD_PUBLIC_URL` sans préfixe et en routant tout ce sous-domaine vers le service.

4. Dans LibreChat : **MCP Settings → Add MCP**, nom `FreeCAD Demo`, transport **Streamable HTTPS**, URL `https://chat.example.com/freecad/mcp`, authentification **API Key → Bearer** et clé générée à l’étape 1. Si ton instance ne permet pas l’ajout par l’interface, suivre la section `librechat.yaml` ci-dessous.
5. Dans l’Agent Builder, ajouter `get_demo_downloads` et demander : « Donne-moi les liens STL, STEP et FCStd de la boîte de démonstration. » Cliquer sur chaque lien pour vérifier le téléchargement. La Skill du dépôt n’est pas nécessaire pour ce mode.

La clé protège les appels MCP, mais pas les trois fichiers de démonstration, qui sont publics. Ce service ne génère pas encore de pièce à la demande et ne doit pas héberger de fichiers privés.

### Si l’ajout MCP n’est pas disponible dans l’interface

Fusionner cette entrée dans le `librechat.yaml` existant, fournir la même valeur `FREECAD_MCP_TOKEN` à l’environnement du service LibreChat (pas seulement à celui de FreeCAD), puis redémarrer LibreChat :

```yaml
mcpServers:
  freecad3d:
    type: streamable-http
    url: https://chat.example.com/freecad/mcp
    requiresOAuth: false
    apiKey:
      source: admin
      authorization_type: bearer
      key: '${FREECAD_MCP_TOKEN}'
```

Si LibreChat applique une liste de domaines MCP autorisés, y ajouter le domaine choisi. Ne pas désactiver les contrôles réseau globalement.

## Alternative : installation avec Docker Compose

Prérequis : VPS Linux `x86_64` avec Docker et le plugin Compose, dépôt à jour, et un sous-domaine HTTPS dédié (par exemple `cad.example.com`) pointant vers le VPS. Aucune modification de l’image LibreChat n’est requise. Le premier build télécharge FreeCAD pour générer et relire les trois exports ; l’image qui tourne ensuite ne contient pas FreeCAD.

1. Dans le dossier du dépôt sur le VPS :

   ```sh
   cp -n .env.example .env
   chmod 600 .env
   openssl rand -hex 32
   ```

   Dans `.env`, renseigner `FREECAD_PUBLIC_URL` avec ton origine HTTPS (sans chemin) et `FREECAD_MCP_TOKEN` avec la valeur générée. Ne pas committer ce fichier ni coller la clé dans le chat.

2. Construire et démarrer le service :

   ```sh
   docker compose up -d --build --wait
   curl -fsS http://127.0.0.1:8765/healthz
   ```

3. Dans le reverse proxy qui termine TLS, router le sous-domaine vers `127.0.0.1:8765` et conserver le nom d’hôte et l’en-tête `Authorization`. Exemple **si Caddy tourne directement sur le VPS**, à ajouter à sa configuration existante après avoir remplacé le domaine :

   ```caddyfile
   cad.example.com {
       reverse_proxy 127.0.0.1:8765
   }
   ```

   Si le proxy est lui-même en conteneur, son `127.0.0.1` n’est pas celui du VPS. Mets le proxy et `freecad-demo` sur un réseau Docker commun et utilise `freecad-demo:8000` comme cible, sans publier le port sur Internet. Vérifie ensuite `https://cad.example.com/healthz` (`ok` attendu) et `/mcp` sans clé (`401` attendu).

4. Enregistrer le serveur MCP à `https://cad.example.com/mcp` (adapter le domaine) et ajouter l’outil à l’agent comme aux étapes 4 et 5 de l’installation native.
5. Dans l’Agent Builder, ajouter `get_demo_downloads` et demander : « Donne-moi les liens STL, STEP et FCStd de la boîte de démonstration. » La Skill du dépôt est facultative pour ce mode. Cliquer sur chaque lien pour vérifier le téléchargement.

**Limite de cette démo VPS :** la clé protège les appels MCP, mais les trois fichiers fixes de démonstration sont publics. Ce service ne génère pas de pièce à la demande et ne doit jamais héberger de fichiers privés. Pour arrêter la démo : `docker compose down` depuis le dossier du dépôt.

## Développement local : générer et vérifier les exports sous Linux

Utiliser un Python capable d’importer `FreeCAD`, `Part`, `Mesh` et `MeshPart`. Le test a été exécuté sous Ubuntu WSL avec FreeCAD 26.3 et Python 3.12 depuis conda-forge. Depuis la racine du dépôt, dans un shell Linux où `micromamba activate` est configuré :

```sh
micromamba create -n librechat-cad --override-channels -c conda-forge python=3.12 freecad=26.3
micromamba activate librechat-cad
env -u DISPLAY -u WAYLAND_DISPLAY PYTHONPATH="$CONDA_PREFIX/lib" \
  python -m worker demo-data/demo
```

Le paquet conda-forge Linux place `FreeCAD.so` dans `lib/`, d’où le `PYTHONPATH` explicite. Charger `worker.smoke_box` comme module évite la réinitialisation des noms globaux de `__main__` observée au premier import de FreeCAD dans ce runtime.

Le script n’importe pas `FreeCADGui`. Il relit les trois fichiers, vérifie les dimensions, le solide STEP et la fermeture du STL. Il modifie également une cote après réouverture du FCStd et vérifie le recalcul sans modifier le fichier d’origine. Le dossier de sortie ne doit pas exister ; il n’est publié qu’après validation des exports.

### Générer une pièce paramétrique hors de LibreChat

Avec le même environnement Python/FreeCAD que ci-dessus, créer un fichier `request.json` contenant par exemple :

```json
{
  "shape": "plate_with_holes",
  "units": "mm",
  "parameters": {
    "length": 100,
    "width": 60,
    "thickness": 5,
    "hole_diameter": 5,
    "edge_offset_x": 10,
    "edge_offset_y": 15
  }
}
```

```sh
env -u DISPLAY -u WAYLAND_DISPLAY PYTHONPATH="$CONDA_PREFIX/lib" \
  python -m worker model-data/plaque --request request.json
```

Autres formes : `box` (`length`, `width`, `height`) et `cylinder` (`diameter`, `height`). Les unités `mm`, `cm` et `in` sont converties en millimètres. Chaque cote doit être comprise entre 0,1 et 1 000 mm après conversion. La plaque exige au moins 0,1 mm de matière entre les trous et entre chaque trou et le bord. Dans le FCStd, les cotes du brut et les paramètres de perçage de la plaque sont éditables sur l’objet `Blank`.

Le dossier de sortie doit être absent. Il reçoit `model.FCStd`, `model.step` et `model.stl` uniquement après relecture et validation. Importer le STL en millimètres. Garder `model-data/` hors des répertoires statiques publics de LibreChat : ce mode en ligne de commande ne fournit pas d’URL de téléchargement.

Pour valider le worker avec FreeCAD dans ce même environnement :

```sh
env -u DISPLAY -u WAYLAND_DISPLAY PYTHONPATH="$CONDA_PREFIX/lib" \
  python -m unittest discover -s tests -p test_freecad_worker.py
```

### Relier le worker à l’agent (pilote Linux)

À réserver à un LibreChat de confiance : le socket autorise la génération et utilise un quota commun, sans identité utilisateur ni isolation par projet. Ne pas activer le pilote sur une instance partagée non maîtrisée. Le worker tourne sur l’hôte avec FreeCAD, sous un compte non privilégié ; le conteneur LibreChat n’a besoin ni de FreeCAD, ni d’un nouveau port, domaine ou proxy. Ne jamais monter le répertoire des modèles dans LibreChat. Le mode de partage facultatif monte un répertoire distinct qui ne contient que les copies à partager.

**LibreChat Docker Compose (démo déjà installée) :** le script `deploy/docker/install-worker.sh` configure un socket systemd persistant, teste FreeCAD sur l’hôte, met à jour le plugin et recrée uniquement `api`. Il ajoute le fichier `docker-compose.freecad-worker.yaml` et conserve le Compose principal, l’override et le reste de `mcp.json`. Il demande `sudo` pour installer les unités systemd et le groupe du socket. Il ne télécharge pas FreeCAD : il faut un Python capable d’importer `FreeCAD`, `Part`, `Mesh` et `MeshPart` (voir l’environnement conda-forge ci-dessus). Exécuter la commande **sans sudo**, depuis un clone permanent sur le VPS, avec cet environnement activé :

```sh
FREECAD_PYTHON="$(command -v python)" FREECAD_PYTHONPATH="$CONDA_PREFIX/lib" \
  sh deploy/docker/install-worker.sh "$HOME/librechat"
```

Si le `python3` système sait déjà importer ces modules sans `PYTHONPATH`, lancer simplement `sh deploy/docker/install-worker.sh "$HOME/librechat"`. Le worker démarre à la demande et stocke les exports sous `/var/lib/librechat-freecad-worker` sur l’hôte. Les journaux sont disponibles avec `sudo journalctl -u librechat-freecad-worker.service -n 50`.

**Important :** pour les futures commandes Compose qui recréent `api`, conserver les trois fichiers. Depuis le dossier LibreChat :

```sh
docker compose -f docker-compose.yml -f docker-compose.override.yaml \
  -f docker-compose.freecad-worker.yaml ps
```

Pour mettre à jour, avancer le clone du plugin avec `git pull --ff-only` puis relancer le script. Ne pas supprimer le clone : c’est le répertoire de travail du service.

**Démarrage manuel (natif ou développement) :** depuis la racine du dépôt, avec l’environnement FreeCAD actif et un dossier Linux (pas un montage Windows sous WSL) :

```sh
install -d -m 700 "$HOME/.local/share/librechat-freecad/sockets"
env -u DISPLAY -u WAYLAND_DISPLAY PYTHONPATH="$CONDA_PREFIX/lib" \
  python -m worker.socket_service \
  "$HOME/.local/share/librechat-freecad/sockets/worker.sock" \
  "$HOME/.local/share/librechat-freecad/models"
```

La commande tourne au premier plan. Après arrêt, si `worker.sock` subsiste, le retirer uniquement après avoir confirmé que le service ne tourne plus. Les modèles restent sur l’hôte sous `models/`, un dossier par identifiant renvoyé. Limites du pilote : une génération à la fois, 25 s de calcul, 32 modèles conservés et 16 Mio d’exports par modèle. Il n’y a pas encore de purge automatique ; l’opérateur supprime les dossiers des modèles dont il n’a plus besoin. En production, superviser le worker et fixer aussi des limites système de mémoire et de disque.

- **LibreChat natif** : renseigner `FREECAD_WORKER_SOCKET` dans l’objet `env` de `mcp.json` avec le chemin absolu du socket. Le compte LibreChat doit pouvoir joindre le socket.
- **LibreChat Docker** : monter le répertoire `sockets` en lecture seule dans `api` (par exemple sous `/run/freecad-worker`) et renseigner `FREECAD_WORKER_SOCKET` dans l’objet `env` de `mcp.json` avec `/run/freecad-worker/worker.sock`. Le compte effectif de l’API doit pouvoir traverser le dossier et se connecter au socket ; si les comptes diffèrent, utiliser un groupe dédié sur le dossier et le socket (`0660`), sans rendre le socket accessible à tous. Conserver les réglages MCP et les montages de la démo existants. Appliquer le montage en recréant uniquement le service `api`.

Après redémarrage, ajouter `generate_model` à l’agent et garder la Skill `freecad-3d`. Exemple : « Génère un cylindre de 25 mm de diamètre et de 40 mm de haut. » L’agent doit confirmer les cotes et l’identifiant. Sans `FREECAD_WORKER_SOCKET`, le plugin continue de ne proposer que `get_demo_downloads`.

#### Soumettre, relire et modifier un script CAO

Dans l’Agent Builder, ajouter `build_cad_script` et `get_cad_script`. Le premier reçoit le texte complet d’un script en syntaxe Python restreinte (3 000 octets, 16 opérations au plus). Le worker interprète les opérations autorisées ; il n’exécute pas le texte comme du Python. Toutes les cotes sont en millimètres. Chaque ligne affecte une forme à un nom unique ; le dernier nom doit être `result`. Les commentaires sont conservés. Exemple : un volume de maison en A de 100 × 100 mm au sol, haut de 120 mm :

```python
# Volume extérieur de la maison
result = prism('xz', [(0, 0), (100, 0), (50, 120)], 100)
```

Opérations : `box(longueur, largeur, hauteur)`, `cylinder(diamètre, hauteur)`, `prism(plan, points, longueur)` (`xy`, `xz` ou `yz`, extrusion sur l’axe positif restant), `move(forme, dx, dy, dz)`, `cut(forme, outil)` et `fuse(forme, autre)`. Les références désignent des formes déjà définies. Les arguments numériques sont littéraux ; les imports, appels libres, calculs, boucles et accès aux attributs ne sont pas pris en charge. Chaque étape doit produire un solide valide. Le FCStd de ce mode contient la géométrie finale ; éditer la source pour changer les opérations.

`get_cad_script(model_id)` renvoie le texte exact. Pour une révision, appeler `build_cad_script` avec le texte complet corrigé et `parent_model_id` ; le worker renvoie un nouvel identifiant et ne modifie pas l’ancien modèle. Les versions comptent dans le quota normal. Si `share_model` est activé et demandé, il renvoie aussi `model.py` pour ces modèles. Ce fichier est la source du langage du plugin, pas un script FreeCAD autonome.

#### Prétest Python FreeCAD isolé (Debian 12)

Ce prétest lance exclusivement une boîte de contrôle intégrée au dépôt, sans toucher aux modèles ni à LibreChat. Il nécessite le FreeCAD de Debian et `sudo apt install bubblewrap`. Depuis le clone du plugin sur l’hôte, avec le même compte que celui ayant installé le worker :

```sh
sudo systemd-run --wait --pipe --collect \
  -p User="$(id -un)" -p WorkingDirectory="$(pwd -P)" \
  -p NoNewPrivileges=yes -p ProtectSystem=strict -p PrivateTmp=yes \
  -p 'RestrictAddressFamilies=AF_UNIX AF_NETLINK' -p MemoryMax=2G -p TasksMax=64 \
  -p RuntimeMaxSec=30s -p KillMode=control-group \
  /usr/bin/python3 -B -m worker.sandbox_probe
```

Le test vérifie les espaces de noms, une interface de boucle locale seule, l’absence de chemins et variables hôte ciblés et de privilèges effectifs, puis génère et relit un FCStd, un STEP et un STL dans un `/tmp` limité à 32 Mio. Les exports du test ne sont pas conservés. Le script de contrôle fourni par le dépôt est monté en lecture seule ; le prétest vérifie qu’il ne peut pas l’ouvrir en écriture. Ajouter `--kernel-only` pour ne vérifier que l’isolation de base. Relancer la même commande avec `--check-timeout` à la place pour vérifier qu’après un délai volontairement dépassé, l’arrêt de Bubblewrap ferme aussi le flux détenu par un processus enfant détaché. Ce second test ne charge pas FreeCAD et ne vérifie que ce scénario de terminaison. En cas d’échec, ne pas désactiver les protections ni tenter une exécution hors du bac à sable. Le test ne suffit pas à qualifier la sécurité d’une exécution Python arbitraire et ne change ni les outils MCP ni le déploiement.

En développement Linux, le même prétest accepte `--runtime-prefix` avec le chemin d’un environnement FreeCAD dédié (contenant `bin/python` et `lib/FreeCAD.so`). Seul cet environnement est monté en lecture seule sous `/runtime` en plus des dépendances système du prétest. Ne pas passer un dossier personnel ou partagé en guise d’environnement. Ce mode ne valide pas le paquet Debian 12.

`AF_NETLINK` est autorisé uniquement dans cette unité de prétest : Bubblewrap s’en sert pour initialiser la boucle locale dans son nouvel espace réseau. Avec `AF_UNIX` seul (configuration actuelle du worker), le prétest échoue sur `NETLINK_ROUTE` dans notre environnement WSL. La commande ne modifie pas l’unité existante et n’autorise ni `AF_INET` ni `AF_INET6`.

#### Scripts Python isolés (activés par défaut sur Debian 12)

L’installateur Docker active le calcul Python isolé par défaut. Sur une instance réservée à des utilisateurs de confiance, installer `bubblewrap` (`sudo apt install bubblewrap`) puis, depuis le clone du plugin :

```sh
FREECAD_PYTHON=/usr/bin/python3 \
FREECAD_PYTHONPATH=/usr/lib/freecad-python3/lib \
FREECAD_SHARE_MINUTES=10 \
  sh deploy/docker/install-worker.sh "$HOME/librechat"
```

En cas d’échec de génération, lire `code`, `stage`, `message` et `hint` lorsqu’ils sont présents. `line` désigne la ligne du script soumis (à partir de 1) et `operation` l’opération CAO en cause, si elle est connue. Le service Python ne transmet ni les messages d’exception bruts ni la sortie du script. Mettre à jour ensemble le worker et le service isolé avec `install-worker.sh`.

L’installateur vérifie Bubblewrap, les exports et la terminaison sur délai, puis teste la génération via le socket privé du service. Il recrée uniquement le conteneur API pour recharger le plugin. Ajouter `build_freecad_python`, `get_cad_script` et, si activé, `share_model` dans l’Agent Builder. `build_freecad_python` reçoit jusqu’à 5 000 octets de Python UTF-8. Le script doit assigner une `Part.Shape` solide à `result`, en millimètres, par exemple :

```python
import Part

result = Part.makeBox(100, 100, 120)
```

La source exacte est conservée ; `get_cad_script` renvoie `language: python`. Une nouvelle soumission avec `parent_model_id` crée une révision distincte. `share_model` peut fournir STL, STEP, FCStd et le script à la demande. Le FCStd de ce mode contient la géométrie finale ; modifier la source pour régénérer la pièce.

Chaque tâche tourne sous une identité systemd dynamique, dans Bubblewrap, avec un runtime en lecture seule, un `/tmp` de 32 Mio, sans montage des modèles ni des sockets hôte. Limites du service : 1 Gio de RAM, 32 tâches, un cœur CPU et 20 s de génération ; systemd impose aussi une échéance indépendante. Le worker n’accepte que trois flux de taille contrôlée (16 Mio cumulés) et ne rouvre pas ces fichiers. **Le contenu des exports reste non fiable**, notamment FCStd : ne pas ouvrir des fichiers issus de sources non fiables. Bubblewrap partage le noyau de l’hôte et ce pilote ne fournit pas d’isolation entre les utilisateurs LibreChat au niveau de la bibliothèque de modèles. Pour des utilisateurs non fiables ou un VPS sensible, préférer une VM dédiée.

Pour une instance qui ne doit pas accepter les scripts Python ou un hôte sans Bubblewrap compatible, relancer l’installateur avec `FREECAD_ENABLE_PYTHON_SANDBOX=0`. L’outil est alors masqué et son service désactivé ; les créations paramétriques et le langage restreint restent disponibles. Si un prétest échoue, l’installateur s’arrête : aucun repli vers une exécution Python sans sandbox.

#### Voir le modèle en ligne dans le navigateur

Avec le partage temporaire activé, ajouter `share_viewer` à l’agent et demander « Montre cette pièce en 3D en ligne ». Cliquer sur **Voir en 3D** pour tourner et zoomer directement dans le navigateur, sans enregistrer de fichier, sans MCP Apps, CDN, port ou proxy supplémentaire. La page s’ouvre séparément de la conversation.

Cliquer sur **Fenêtre dédiée** pour détacher la vue (si le navigateur autorise les fenêtres), ou **Plein écran**. Maj + glisser déplace la caméra. La page visible vérifie `manifest.json` toutes les deux secondes et récupère le maillage uniquement en cas de changement (STL de 512 Kio maximum avant encodage). L’orientation, le zoom et le déplacement sont conservés. Le bouton d’actualisation suspend uniquement la consultation locale.

Après chaque modification synchronisée, l’agent affiche **Voir en 3D** sous le PNG, sans prolonger la session. Pour créer aussi un lien lorsqu’aucune session n’est active, passer `FREECAD_AUTO_VIEWER=1` à chaque exécution de `deploy/docker/install-worker.sh` avec `FREECAD_SHARE_MINUTES` positif. Cette option (désactivée par défaut) publie le maillage des révisions de tous les utilisateurs du plugin, pas celui des créations initiales. Le lien donne accès sans authentification à la pièce et à ses mises à jour.

La session dure 60 minutes à compter de sa création, indépendamment de la durée des téléchargements. Toute personne ayant le lien peut récupérer le maillage et ses révisions pendant ce délai. Fermer la fenêtre ne révoque pas le lien. L’expiration ne ferme pas une vue déjà chargée. Aucun lien n’est publié automatiquement à la génération. Seule une révision avec le `parent_model_id` courant avance la session ; une branche issue d’une ancienne version ne la modifie pas. Ouvrir à nouveau le lien existant plutôt que recréer une session : seule la dernière session créée pour cette version recevra les mises à jour.

#### Afficher et coter le plan dans LibreChat

Ajouter `preview_drawing` à l’agent. Le worker nécessite TechDraw, les cartouches et CairoSVG (voir ci-dessous). L’outil renvoie le PNG directement dans la conversation, sans activer les partages ni MCP Apps. Exemple sur une plaque déjà créée avec `generate_model` :

1. « Affiche la mise en plan A4. »
2. « Ajoute les entraxes horizontal et vertical. »
3. « Ajoute les distances des axes aux bords et retire la largeur hors tout. »
4. « Montre le plan en A3 » ou « Rétablis les cotes par défaut. »

Les champs `add` et `remove` modifient uniquement la cotation ; `reset` restaure la sélection initiale. Les valeurs sont calculées sur la géométrie. Les choix sont conservés par modèle et repris sur les révisions de même forme. Si une session en ligne existe, ses plans SVG et PDF sont mis à jour et visibles par les détenteurs du lien. Aucune nouvelle session n’est ouverte. Les images déjà envoyées dans le chat restent des instantanés. Il ne s’agit pas d’une sélection de points à la souris.

#### Mise en plan 2D dans le visualiseur en ligne

Pour une pièce de `generate_model` (boîte, cylindre, plaque à quatre perçages), ouvrir une nouvelle session `share_viewer`, puis **Mise en plan 2D**. Le worker calcule quatre projections TechDraw sans écran et remplit les modèles paysage `A4_Landscape_ISO7200TD.svg` et `A3_Landscape_ISO7200TD.svg` fournis par Debian dans `/usr/share/freecad/Mod/TechDraw/Templates/`. Les feuilles sont régénérées avec chaque révision de la session ; l’indice est celui de la session, pas une révision approuvée. La date est celle du rendu. Le cartouche indique Yann Challet comme auteur. Les personnes disposant du lien temporaire ont accès aux plans et à ces informations.

**Prérequis sur l’hôte Debian** : FreeCAD 0.20.2 avec TechDraw, `freecad-common` et, pour les PDF, `python3-cairosvg` et `fonts-dejavu-core` dans l’environnement du worker. Installer si nécessaire avec `sudo apt install freecad-common python3-cairosvg fonts-dejavu-core`. L’export SVG fonctionne sans CairoSVG. Pour imprimer à l’échelle, choisir le format correspondant et 100 % sans ajustement, de préférence depuis le PDF.

**Limites** : les cotes SVG sont indicatives, sans tolérances ni validation métier. Le FCStd reste inchangé. Les scripts CAO et Python sont exclus ; aucun document provenant du bac à sable n’est ouvert par le moteur de plans. Si les modèles sont absents ou le rendu dépasse 4 secondes, la vue 3D reste disponible. La vue intégrée MCP Apps ne publie pas de feuille.

#### Rendu 3D et commandes

La vue en ligne et la vue MCP Apps utilisent Three.js localement (WebGL 2). Le mode **Ombré avec arêtes** lisse les courbes et marque les ruptures à 30° ou plus. Utiliser **Ombré** pour masquer les arêtes, **Filaire** pour inspecter les triangles, **Transparent** pour voir l’intérieur, **Métal satiné** pour les reflets ou **Normales** pour vérifier l’orientation. Choisir la projection orthographique ou perspective et cliquer sur les faces du cube pour orienter la pièce. Sans WebGL 2, le mode de secours Canvas propose un ombrage simplifié et une projection orthographique. Ces réglages ne modifient pas le PNG automatique.

Le fichier `plugin/librechat-freecad/server/cad.min.js` contient le moteur et la licence Three.js. Aucun CDN ni installation Node sur le serveur ne sont nécessaires. Pour reconstruire après modification de `viewer/cad.js`, exécuter `npm ci` puis `npm run build` depuis `viewer/` et inclure le fichier généré dans le déploiement.

#### Ouvrir le visualiseur 3D dans LibreChat

Dans [LibreChat v0.8.9](https://github.com/danny-avila/LibreChat/blob/v0.8.9/docs/mcp-apps.md), les MCP Apps sont désactivées par défaut. Dans `librechat.yaml`, ajouter `apps: true` à la section racine `mcpSettings` (sans dupliquer la section) :

```yaml
mcpSettings:
  apps: true
mcpAppSandbox:
  url: https://mcp-sandbox.example.com/api/mcp/sandbox
```

L’activation concerne tous les serveurs MCP. Remplacer les domaines d’exemple : exposer la route LibreChat `/api/mcp/sandbox` sur une origine distincte du chat (DNS, TLS et proxy inverse), puis autoriser l’origine du chat dans l’environnement du serveur qui sert cette route :

```dotenv
MCP_SANDBOX_FRAME_ANCESTORS=https://chat.example.com
```

Sans origine distincte valide, la vue ne se charge pas. Redémarrer LibreChat et recharger la page. Avec `FREECAD_WORKER_SOCKET` configuré, actualiser les outils MCP et ajouter `view_model_3d` à l’agent. Demander « Montre cette pièce en 3D interactive » avec le `model_id` d’une pièce existante. Dans un client compatible MCP Apps, ouvrir le résultat de l’outil, faire glisser la pièce pour la tourner et utiliser la molette pour zoomer.

Le client doit charger `ui://freecad3d/model-viewer.html` et transmettre `_meta.stl_base64` à l’application. Le STL (512 Kio maximum) est envoyé au client sans reconstruction ni lien public. Si seul le texte apparaît, vérifier la prise en charge de MCP Apps et la transmission de `_meta` dans la version de LibreChat déployée. Un aperçu PNG partagé reste une option sur demande.

#### Vérifier la forme d’un modèle avec un aperçu PNG

Avec le calcul isolé activé (`FREECAD_PYTHON_SANDBOX=1` côté MCP et sandbox du worker disponible), `generate_model`, `build_cad_script` et `build_freecad_python` joignent automatiquement un PNG isométrique au résultat MCP après chaque création ou révision réussie. LibreChat reçoit l’image directement, sans lien public, sans MCP Apps et sans modification du proxy. Si le rendu échoue, le modèle reste disponible et `preview_error` indique le problème. En mode sans sandbox, la génération reste textuelle.

Pour demander d’autres vues par lien, avec le worker isolé **et** le partage temporaire activés, ajouter `preview_model` à l’agent et demander par exemple « Montre-moi ce modèle de dessus et en isométrique ». Donner le `model_id` si la pièce n’est pas identifiable dans la conversation. Une demande par vue : `isometric` (par défaut), `top` (+Z), `bottom` (−Z), `front` (−Y), `back` (+Y), `left` (−X), `right` (+X).

Le plugin rend le STL enregistré en PNG de 640 × 640 dans le bac à sable, sans GPU, interface graphique ni réexécution du script CAO. Les maillages trop complexes peuvent être refusés. Seule l’image est publiée via un lien temporaire ; les mêmes règles de partage que pour les exports s’appliquent. La Skill demande d’insérer l’image dans le message avec la syntaxe Markdown `![Aperçu](URL)`, puis d’afficher un lien de secours. L’affichage intégré dépend du rendu Markdown et des règles d’images de LibreChat ; le plugin ne change pas ces réglages. Il s’agit d’un contrôle visuel, sans mesure ni certification des cotes.

#### Partager et renouveler les liens (Docker, optionnel)

Sur une instance de confiance uniquement, relancer l’installateur avec `FREECAD_SHARE_MINUTES` (de 1 à 60). Par exemple avec le FreeCAD empaqueté pour Debian 12 :

```sh
FREECAD_PYTHON=/usr/bin/python3 \
FREECAD_PYTHONPATH=/usr/lib/freecad-python3/lib \
FREECAD_SHARE_MINUTES=10 \
  sh deploy/docker/install-worker.sh "$HOME/librechat"
```

Autoriser `share_model` dans l’Agent Builder. Dans le chat, demander les liens STL, STEP et FCStd pour un identifiant `model-…`. Cela fonctionne aussi pour les modèles générés avant l’activation, tant que leurs exports existent. Chaque demande crée de nouveaux liens sans recalculer le modèle ; la génération seule ne publie rien. Pour renouveler depuis une autre conversation, fournir l’identifiant : le plugin n’indexe pas les noms de pièces.

Les copies sont dans `/var/lib/librechat-freecad-shares`, sous un jeton aléatoire de 192 bits. Ce dossier seul est monté en lecture seule sous `client/dist/librechat-freecad-shares` ; les originaux restent privés. Le timer `librechat-freecad-shares-cleanup.timer` supprime les copies expirées toutes les minutes. **Quiconque reçoit le lien peut télécharger sans compte.** La suppression vaut pour la copie à l’origine ; les caches de LibreChat, du navigateur ou du proxy peuvent servir une copie après l’échéance. Il ne s’agit ni de liens signés, ni d’un contrôle d’accès ou d’une révocation stricte. Ne publier que des pièces acceptables pour un partage public par lien.

Sans `FREECAD_SHARE_MINUTES` (ou avec `0`), l’installateur retire l’outil et le montage public. Un timer déjà installé continue à nettoyer les anciennes copies. Pour maintenir le partage lors d’une mise à jour, repasser la durée voulue.

## Développement local : activer manuellement le plugin `stdio` avec un serveur de fichiers de test

1. Installer `plugin/librechat-freecad` comme enfant immédiat de `DEPLOYMENT_PLUGINS_DIR` (par défaut `./plugin` **dans LibreChat**). En conteneur, monter le paquet en lecture seule et fournir `python3` et les dépendances de `server/requirements.txt` **dans le conteneur API**, dans l’environnement utilisé par `python3`. FreeCAD n’y est pas nécessaire. Sur une version sans Agent Plugins, déclarer `freecad3d` en `stdio` dans `librechat.yaml` avec le chemin vers `server/main.py` et `FREECAD_PLUGIN_DATA` pointant vers le dossier parent de `demo/`, puis reprendre les instructions de la Skill dans l’agent.
2. Copier le dossier généré `demo-data/demo` dans `<DEPLOYMENT_PLUGIN_DATA_DIR>/librechat-freecad/` (base par défaut : `./data/plugins` dans LibreChat). En conteneur, rendre le même dossier lisible via le volume de données. Le paquet ne stocke pas les exports.
3. Sur **la machine où tourne le navigateur**, démarrer le serveur suivant avec le dossier `demo/` généré (ou sa copie locale). Les deux dossiers contiennent les mêmes trois fichiers : le MCP vérifie leur présence dans son volume, et le navigateur contacte le serveur local pour les récupérer.

   ```sh
   python3 plugin/librechat-freecad/server/serve_demo.py demo-data/demo
   ```

4. Redémarrer LibreChat et vérifier les logs de chargement. Dans l’Agent Builder, ajouter `freecad3d` → `get_demo_downloads`, activer la Skill `freecad-3d` et sélectionner un modèle compatible avec les appels d’outils. Demander : « Donne-moi les trois liens de téléchargement de la boîte FreeCAD de démonstration. » Cliquer sur chaque lien et vérifier le nom du fichier résultant.

**Démo locale uniquement :** `http://127.0.0.1:8765` désigne la machine du navigateur, pas le VPS ni le conteneur LibreChat. Utiliser cette démo avec un LibreChat local en HTTP ; les politiques d’un navigateur ou d’un déploiement HTTPS peuvent bloquer ces téléchargements. Le serveur n’a pas d’authentification et ne doit pas être publié ni servir des fichiers utilisateur. Le déploiement réel devra fournir des liens HTTPS et vérifier l’autorisation sur chaque téléchargement.

## Tests automatisés sans FreeCAD

Dans un environnement Python isolé :

```sh
python -m pip install -r plugin/librechat-freecad/server/requirements.txt
python -m unittest discover -s tests -v
```

Ces tests vérifient les liens de la démo via MCP `stdio` et HTTP, la validation des demandes paramétriques et le nettoyage des exports incomplets. Sans FreeCAD, le test de géométrie est ignoré. La suite ne valide pas le rendu dans une instance LibreChat réelle.

### Vérifier les téléchargements dans Chromium

```sh
python -m pip install playwright
python -m playwright install chromium --only-shell
python tests/check_browser_downloads.py
python tests/check_browser_viewer.py  # hôte MCP Apps simulé
```

Le test vérifie les trois liens directs (sans attribut `download`, comme les liens Markdown du chat), puis la page de secours. Il compare les octets reçus aux exports du dépôt, à la racine d’un site et sous `/chat/`. Il utilise un serveur statique de test : pour confirmer le comportement avec les en-têtes HTTP de ton déploiement, répéter le parcours depuis une vraie conversation LibreChat après installation et redémarrage.

Voir la [spécification](Specification-plugin-LibreChat-FreeCAD.md) pour le MVP complet.
