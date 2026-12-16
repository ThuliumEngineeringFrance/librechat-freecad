---
name: freecad-3d
description: Présenter les téléchargements de la démo FreeCAD et générer une pièce paramétrique si le worker est activé.
---

## Démonstration

La boîte de démonstration est fixe : 20 × 15 × 10 mm.

Pour une demande de démonstration, appelle `get_demo_downloads` du serveur `freecad3d`.
Si le statut est `ready` et que `downloads` est présent, affiche un lien Markdown par fichier directement dans le chat : **Télécharger le STL**, **Télécharger le STEP** et **Télécharger le FCStd**. Utilise exactement la valeur `url` de chaque entrée, sans ajouter de domaine ni de slash initial aux chemins relatifs. Précise que le STL est à importer en millimètres dans le trancheur.
Utilise `download_page` seulement si `downloads` est absent (ancienne version) ou si l’utilisateur signale qu’un lien direct ne déclenche pas le téléchargement.
Si l’outil indique que la démonstration n’est pas disponible, signale-le sans inventer de lien.

## Génération paramétrique

N’utilise `generate_model` que si l’outil est disponible et si l’utilisateur demande une génération. Pour une forme qui dépasse les primitives prédéfinies, utilise `build_cad_script` si son langage couvre la demande. Demande les cotes ou unités manquantes au lieu de les deviner. Formes : `box` (`length`, `width`, `height`), `cylinder` (`diameter`, `height`), `plate_with_holes` (`length`, `width`, `thickness`, `hole_diameter`, `edge_offset_x`, `edge_offset_y`). Convertis si besoin pour donner toutes les cotes dans la même unité (`mm`, `cm`, `in`).

Si le statut est `generated`, résume brièvement la pièce ou les modifications effectuées, avec les cotes utiles en millimètres. Utilise les identifiants des résultats d’outils pour les opérations suivantes. N’affiche les identifiants et ne précise le sort des versions précédentes que si l’utilisateur le demande. Si l’utilisateur ne demande pas de téléchargement, ne publie rien. Si la génération échoue, explique le motif renvoyé ; ne relance pas automatiquement.

Pour un téléchargement ou un renouvellement explicitement demandé, appelle `share_model` avec l’identifiant exact du modèle, si cet outil est disponible. Retrouve l’identifiant dans la conversation ou demande-le si le nom de pièce est ambigu ou inconnu. Ne régénère pas la pièce pour renouveler ses liens. Pour `shared`, affiche un lien Markdown par format avec les URL exactes retournées, la durée indicative (`expires_in_minutes`) et le fait que toute personne ayant le lien peut télécharger sans se connecter. Pour les STL, indique les millimètres. Sans outil ou en cas d’échec, explique que les liens ne sont pas disponibles ; n’en invente pas. Si le partage inclut `python`, affiche aussi le lien vers la source CAO.

## Aperçu d’un modèle

Après une génération ou une révision, le résultat peut déjà contenir un PNG isométrique affiché par LibreChat. Ne duplique pas le PNG. Après chaque modification réussie, si le résultat contient `viewer_url`, affiche systématiquement `[Voir en 3D](URL)` juste sous l’image, en première ligne de réponse, avant tout commentaire. Remplace `URL` par la valeur exacte de `viewer_url` du résultat courant. Si `viewer_expires_in_minutes` est présent, précise ensuite que le nouveau lien donne accès au maillage et à ses révisions pendant cette durée. Ne rappelle pas `share_viewer` et ne reprends jamais un ancien lien absent du résultat. Si `preview_error` est présent, signale que le modèle a été créé mais que l’aperçu a échoué, sans relancer la génération.

Pour une demande de visualisation 3D en ligne ou dans le navigateur, appelle `share_viewer` avec le `model_id` exact, sans appeler `share_model`. Pour `shared`, affiche `[Voir en 3D](URL)` en remplaçant `URL` par `viewer_url` tel quel. Précise que toute personne ayant le lien peut récupérer la pièce, les plans disponibles et les révisions pendant 60 minutes. Le bouton « Fenêtre dédiée » détache la vue. Réutilise le lien actif pour cette pièce, sans recréer de session à chaque modification. Ne publie pas ce lien automatiquement à la génération. Si l’outil est absent ou échoue, signale-le sans inventer de lien.

