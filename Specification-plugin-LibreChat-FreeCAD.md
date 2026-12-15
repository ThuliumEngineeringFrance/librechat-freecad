# Spécification de développement — Agent Plugin LibreChat pour FreeCAD et la 3D

## 1. Objet

Développer un **Agent Plugin LibreChat** permettant de créer, modifier, visualiser et exporter des objets 3D à partir de demandes en langage naturel. Les calculs CAO sont réalisés par FreeCAD sur un VPS Linux sans GPU dédié ; la visualisation interactive est réalisée par le navigateur de l’utilisateur.

Exemple : « Crée une plaque de 100 × 60 × 5 mm avec quatre trous traversants de 5 mm placés à 10 mm des bords. »

**État :** document de conception, pas un logiciel déjà développé. Les fichiers et commandes ci-dessous sont des exemples de structure et de configuration à implémenter et tester.

**Périmètre de la documentation :** les pages LibreChat consultées affichent « Latest (dev) ». Les Agent Plugins sont expérimentaux : il faut vérifier la disponibilité et le comportement sur la version effectivement installée, puis figer et documenter cette version. Ne pas supposer que ces fonctionnalités existent dans une version stable plus ancienne.

## 2. Sources officielles LibreChat

- [Agent Plugins — présentation](https://www.librechat.ai/docs/features/agent_plugins) : rôle du paquet, chargement et caractère expérimental.
- [Agent Plugins — configuration et format](https://www.librechat.ai/docs/configuration/agent_plugins) : arborescence, manifeste, MCP, variables, validation et hooks.
- [MCP dans LibreChat](https://www.librechat.ai/docs/features/mcp) : utilisation dans une conversation ou un agent, autorisations et MCP Apps.
- [Skills](https://www.librechat.ai/docs/features/skills) : structure `SKILL.md`, description et sélection par l’agent.
- [Configuration des serveurs MCP](https://www.librechat.ai/docs/configuration/librechat_yaml/object_structure/mcp_servers).
- [MCP App Sandbox](https://www.librechat.ai/docs/configuration/librechat_yaml/object_structure/mcp_app_sandbox) : origine séparée, CSP et limites.

## 3. Ce qu’est le plugin dans LibreChat

Un Agent Plugin est un dossier installé sur le serveur LibreChat. Il regroupe un manifeste `plugin.json` obligatoire et, facultativement, des Skills, des serveurs MCP déclarés dans `mcp.json` et des hooks. L’opérateur l’installe dans le répertoire des plugins et redémarre LibreChat ; il ne l’installe pas depuis l’interface utilisateur.

Les utilisateurs ne voient pas nécessairement un « plugin » distinct : ils voient ses Skills dans la liste des Skills et ses serveurs MCP dans la bibliothèque d’outils. Ajouter les outils nécessaires à un agent et activer la Skill correspondante. Un modèle compatible avec les appels d’outils est nécessaire.

**Choix recommandé :** paquet Agent Plugin = instructions de travail (Skill) + déclaration MCP. Le serveur MCP relaie les demandes validées vers un service FreeCAD isolé. Aucun hook n’est nécessaire au MVP.

### Règles de chargement à respecter

- Répertoire par défaut : `./plugin`, relatif à la racine du projet LibreChat ; chaque sous-dossier immédiat correspond à un plugin.
- Données persistantes du plugin : `./data/plugins` par défaut ; configurer des volumes persistants en conteneur.
- Variables de déploiement : `DEPLOYMENT_PLUGINS_DIR` et `DEPLOYMENT_PLUGIN_DATA_DIR`.
- Après ajout, modification ou suppression : redémarrer LibreChat et vérifier ses logs.
- Si le répertoire par défaut n’existe pas, le démarrage continue sans plugin ; si un chemin défini explicitement est illisible, le démarrage échoue selon la documentation.
- Un manifeste invalide rejette tout le plugin. Skills, MCP et hooks valides ou invalides sont ensuite chargés indépendamment.
- En cas de collision : une Skill autonome de déploiement prime sur celle du plugin ; un serveur déclaré dans `librechat.yaml` prime sur celui du plugin. Éviter toute collision de noms et consulter les logs.
- Les hooks de commande sont désactivés par défaut. Ils s’exécutent sur l’hôte de l’API et ne constituent pas un bac à sable. Ne pas les activer pour ce MVP.

## 4. Architecture cible

```text
Utilisateur
  │ langage naturel
  ▼
LibreChat : agent + Skill freecad-3d
  │ appels d’outils structurés
  ▼
Serveur MCP du plugin : librechat-freecad
  │ authentification, contrôle d’accès, validation
  ▼
API / file de tâches / stockage sécurisé
  │ job JSON validé
  ▼
Worker isolé : FreeCAD sans interface graphique
  ├── .FCStd : source paramétrique
  ├── .STEP : échange CAO
  └── .STL : maillage de visualisation
             │
             ▼
Navigateur : visualiseur Three.js ou Babylon.js
```

Le VPS fournit CPU, RAM et stockage : aucun GPU dédié n’est requis pour les opérations CAO visées. Le navigateur doit prendre en charge WebGL pour la visualisation. Les performances dépendent de la complexité du modèle, des ressources du VPS et du poste client.

### Visualisation : deux options

1. **MVP recommandé : page externe sécurisée**, ouverte depuis un lien produit par l’outil. Cette voie reste utilisable si les MCP Apps ne sont pas disponibles dans la version déployée.
2. **Intégration en conversation via MCP Apps**, si la version déployée le permet. La documentation récente indique qu’une vue interactive renvoyée par un serveur MCP peut être ouverte dans un cadre isolé ; toute demande de l’app pour appeler un outil ou envoyer un message exige l’approbation de l’utilisateur. Les Apps ne s’affichent pas dans les conversations partagées. Valider la disponibilité, le protocole, le chargement du modèle, les limites et le comportement navigateur avant d’en faire une exigence.

Pour MCP Apps, `mcpSettings.apps` doit activer la fonctionnalité. Le bac à sable LibreChat doit être servi depuis une origine différente, via `/api/mcp/sandbox`, et autoriser l’origine LibreChat avec `MCP_SANDBOX_FRAME_ANCESTORS`. Les politiques CSP, l’accès aux fichiers de modèles, les limites de taille et la confidentialité doivent être testés. Voir la documentation officielle avant configuration.

## 5. Structure du paquet

```text
plugin/
└── librechat-freecad/
    ├── plugin.json
    ├── mcp.json
    ├── skills/
    │   └── freecad-3d/
    │       └── SKILL.md
    └── server/
        ├── main.py              # à développer
        ├── requirements.txt    # dépendances figées
        └── ...
```

Le code du worker FreeCAD, du service métier et du visualiseur peut être maintenu dans des répertoires ou dépôts distincts. Le dossier du plugin est traité comme du contenu déployé, non comme un stockage persistant.

### `plugin.json`

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
  "name": "librechat-freecad",
  "version": "0.1.0",
  "description": "Création, modification et visualisation de modèles 3D avec FreeCAD"
}
```

Le nom doit être unique, long de 1 à 64 caractères, commencer et finir par une lettre minuscule ou un chiffre, et ne contenir que minuscules, chiffres, tirets et points, sans séquences `--` ou `..`. L’URL du schéma doit correspondre exactement à celle ci-dessus pour le format documenté.

### `mcp.json` — exemple de serveur stdio local

```json
{
  "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
  "mcpServers": {
    "freecad3d": {
      "type": "stdio",
      "command": "python3",
      "args": ["${PLUGIN_ROOT}/server/main.py"],
      "cwd": "${PLUGIN_ROOT}",
      "env": {
        "FREECAD_PLUGIN_DATA": "${PLUGIN_DATA}"
      }
    }
  }
}
```

Cet exemple est une **déclaration**, pas une installation complète : `python3`, les dépendances et `server/main.py` doivent exister dans l’environnement d’exécution de l’API LibreChat. Le processus stdio ne doit pas imprimer de journaux sur stdout, réservé au protocole MCP ; utiliser stderr. La stratégie d’authentification du service métier doit être conçue séparément.

Selon la documentation, les transports `stdio`, `streamable-http` et `sse` sont acceptés. Pour un serveur distant, HTTPS est requis hors adresses de boucle locale. Préférer un service MCP distant authentifié si le processus ne doit pas partager l’environnement de l’API LibreChat ; configurer sa déclaration selon la version exacte déployée.

**Contraintes de validation :**

- Schéma exact `https://agent-plugins.org/schemas/1.0.0/mcp.schema.json` et clé `mcpServers`.
- `command` est un seul jeton exécutable, par exemple `python3` ou un chemin `./` dans le plugin : pas de commande shell ni de chemin absolu ; `${PLUGIN_ROOT}` n’y est pas développé.
- Pour stdio, `${PLUGIN_ROOT}` et `${PLUGIN_DATA}` sont développés dans `args`, `env` et `cwd`. `cwd` doit respecter les bases autorisées par la documentation. Ne pas déclarer `PLUGIN_ROOT` ou `PLUGIN_DATA` soi-même dans `env`.
- Les variables arbitraires de l’environnement hôte ne sont pas développées dans le `mcp.json` du plugin. Ne pas y mettre de secrets et ne pas présumer que `${API_KEY}` sera remplacée.
- Une URL distante doit être absolue, sans identifiants intégrés ni fragment, et en HTTPS sauf boucle locale.
- Une clé inconnue dans une entrée serveur entraîne son rejet ; une clé de premier niveau inconnue ou un mauvais schéma désactive MCP pour le plugin. Vérifier les logs et le schéma de la version retenue.
- `${PLUGIN_DATA}` est un stockage persistant propre au plugin, pas une garantie de cloisonnement entre utilisateurs.

### `skills/freecad-3d/SKILL.md`

```markdown
---
name: freecad-3d
description: Utiliser pour créer, modifier, exporter ou visualiser des pièces 3D paramétriques avec FreeCAD.
compatibility: Nécessite les outils du serveur MCP freecad3d.
---

Pour toute demande de pièce 3D :
1. Demander les dimensions, unités, positions et contraintes manquantes.
2. Ne pas inventer les dimensions critiques ; confirmer les hypothèses nécessaires.
3. Appeler uniquement les outils de modélisation disponibles avec des paramètres structurés.
4. Vérifier l’état de la tâche et signaler les erreurs de manière explicite.
5. Présenter un résumé, les fichiers disponibles et le lien de visualisation autorisé.
6. Ne jamais présenter comme fabriquable une pièce sans validation humaine adaptée.
```

La Skill fournit des instructions au modèle, pas une barrière de sécurité. Son champ `compatibility` est informatif et n’est pas appliqué automatiquement. Les véritables contrôles doivent rester côté service.

## 6. Fonctionnalités

### MVP

- Créer un projet utilisateur ; créer des versions immuables de modèle.
- Générer une boîte, un cylindre et une plaque rectangulaire à quatre trous traversants.
- Modifier les paramètres d’une version et en créer une nouvelle.
- Exécuter les calculs en tâche de fond et consulter leur statut.
- Exporter `.FCStd`, `.STEP` et `.STL` ; proposer le téléchargement autorisé.
- Visualiser le STL dans une page Web sécurisée : rotation, zoom, déplacement et recentrage.
- Afficher les paramètres, les unités et un résumé fidèle de la pièce.

### Hors MVP / extensions

Import de fichiers existants, esquisses libres, booléens généraux, assemblages, congés/chanfreins, matériaux, annotations, comparaison, visualisation intégrée via MCP App, rendu photoréaliste et collaboration. Vérifier la sécurité et les performances avant activation.

Le STL est un maillage et ne conserve pas la paramétrie. Le FCStd est la source de modification ; le STEP sert à l’échange CAO. Un export glTF peut être étudié pour les couleurs et matériaux, sans supposer sa disponibilité dans la version FreeCAD retenue.

## 7. Outils MCP proposés

| Outil | Entrées | Sorties |
|---|---|---|
| `create_project` | nom | identifiant du projet |
| `create_model` | projet, type, paramètres, unités | identifiant de tâche |
| `modify_model` | projet, version source, paramètres | identifiant de tâche |
| `get_job_status` | identifiant de tâche | état, résultat ou erreur |
| `get_model_info` | projet, version | paramètres et formats |
| `export_model` | projet, version, format | tâche ou accès au fichier |
| `get_viewer_link` | projet, version | lien de visualisation sécurisé |
| `list_projects` | pagination | projets autorisés |

Chaque outil doit définir un schéma d’entrée strict, une description claire, des erreurs prévisibles et des limites. Les calculs longs retournent un identifiant de tâche plutôt que de bloquer la conversation. Documenter la politique d’annulation, de délai et d’idempotence.

### Exemple de demande

```json
{
  "project_id": "proj_exemple",
  "shape": "plate_with_holes",
  "units": "mm",
  "parameters": {
    "length": 100,
    "width": 60,
    "thickness": 5,
    "hole_diameter": 5,
    "edge_offset_x": 10,
    "edge_offset_y": 10
  }
}
```

Convention : plaque comprise entre 0 et `length` sur X, entre 0 et `width` sur Y et entre 0 et `thickness` sur Z. Centres des trous : `(offset_x, offset_y)`, `(length-offset_x, offset_y)`, `(offset_x, width-offset_y)` et `(length-offset_x, width-offset_y)`. Trous traversants suivant Z.

**Validation :** valeurs finies et positives, unités explicites et converties, dimensions et complexité plafonnées. Les trous doivent rester dans la plaque : chaque décalage doit être supérieur au rayon et inférieur à la dimension correspondante moins le rayon. Pour quatre trous distincts et non chevauchants : `length - 2 * offset_x > hole_diameter` et `width - 2 * offset_y > hole_diameter`. Recalculer puis contrôler la validité du solide et des exports.

### Exemple de sortie de tâche

```json
{
  "job_id": "job_exemple",
  "status": "completed",
  "project_id": "proj_exemple",
  "version_id": "version_exemple",
  "summary": "Plaque 100 × 60 × 5 mm, quatre trous traversants de 5 mm",
  "available_formats": ["FCStd", "STEP", "STL"],
  "viewer_url": "https://exemple.invalid/viewer/version_exemple"
}
```

Tous les identifiants et l’URL sont fictifs.

## 8. Service FreeCAD et exécution sans GPU

- Figer la version de FreeCAD, l’image système et les dépendances Python ; vérifier que l’exécutable `FreeCADCmd` ou les modules Python FreeCAD sont réellement disponibles dans cette distribution. Le nom de commande et les chemins peuvent varier.
- Lancer uniquement des générateurs approuvés qui consomment les paramètres JSON validés. Ne jamais exécuter directement du Python, des macros ou des commandes shell générés par le modèle ou transmis par l’utilisateur.
- Tester d’abord sans serveur graphique. Selon les modules et la distribution, Qt en mode hors écran ou Xvfb peut être nécessaire pour certaines fonctions ; le vérifier sur les opérations réellement utilisées.
- Un worker produit le FCStd puis les exports ; après recalcul, vérifier la validité du solide et que les fichiers sont lisibles. Marquer la version complète uniquement après succès.
- Le serveur MCP/API et le worker FreeCAD doivent être séparés ; pour les tâches longues, prévoir une file, des limites de concurrence et la surveillance du processus.
- Évaluer CPU, RAM, disque et temps sur des pièces représentatives avant de dimensionner le VPS. Aucun dimensionnement universel n’est garanti.

## 9. Identité, sécurité et données

- Déduire l’identité depuis un mécanisme authentifié et vérifié de bout en bout. Ne pas faire confiance à un `user_id` fourni par le modèle. Une clé partagée entre LibreChat et le service ne suffit pas à identifier l’utilisateur final : définir un échange d’identité fiable, ou limiter explicitement le déploiement à un utilisateur de confiance.
- Vérifier l’accès à chaque projet, version, tâche, visualisation et fichier. Documenter la séparation des utilisateurs ; un stockage commun de plugin n’est pas isolé automatiquement.
- Isoler les workers : compte non privilégié, système de fichiers minimal, répertoire temporaire par tâche, pas de secrets applicatifs, réseau sortant désactivé si possible.
- Plafonner CPU, RAM, durée, nombre de processus, concurrence et taille des fichiers. Terminer les tâches qui dépassent leurs limites.
- Générer les chemins côté serveur ; bloquer les traversées de répertoires et assainir les noms de fichiers.
- Protéger l’API et les téléchargements par HTTPS et contrôle d’accès ; utiliser des liens signés à courte durée si nécessaire, sans exposer de jetons longue durée dans les journaux.
- Traiter tout fichier importé comme non fiable et ne pas exécuter automatiquement ses macros. L’import est hors MVP.
- Prévoir quotas, limitation de débit, sauvegardes testées, mises à jour, journalisation minimale et politique de conservation/suppression.
- La visualisation 3D et ses fichiers peuvent contenir de la propriété intellectuelle : éviter tout partage public par défaut et limiter la transmission au modèle IA à ce qui est utile.

## 10. Stockage et suivi

Entités proposées :

- `Project` : propriétaire ou organisation, nom, dates et droits.
- `ModelVersion` : projet, source, type, paramètres validés, unités, versions FreeCAD et générateur.
- `Job` : type, statut, dates, tentatives et erreur résumée.
- `Artifact` : version, format, clé interne, taille, empreinte et type MIME.
- `AuditEvent` : acteur, action, date, résultat, sans secrets.

Une modification crée une version nouvelle. Prévoir base de données, stockage persistant des artefacts, sauvegardes et restauration. PostgreSQL et un stockage objet compatible S3 sont des options, pas des obligations pour un prototype mono-utilisateur.

## 11. Déploiement proposé

1. Identifier et figer la version LibreChat qui prend en charge les Agent Plugins documentés et un modèle compatible avec les appels d’outils.
2. Construire l’environnement du serveur MCP ; si stdio, installer l’exécutable et les dépendances dans l’environnement de l’API LibreChat et monter le dossier plugin au bon emplacement.
3. Déployer API, file, stockage et worker FreeCAD isolés ; configurer l’authentification de bout en bout.
4. Déposer le paquet dans `DEPLOYMENT_PLUGINS_DIR`, rendre le stockage persistant disponible et redémarrer LibreChat.
5. Contrôler les journaux de démarrage : manifeste, Skill, serveur et éventuelles collisions.
6. Dans l’Agent Builder, ajouter les outils MCP souhaités à l’agent et sélectionner la Skill ; tester le modèle.
7. Déployer le visualiseur sécurisé et vérifier l’accès aux fichiers depuis le navigateur. Tester d’abord le lien externe.
8. En option, activer et configurer MCP Apps et son origine sandbox séparée, après validation de version et de sécurité.

Ne pas activer les hooks pour compenser l’absence d’isolation ou d’authentification : ils sont facultatifs, désactivés par défaut et exécutés sur l’hôte API.

## 12. Plan de réalisation et tests

### Phase 0 — faisabilité

- Depuis l’image worker cible, créer un cube, recalculer, enregistrer en FCStd et exporter en STEP/STL sans GPU.
- Vérifier l’affichage du STL dans un navigateur WebGL.
- Vérifier le chargement d’un plugin minimal, de sa Skill et de son serveur MCP avec la version LibreChat retenue.
- Vérifier l’identité et l’ouverture d’un lien protégé de bout en bout.

### Phase 1 — MVP

- Implémenter les schémas et règles géométriques ; ajouter boîte, cylindre et plaque percée.
- Créer la file de tâches, le versionnement et les exports ; brancher les outils MCP.
- Développer le visualiseur externe, l’authentification et les contrôles d’accès.
- Ajouter observabilité, limites, sauvegardes et documentation de déploiement.

### Tests d’acceptation

- Demande complète : modèle valide, dimensions et trous conformes, exports lisibles, lien de visualisation fonctionnel.
- Demande ambiguë : question de clarification, sans invention de cote critique.
- Paramètres négatifs, non finis, trop grands, trous hors pièce ou chevauchants : refus explicite.
- Modification : nouvelle version, ancienne version conservée.
- Isolation : accès interutilisateur refusé, jeton expiré refusé, chemins malveillants rejetés.
- Résilience : interruption du worker, délai dépassé, stockage plein, redémarrage, restauration de sauvegarde.
- Performance : temps, RAM, CPU, taille des fichiers et comportement sous charge mesurés.
- Contrôle humain avant tout usage de fabrication, de sécurité ou d’ingénierie : le système ne garantit pas à lui seul la conformité technique de la pièce.

## 13. Décisions à prendre avant implémentation

1. Version LibreChat et mode de déploiement ; disponibilité réelle des Agent Plugins et MCP Apps.
2. Utilisation personnelle, équipe ou service multi-utilisateur exposé sur Internet.
3. Solution d’identité fiable et droits sur les projets et visualisations.
4. Choix d’un serveur MCP stdio dans LibreChat ou d’un service distant HTTPS authentifié.
5. Formes, unités, précision, formats, tailles maximales et limites de calcul.
6. Visualiseur externe uniquement ou également MCP App intégrée.
7. Capacité du VPS et nombre de tâches simultanées visées.
8. Import de fichiers, conservation, sauvegardes et exigences de confidentialité.
9. Licences et conditions d’utilisation des composants à vérifier avant distribution.
