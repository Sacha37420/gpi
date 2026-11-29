# 3 — Définir les saisies de `{nom aléa}`

## Objectif

Traduire `methode_{nom aléa}.md` en champs saisissables. Tu ne rediscutes
pas la méthode.

Lis `methode_{nom aléa}.md`, et au besoin `corpus_{nom aléa}.md` pour un
libellé exact. Écris avec `Write`/`Edit`, en
`ai_wrapper/sans-a-priori/saisies_{nom aléa}.md`. Aucune fenêtre de
validation.

**Ne compose jamais ce fichier en un seul appel.** `Write` un en-tête
minimal, puis un `Edit` d'ajout par élément ou petit groupe de 2-3 — le
dépassement de la limite de sortie d'un tour de modèle est la cause d'échec
la plus fréquente de cette étape.

## Le socle administratif — imposé, à recopier tel quel

15 champs, dans cet ordre, avant tout champ propre à l'aléa : `Id_Site`,
`Id_Batiment`, `Id_Section`, `Nom établissement`, `Usage` (énumération),
`Adresse`, `Commune`, `Gestionnaire`, `_latitude_`, `_longitude_` (les
soulignés font partie du nom), `Année de construction`, `Année de rénovation
majeure`, `Nombre d'occupants`, `Surface (SDP en m²)`, `Etat d'utilisation`
(énumération). Le champ `photo` est exclu.

`Usage` :
`Ateliers\Associatif\Bibliothèque\Bureau\Caserne\Cinéma\Commerce\Culte\Crèche\Centre de loisirs\Centre de soins\Centre de rééducation\Commissariat\Etablissement hospitalier/Aérogare\Gendarmerie\Gîte\Hôtel\Refuge de montagne\Industrie\Salle de sport\Salle polyvalente\Locaux techniques\Logement individuel\Logement collectif\Musée\Piscine\Restauration\Stockage\Structure d accueil pour les personnes agées/Périscolaire\Gare/handicapées\Théâtre\Vestiaire\Accueil petite enfance/soin\Energie\Enseignement premier degré\Enseignement second degré\Enseignement supérieur\Espace bien-être\Espace loisir\Garage\Garderie`

`Etat d'utilisation` :
`occupé\partiellement inoccupé (en rénovation / usage ayant évolué / en attente de décision)\ inoccupé (en travaux, non utilisé, cession imminente, cédé, pas encore occupé)`

Recopie tel quel, y compris les valeurs visiblement abîmées — ne les répare
pas, signale-les en Incertitudes.

## Pour chaque élément de la méthode

### Le champ factuel — le test se fait sur le texte, jamais par délégation

**Test unique : `corpus_{nom aléa}.md` donne-t-il, pour cet élément, un texte
distinct par modalité — les niveaux d'une grille à N niveaux, ou les deux
réponses d'une question fermée — qui décrit un état concret (matériau,
configuration, présence/absence, plage physique) ?** Une question fermée
(« Oui »/« Non ») suit exactement le même test qu'un niveau de grille : ce
n'est pas parce qu'elle n'a que deux modalités, ni parce qu'elle porte sur un
enjeu plutôt qu'un critère de sensibilité, qu'elle échappe au test.

- **Oui** → construis le champ factuel à partir de ce texte (une énumération
  avec ces valeurs réelles, ou plusieurs champs si plusieurs faits
  indépendants s'y mêlent — une caractéristique qui se décrit par une
  distance et une hauteur se saisit mieux ainsi que par une phrase).
- **Non**, les niveaux ne sont qu'une variation de gravité sans état
  distinct décrit (« peu de… » à « beaucoup de… », sans rien de concret) →
  pas de champ factuel, élément posé sur la seule `COTATION`, avec citation
  du texte source en Incertitudes qui justifie ce choix.

**Ce test ne se délègue à rien d'autre.** Il ne dépend pas de ce que
`methode_{nom aléa}.md` a appelé « mesurable » — ce mot, dans `2-methode.md`,
ne qualifie que les grandeurs externes (indicateurs climatiques, etc.), pas
les critères d'une grille de sensibilité. Une génération antérieure de cette
chaîne a limité les champs factuels aux seuls critères portant une unité
physique explicite (%, cm), laissant sur la seule `COTATION` des critères
dont le texte de niveau décrivait pourtant des états parfaitement concrets
(« grande verrière sans protection solaire », « absence de vitrages
horizontaux »...). **Relis le texte de chaque critère, un par un** ; ne
conclus jamais à partir d'une étiquette posée par une étape antérieure.

