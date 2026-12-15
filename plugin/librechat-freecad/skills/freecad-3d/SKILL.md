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

N’utilise `generate_model` que si l’outil est disponible et si l’utilisateur demande une génération. Demande les cotes ou unités manquantes au lieu de les deviner. Formes : `box` (`length`, `width`, `height`), `cylinder` (`diameter`, `height`), `plate_with_holes` (`length`, `width`, `thickness`, `hole_diameter`, `edge_offset_x`, `edge_offset_y`). Convertis si besoin pour donner toutes les cotes dans la même unité (`mm`, `cm`, `in`).

Si le statut est `generated`, reprends les paramètres renvoyés en millimètres et l’identifiant du modèle. Précise que les fichiers ont été générés, mais ne sont pas téléchargeables depuis le chat. N’invente aucun lien et ne propose pas les liens de la démo à la place. Si la génération échoue, explique le motif renvoyé ; ne relance pas automatiquement.
