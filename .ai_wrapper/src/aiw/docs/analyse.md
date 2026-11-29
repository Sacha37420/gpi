# Analyse de données — explorer librement, produire par un plan

Explorer : `analysis_status`, `analysis_prepare`, `analysis_describe`,
`analysis_scratch_list`, `analysis_scratch_purge`.
Produire : `analysis_plan_construire`, `analysis_plan_executer`.

**Deux régimes, qui ne se mélangent pas.** *Explorer* ne produit rien pour
l'utilisateur : `analysis_prepare` lit un fichier du dossier autorisé sans
jamais le modifier et dépose un jeu normalisé dans un temporaire qui appartient
au module (`~/.aiw/analysis`), `analysis_describe` en rend le schéma, les
corrélations de Pearson et de Spearman et les colonnes à écarter. *Produire* —
tout calcul, tout rapport — passe par le **plan d'analyse**, et par lui seul.

**Les sept outils de calcul par `run_id` n'existent plus** :
`analysis_transform`, `analysis_transfer_function`, `analysis_regression`,
`analysis_clustering`, `analysis_automaton`, `analysis_full` et
`analysis_report_write`. Leur travail est devenu une étape du plan ;
`analysis_status` le dit dans `retired_tools`. Le `run_id` d'une exploration ne
nourrit aucun calcul.

**Commence par `analysis_status`.** Les bibliothèques scientifiques (numpy,
pandas, scipy, scikit-learn, plotly) sont un extra optionnel : la passerelle
démarre sans elles. C'est le seul outil qui réponde même quand rien n'est
installé, et il donne la commande exacte à faire lancer par l'utilisateur. Il
annonce aussi les outils d'analyse **réellement disponibles** : n'en invente
pas.

## Le plan : déclaré en un bloc, calculé en entier, validé une fois

`analysis_plan_construire(sources, etapes, sortie)` lit chaque source, **exécute
réellement** chaque étape en mémoire et assemble le rapport — sans rien écrire
chez l'utilisateur, sans ouvrir de fenêtre. Il rend `texte` (ce que la fenêtre
montrera), `resultats`, `plan_id` et `empreinte`.
`analysis_plan_executer(plan_id, empreinte)` écrit le rapport `.html` sous
**une seule** validation ; recopie les deux valeurs telles quelles. Une
empreinte périmée ou un `plan_id` inconnu est refusé : reconstruis le plan.

```json
{
  "sources": [
    { "nom": "mesures", "chemin": "mesures.csv", "display_path": "mesures.csv",
      "spec": { "derive": [ { "name": "debit_ln", "expr": "ln(debit)" } ],
                "filters": ["debit >= 0"],
                "columns": { "t": { "role": "abscisse" } } } }
  ],
  "etapes": [
    { "nom_sortie": "modele", "domaine": "comparaison", "operation": "comparer",
      "entrees": ["mesures"],
      "params": { "target": "consommation", "inputs": ["debit_ln", "temperature"] } }
  ],
  "sortie": {
    "rapport": { "chemin": "rapport.html", "display_path": "rapport.html" },
    "resultats_rendus_a_l_agent": [ { "etape": "modele", "champs": ["retenue", "motif", "metrique"] } ]
  }
}
```

**Catalogue fermé** de `domaine`/`operation`, refusé avant tout calcul s'il est
inconnu : `regression/regress`, `transformee/fourier`, `transformee/laplace`,
`transformee/abel`, `transformee/transfer` (deux sources **distinctes**, entrée
puis sortie), `clustering/cluster`, `automate/automaton`,
`comparaison/comparer`. Les `params` reprennent les réglages de chaque domaine
(`target`, `inputs`, `signal`, `abscissa`, `functions`, `algorithms`,
`garantie`…) ; un nom non prévu est refusé en listant les noms admis.

Une étape nomme ses entrées **parmi les sources**, jamais parmi les sorties
d'autres étapes : un modèle, une partition ou un automate est une production
terminale, et le réévaluer honnêtement sur un pli qu'il n'a pas vu n'est pas
possible. Chaque étape accepte un `dqc` dans ses `params` — les seuils de
qualité de son domaine (part de manquants, trou maximal, segments minimaux…),
refusés s'ils ne sont pas les siens.

**`resultats_rendus_a_l_agent`** ne nomme que des clés de **premier niveau** du
résumé d'une étape — jamais un chemin composé. Une clé absente du résumé
réellement produit est refusée en listant les clés disponibles : demande, lis
la liste, redemande. Rien d'autre ne te revient ; le détail est dans le rapport.

**Ajuster un paramètre, c'est rappeler `analysis_plan_construire` avec le plan
entier.** Il n'existe pas d'ajout incrémental, et chaque appel recalcule tout :
sur une recherche exhaustive, compte le temps. Une erreur à n'importe quelle
étape fait échouer le plan entier, sans rien enregistrer.

