"""
Proposition du mappage d'orchestration du parc (bilan thermique, lot 9) par
Albert.

- `targets` : les cibles mappables, leur **sens** et leur espace de valeurs,
  résolu depuis les bornes que les endpoints servent déjà à la page ;
- `agent` : la proposition en deux étages (sélection des couples
  cible / inputs, puis remplissage de la table cible par cible), avec son
  schéma fermé et sa vérification.

Deux invariants, les mêmes que `display` :

1. **Rien n'est enregistré ici.** La proposition remplit l'éditeur de la page
   Parc ; c'est l'utilisateur qui clique « Enregistrer la configuration ».
2. **Aucun import de la pile du bilan thermique.** Les bornes, le catalogue
   des parois, les combinaisons du parc et la validation arrivent par
   paramètre — ce qui laisse ces modules testables sans base, sans réseau et
   sans shapely, et garde `thermal_balance` comme seule source de vérité.
"""