Un champ factuel qui ne fait que renommer l'échelle de la cotation
(« 1-non sensible/2/3/4-très sensible ») n'est pas un champ factuel : c'est
un doublon qui donne l'illusion d'une saisie de terrain.

### Le triplet — imposé sur chaque élément, sans exception

| Colonne | Type | Rôle |
|---|---|---|
| `COTATION {élément}` | `float`, échelle native | jugement direct, prioritaire sur le factuel |
| `Commentaire COTATION {élément}` | `str` | texte libre, jamais lu par un calcul |
| `Alerte COTATION {élément}` | `str` | texte libre, jamais lu par un calcul |

Une cotation agrégée (sensibilité d'ensemble, exposition d'ensemble) n'est
**jamais** un champ de saisie : elle se calcule depuis les cotations
d'élément.

**Un élément peut être suivi sans composer aucune formule** (une information
que la méthode garde pour l'alerte ou la traçabilité, sans qu'elle pèse dans
un calcul — `methode_{nom aléa}.md` le dit explicitement quand c'est le cas).
Il garde alors le triplet complet et son aide au même titre que les autres :
seule sa règle de correspondance dit « n'entre dans aucun calcul », ce n'est
pas une raison de le traiter différemment pour la saisie.

### Le type

`str`, `float`, ou la **liste complète des valeurs** d'une énumération —
jamais le mot « énumération ». Séparateur `/`, sauf si une valeur contient
déjà un `/` : bascule alors sur `\` pour toute la liste. **Cette liste, telle
quelle, ira dans `sheet_Ref` à l'étape 5** — c'est la forme finale, pas une
description.

### L'aide — un sommaire complet, jamais la seule branche du champ

L'aide de chaque champ est un arbre HTML à trois niveaux, et **c'est
toujours le même arbre, répété pour chaque champ de la méthode** — seule la
position de l'encadré rempli change :

1. un grand titre par grandeur publiée, **toutes**, même celles que ce champ
   n'alimente pas ;
2. sous chaque grand titre, **tous** les sous-titres `COTATION {élément}` qui
   l'alimentent — pas seulement celui du champ documenté ;
3. sous le sous-titre que ce champ alimente, et lui seul, l'encadré :
   `<div class='encadre'><strong>Question ?</strong><br><i>Précision.</i></div>`.

Exemple pour deux grandeurs A (trois éléments, dont un climatique sans
jugement direct) et B (deux éléments) — ceci est l'aide de `COTATION
Élément 2` :

```html
<ul>
  <li>Grandeur A
    <ul>
      <li>COTATION Élément 1</li>
      <li>COTATION Élément 2
        <div class='encadre'><strong>Question posée ?</strong><br><i>Précision de saisie.</i></div>
      </li>
      <li>COTATION Élément 3</li>
      <li>Champ climatique sans jugement direct</li>
    </ul>
  </li>
  <li>Grandeur B
    <ul>
      <li>COTATION Élément 4</li>
      <li>COTATION Élément 5</li>
    </ul>
  </li>
</ul>
```

Une aide qui ne montre que la branche du champ documenté est incomplète,
même si son encadré est correct — c'est le défaut le plus fréquent d'une
génération antérieure de cette chaîne.

`Commentaire COTATION` et `Alerte COTATION` n'ont **jamais** d'arbre : la
question et la précision, sans `<ul>`. Un champ du socle non plus.

Un champ climatique sans jugement direct n'a pas de sous-titre propre : son
encadré se pose directement sous le grand titre qu'il alimente.

### La valeur de repli

Une valeur réelle du domaine, jamais une chaîne vide. Cherche-la d'abord
dans les valeurs de référence de `corpus_{nom aléa}.md` ; à défaut,
construis la plus défavorable et justifie. Un champ de jugement (dont la
déduction remplace toute la voie factuelle) n'a pas de repli scalaire
séparé : son repli **est** la déduction elle-même.

### La règle de correspondance et la mesure du renseignement

Valeur par valeur, ce que la méthode fait de chaque saisie possible, y
compris hors bornes. `Complétude {X}` (nom exact de la grandeur mesurée) dit
quels champs comptent.

## Livrable

Un bloc par élément, dans l'ordre de `methode_{nom aléa}.md`. Récapitulatif
chiffré recompté depuis les blocs. Section **Incertitudes**.