**L'étape `comparaison/comparer` par défaut.** Dès que la question est
« qu'est-ce qui explique cette colonne ? », c'est elle qu'on déclare, et non une
régression suivie d'une partition choisies au jugé. Elle seule compare les
branches sur les **mêmes** découpes, apprend tout dans le pli d'apprentissage,
impose une référence triviale et départage à une erreur type près : c'est ce qui
fait la valeur de la réponse, et c'est exactement ce que des étapes séparées
perdent sans le dire. Les étapes de branche restent là pour une question déjà
tranchée, ou pour creuser ce que la comparaison a rendu.

## Les sources : ce que la lecture devine, et ce qu'elle refuse

**Lis toujours les `warnings`** — ceux d'`analysis_prepare` quand tu explores,
ceux de chaque source dans le `texte` du plan. Sans `spec`, l'encodage,
le séparateur, la décimale et le type de chaque colonne sont devinés, et c'est
là que tu apprends ce qui l'a été. Une conversion ratée ne fait pas échouer
l'appel : la valeur devient manquante et le journal en garde des exemples — si
une colonne perd 30 % de ses valeurs, tu le vois là et nulle part ailleurs.

Renseigne `role` (`abscisse`, `signal`, `cible`, `entree`, `identifiant`,
`ignore`) quand tu le connais : c'est ce qui évite aux étapes suivantes de te
redemander quelle colonne est quoi, et c'est ce qui déclenche l'avertissement
quand un échantillonnage s'apprête à détruire un signal.

`derive` est une **liste ordonnée** d'entrées `{"name", "expr", "role"?}` —
une expression peut utiliser la colonne dérivée juste avant elle, et c'est
pourquoi un dictionnaire `{nom: expression}` est refusé. Ses expressions
suivent une grammaire fermée : colonnes, nombres,
`+ - * / ** %`, comparaisons, et une liste fixe de fonctions mathématiques.
Appels non listés, attributs, indices, `__import__` sont refusés avant toute
évaluation. N'essaie pas de contourner : écris le calcul avec les opérateurs
autorisés, ou prépare une colonne intermédiaire.

`filters` s'applique **avant** `derive` et ne voit que la donnée d'origine. Un
filtre est là pour écarter une mesure douteuse — un débit négatif, un capteur
hors service — pas pour trier d'après un résultat, ce qui reviendrait à
fabriquer la conclusion cherchée. Pour conditionner un calcul, mets la condition
dans l'expression avec `where(...)`.

## Ce que chaque étape exige qu'on cite

Les étapes `transformee/fourier|laplace|abel` rendent une figure dans le
rapport et un résumé chiffré. Trois choses à ne pas ignorer :

- **`σ < 0` en Laplace est refusé** par défaut. L'enregistrement est tronqué, et
  un σ négatif amplifie la queue manquante au lieu de l'atténuer : le résultat
  peut être faux d'un ordre de grandeur sans que rien ne le montre. Ne force
  `allow_negative_sigma` que si l'utilisateur t'assure que le signal est
  réellement nul au-delà.
- **Abel exige `direction`** et un rayon `r ≥ 0` croissant et régulier. Le
  module ne devine pas : les deux directions rendent une courbe plausible et une
  seule répond à la question. Un pas irrégulier est refusé plutôt que
  rééchantillonné — interpoler entre deux rayons revient à inventer de la
  matière, et l'inversion amplifie exactement cela.
- **`method="prony"` est expérimental.** Ne cite jamais ses pôles sans son
  erreur de reconstruction.

L'étape `transformee/transfer` calcule `H(ω) = G(ω)/F(ω)` entre deux signaux.
**Ne cite jamais H sans sa cohérence.** La division brute est fausse dès qu'il y
a du bruit, et son résultat reste une courbe lisse aux pentes crédibles : rien ne
la distingue d'une juste. Les bandes où la cohérence passe sous le seuil sont
exclues de tous les descripteurs — ne les réintroduis pas dans ton commentaire,
et donne toujours la bande de validité avec un `f₀`, un `Q` ou une pente.

L'étape écrit elle-même quel estimateur elle a retenu et pourquoi ; reprends ce
motif plutôt que de le paraphraser. S'il a basculé sur la division directe, c'est
que l'enregistrement était trop court pour segmenter : dis-le, la fiabilité n'est
alors pas chiffrable.

L'étape `regression/regress` cherche le meilleur modèle linéaire en ses
coefficients.

**Le modèle retenu n'est pas le meilleur en `R²`** : c'est le meilleur parmi
ceux dont chaque terme se justifie. Un modèle comportant un terme indistinguable
de zéro, sans effet utile, ou redondant avec les autres est écarté — même s'il
explique davantage. Le rapport montre les deux et l'écart entre eux : **cite cet
écart**, ne présente jamais le modèle retenu comme « le meilleur » tout court.

Le module refuse sous 20 observations, et borne le nombre de termes à un pour
dix observations. Ce ne sont pas des limites à contourner en découpant l'appel :
en dessous, le modèle décrit le bruit de l'échantillon.