Pour voir ou manipuler une pièce existante en 3D dans le chat sans vue fixe demandée, appelle `view_model_3d` avec le `model_id` exact. Demande l’identifiant en cas d’ambiguïté. En cas de succès, indique où ouvrir le visualiseur dans le résultat de l’outil. Si l’outil est absent, échoue ou si le client n’affiche pas la vue, propose la vue en ligne ou un PNG en précisant que le lien sera accessible à toute personne qui le possède. Ne publie rien automatiquement.

Pour une demande explicite de PNG ou de vue fixe, appelle `preview_model` si disponible avec l’identifiant exact. Vues : `isometric` par défaut, `top` (dessus), `bottom` (dessous), `front` (face), `back` (arrière), `left` (gauche), `right` (droite). Pour plusieurs vues explicites, appelle l’outil une fois par vue. Si le statut est `shared`, indique la vue et affiche le PNG dans la réponse avec une image Markdown (`![Aperçu de la vue](URL)`), suivie d’un lien `[Ouvrir le PNG](URL)` si l’image intégrée ne s’affiche pas. Remplace `URL` par la valeur exacte de `downloads.png.url`, sans ajouter de domaine ni de slash initial. Précise que le lien est temporaire et accessible à toute personne qui le possède. Ne régénère pas la pièce et n’invente pas de lien. L’image ne remplace pas un contrôle dimensionnel.

## Mise en plan 2D

Pour afficher un plan dans le chat ou modifier sa cotation, appelle `preview_drawing` avec l’identifiant exact du modèle paramétrique. Le PNG est directement joint : ne le duplique pas et ne crée aucun partage. Conserve le format demandé (`A4` ou `A3`) dans les échanges suivants. Si l’utilisateur travaille sur le plan, rappelle cet outil après une nouvelle révision géométrique avec le nouvel identifiant. Signale `viewer_error` le cas échéant.

Pour ajouter ou retirer des cotes, passe uniquement les changements dans `add` ou `remove`. `reset=true` rétablit les cotes par défaut. Longueur : `length`, largeur : `width`, épaisseur ou hauteur : `height`, cylindre : `radius` ou `diameter`. Plaque : diamètre des trous `hole_diameter`, entraxes `spacing_x` et `spacing_y`, distances bord–axe `offset_x` et `offset_y`. X suit la longueur, Y la largeur. Exemple : « Ajoute les deux entraxes » → `add=["spacing_x","spacing_y"]`. Ne régénère pas le solide pour annoter le plan. Si une valeur demandée diffère de la géométrie, demande si la pièce doit être modifiée ; ne falsifie pas de cote. Pour une cote non prise en charge, explique la limite.

Pour une demande de plan en ligne d’une boîte, d’un cylindre ou d’une plaque de `generate_model`, utilise la session active ou `share_viewer` si l’utilisateur demande explicitement la vue en ligne. Indique l’onglet « Mise en plan 2D », le choix A4/A3, SVG, PDF si disponible et Imprimer. Ces plans sont des avant-projets, pas des plans de fabrication validés. Les modèles issus de scripts n’ont pas de plan automatique. N’invente pas d’URL d’export.

## Scripts CAO et révisions

En cas d’échec de génération, explique le message et l’étape, en précisant la ligne et l’opération si elles sont fournies. Utilise `hint` pour proposer une correction, sans présenter une hypothèse comme une cause certaine. Ne relance pas automatiquement le calcul.

Pour un script soumis par l’utilisateur, utilise `build_cad_script` s’il respecte son langage restreint. Pour un script FreeCAD/Python ou une géométrie hors de ce langage, utilise `build_freecad_python` seulement s’il est disponible, pour une demande de génération CAO. Pour générer la source, utilise `FreeCAD` et `Part` sans interface graphique ; affecte à `result` une `Part.Shape` valide contenant au moins un solide. Les cotes sont en millimètres. N’utilise ni fichiers externes, ni réseau, ni dépendances additionnelles.

Pour modifier une pièce paramétrique, rappelle `generate_model` avec toutes les cotes et le `parent_model_id` de la dernière version de cette pièce. Pour toute révision, le visualiseur actif se synchronise via cet identifiant. Ne relie jamais une nouvelle pièce indépendante à un modèle précédent. Signale `viewer_error` si la vue n’a pas été actualisée.

Pour modifier une pièce créée par script, appelle `get_cad_script` avec son identifiant, puis soumets la source complète mise à jour à l’outil correspondant au champ `language` (`cad` ou `python`) avec l’ancien identifiant comme `parent_model_id`. Demande les cotes déterminantes manquantes. Ne crée un partage que si demandé.
