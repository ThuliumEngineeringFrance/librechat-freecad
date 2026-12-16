"""Public diagnostics. Never include exception text from submitted Python."""

ERRORS = {
    'INIT': ('startup', 'FreeCAD n’a pas pu démarrer.', 'Vérifier les modules FreeCAD, Part et MeshPart sur l’hôte.'),
    'SYNTAX': ('python', 'Syntaxe Python incorrecte.', 'Vérifier les parenthèses, les deux-points et l’indentation.'),
    'NAME': ('python', 'Nom Python non défini.', 'Vérifier l’orthographe, les imports et l’ordre des affectations.'),
    'MODULE': ('python', 'Import Python impossible.', 'Utiliser les modules disponibles sans interface graphique.'),
    'ATTRIBUTE': ('python', 'Attribut ou méthode introuvable.', 'Vérifier le type de l’objet et la version de l’API FreeCAD.'),
    'ARGUMENT': ('python', 'Type ou valeur incorrecte.', 'Vérifier les types, les dimensions et la signature de la fonction.'),
    'DIVISION': ('python', 'Division par zéro.', 'Contrôler le dénominateur avant le calcul.'),
    'INDEX': ('python', 'Indice hors limites.', 'Vérifier le nombre d’éléments avant l’accès par indice.'),
    'KEY': ('python', 'Clé introuvable.', 'Vérifier les clés disponibles dans le dictionnaire.'),
    'PYTHON': ('python', 'Le script Python s’est interrompu.', 'Isoler l’instruction en cause et vérifier ses paramètres.'),
    'MISSING_RESULT': ('result', 'Le script ne définit pas result.', 'Affecter la forme finale à result en fin de script.'),
    'RESULT_TYPE': ('result', 'result n’est pas une Part.Shape.', 'Pour un objet de document, utiliser result = objet.Shape après recalcul.'),
    'NULL_SHAPE': ('geometry', 'La forme obtenue est nulle.', 'Vérifier les dimensions et les intersections des formes.'),
    'INVALID_SHAPE': ('geometry', 'La géométrie obtenue est invalide.', 'Vérifier les profils et les faces qui se croisent ou se touchent.'),
    'NO_SOLID': ('geometry', 'La forme ne contient aucun solide.', 'Vérifier que le profil fermé est extrudé et qu’il reste de la matière après découpe.'),
    'MULTIPLE_SOLIDS': ('geometry', 'L’opération produit plusieurs solides.', 'Le langage CAO exige un seul solide par étape. Vérifier les intersections.'),
    'VOLUME': ('geometry', 'Volume invalide ou différent du volume attendu.', 'Vérifier les épaisseurs et les dimensions en millimètres.'),
    'BOUNDS': ('geometry', 'Les dimensions ou la position sont hors limites.', 'Vérifier les unités et les translations (±1 000 mm en CAO restreinte).'),
    'OPERATION': ('geometry', 'FreeCAD n’a pas pu construire la forme.', 'Vérifier les profils, les dimensions et les intersections.'),
    'RECOMPUTE': ('recompute', 'Échec du recalcul du document.', 'Vérifier les dépendances entre les formes.'),
    'OPEN_MESH': ('stl', 'Le maillage STL est vide ou non fermé.', 'Rechercher des faces manquantes ou des épaisseurs nulles.'),
    'SIZE': ('exports', 'Taille des exports invalide ou supérieure au quota.', 'Simplifier le modèle et limiter les détails fins.'),
    'TIMEOUT': ('build', 'Délai de génération FreeCAD dépassé.', 'Réduire les répétitions et les opérations booléennes.'),
    'SANDBOX': ('sandbox', 'Le calcul isolé n’a pas pu aboutir.', 'Vérifier le service isolé, son socket et ses limites de ressources.'),
    'PROTOCOL': ('sandbox', 'Réponse du service isolé incomplète ou invalide.', 'Vérifier les journaux du service et la version du worker.'),
    'WORKER': ('build', 'Le processus FreeCAD s’est arrêté sans diagnostic.', 'Consulter les journaux du worker et vérifier la mémoire disponible.'),
    'STORAGE': ('storage', 'Impossible de lire ou d’enregistrer les exports.', 'Vérifier les fichiers produits, l’espace disque et les permissions.'),
}
for fmt in ('FCSTD', 'STEP', 'STL'):
    ERRORS[fmt] = ('export', f'Échec de l’export {fmt}.', 'Vérifier la géométrie et l’espace disque disponible.')
    ERRORS['CHECK_' + fmt] = ('verification', f'Échec de la relecture ou du contrôle {fmt}.', 'Vérifier la validité du solide et simplifier les détails fins.')


class BuildError(ValueError):
    def __init__(self, code, line=None, operation=None):
        stage, message, hint = ERRORS[code]
        super().__init__(message)
        self.code, self.line = code, line
        self.details = dict(status='failed', code=code, stage=stage, message=message, hint=hint)
        if line:
            self.details['line'] = line
        if operation:
            self.details['operation'] = operation
