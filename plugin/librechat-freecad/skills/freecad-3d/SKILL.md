---
name: freecad-3d
description: Présenter les téléchargements de la boîte de démonstration FreeCAD en STL, STEP et FCStd.
---

Ce prototype fournit une boîte fixe de 20 × 15 × 10 mm. Il ne crée ni ne modifie de pièce à la demande.

Pour une demande de démonstration, appelle `get_demo_downloads` du serveur `freecad3d`.
Si le statut est `ready` et que `download_page` est présent, affiche `[Télécharger la boîte (STL, STEP, FCStd)](librechat-freecad-demo/downloads.html)` en recopiant le chemin relatif de l’outil sans ajouter de domaine ni de slash initial. Cette page propose trois téléchargements. Le STL est à importer en millimètres dans le trancheur.
Si le statut est `ready` et que `downloads` est présent à la place, affiche les URL renvoyées sous forme de liens Markdown distincts pour le STL, le STEP et le FCStd.
Si l’outil indique que la démonstration n’est pas disponible, signale-le sans inventer de lien.
