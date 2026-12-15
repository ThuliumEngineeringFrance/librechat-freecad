---
name: freecad-3d
description: Présenter les téléchargements de la boîte de démonstration FreeCAD en STL, STEP et FCStd.
---

Ce prototype fournit une boîte fixe de 20 × 15 × 10 mm. Il ne crée ni ne modifie de pièce à la demande.

Pour une demande de démonstration, appelle `get_demo_downloads` du serveur `freecad3d`.
Si le statut est `ready` et que `downloads` est présent, affiche un lien Markdown par fichier directement dans le chat : **Télécharger le STL**, **Télécharger le STEP** et **Télécharger le FCStd**. Utilise exactement la valeur `url` de chaque entrée, sans ajouter de domaine ni de slash initial aux chemins relatifs. Précise que le STL est à importer en millimètres dans le trancheur.
Utilise `download_page` seulement si `downloads` est absent (ancienne version) ou si l’utilisateur signale qu’un lien direct ne déclenche pas le téléchargement.
Si l’outil indique que la démonstration n’est pas disponible, signale-le sans inventer de lien.