Reprends `explanation` plutôt que de la paraphraser — c'est un gabarit rempli
par les nombres réellement calculés, et le rapport cite les mêmes. Ses réserves
(colinéarité, non-normalité, hétéroscédasticité, domaine de validité)
n'apparaissent que quand leur test les déclenche : quand elles sont là, elles
comptent.

L'étape `clustering/cluster` cherche des groupes. **« Aucune structure de
groupes détectée » est une réponse valide**, et souvent la bonne : tout jeu de
données accepte une partition en `k` classes, et l'étape vérifie qu'elle fait mieux
qu'un jeu dont chaque colonne a été permutée. Si aucun candidat ne passe,
rapporte-le tel quel — ne cherche pas un autre réglage jusqu'à ce que quelque
chose sorte.

Quand une partition est retenue, cite avec elle la **p-valeur exacte** du test
par permutations (`p_permutation`, avec son nombre de permutations), sa
**stabilité** (ARI sur sous-échantillons), la **règle de parcimonie** que l'étape
écrit elle-même, et la
qualité de **réaffectation**. Une partition que le classifieur ne retrouve pas
sur des points nouveaux décrit cet échantillon, pas une règle.

L'étape `automate/automaton` cherche `f` dans `y = f(X)` sous forme d'automate
à seuil. C'est la seule qui rende une **fonction lisible**, un **encadrement** et
une **garantie chiffrée** — et ses trois régimes (`sans_faux_positifs`,
`sans_faux_negatifs`, `equilibre`) portent chacun leur forme canonique.

Cite l'encadrement en premier : « tout ce que `A⁻` accepte est certainement
positif, tout ce que `A⁺` rejette est certainement négatif, z % restent
indéterminés ». C'est plus honnête qu'un taux de bonne classification, et cela
ne demande aucune hypothèse supplémentaire.

**Le nombre d'états ne se règle pas, il se calcule.** Si la borne d'Occam
conclut « aucun automate à états n'est justifiable, seule une règle sans mémoire
l'est », rapporte-le tel quel : c'est un résultat, pas une panne, et le rapport
en donne les trois nombres. Ne cherche pas un réglage qui le contourne. Il faut
de l'ordre de 5 000 séquences pour justifier une douzaine d'états à ±15 %.

La **forme canonique en texte** est la référence du modèle : c'est elle qui se
relit et se compare d'une exécution à l'autre, pas le diagramme. Deux exécutions
sur les mêmes données rendent le même `model_hash` — si ce n'est pas le cas, les
données ont changé.

L'étape `comparaison/comparer` essaie toutes les branches et les compare sur les
**mêmes** découpes. Reprends `motif` : il dit quelle règle a tranché et avec quels
chiffres. Cite aussi `metrique` avec le chiffre — « 0,08 » seul ne se relit pas,
selon les cas c'est une RMSE ou un taux d'erreur.

Une cible catégorielle bascule **toute** la comparaison en taux d'erreur, les
régressions comprises : c'est ce qui permet à la branche `automate`, qui rend
une étiquette et non un nombre, d'y entrer sans la fausser. Une branche non
applicable n'est pas une erreur : elle occupe une ligne du classement avec sa
raison. En revanche `garantie: "aucune"` y est **refusé**. La branche
`clusters` de la comparaison n'a pas les garanties de l'étape `clustering/cluster`
(partition à `k` heuristique, sans référence nulle ni stabilité) : le rapport le
dit, cite-le. La branche `transfert` reste non applicable, avec sa raison.

## Écrire, et ce qui reste dans le temporaire

`analysis_plan_executer` est le **seul** geste validé du module : annonce-le
avant l'appel. **Un refus de l'utilisateur retire le plan du registre** : il a
vu ce que le plan écrirait et l'a écarté. Une fenêtre **expirée**
(`approval_expired`) ou qui **n'a pas pu s'afficher** (`approval_unavailable`)
le laisse en place : personne n'a rien décidé, et il se soumet de nouveau avec
le même `plan_id`. Une écriture réussie le retire aussi : il ne se rejoue pas
sous ce `plan_id`. Un fichier existant est sauvegardé avant d'être remplacé.

La même écriture enregistre le plan en **recette**
(`recettes/<rapport>.analyse.recette.json`, annoncée dans la fenêtre). C'est
elle qui se rejoue, par `recette_rejouer` ou par `aiw recette rejouer` sans
agent, au besoin sur d'autres sources. Voir la documentation `recettes`.

Le temporaire ne porte plus que les jeux d'exploration d'`analysis_prepare` ;
ses chemins sont hors du dossier autorisé et ne se lisent ni avec
`workspace_read_text`, ni avec les outils Excel ou Word. Il se purge seul après
`scratch_retention_minutes`, `analysis_scratch_purge` libère la place plus tôt.
Ne propose pas d'ouvrir un rapport dans le navigateur : donne le chemin,
l'utilisateur ouvre s'il veut.
