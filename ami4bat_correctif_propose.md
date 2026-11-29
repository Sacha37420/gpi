# Correctif proposé pour la chaîne de fabrication AMI+4

**À appliquer par l'utilisateur, hors session.** L'écriture dans `.ai_wrapper/`
est refusée par le hook de confinement du projet — la lecture reste ouverte, et
un refus ne se contourne pas. Le texte est donc déposé ici, prêt à être reporté.

C'est la dernière case du lot 7 du cahier
[to_do_affichage_formules.md](to_do_affichage_formules.md) : *« Réconcilier la
chaîne documentée avec la production — elles divergent aujourd'hui sur
l'architecture même. »*

---

## 1. Pourquoi ce changement est nécessaire

`.ai_wrapper/prompts/ami4bat/5-classeur.md` décrit une architecture que la
production ne suit pas.

| Point | Documenté aujourd'hui | Réellement en base |
| --- | --- | --- |
| Feuilles | tableau l. 27-36 : pas de `calculate_adapt` | feuille `calculate_adapt` bien réelle : 66 numéros de fiche en ligne 1 (`metadatas`), 66 conditions en ligne 2 (`datas`) |
| Assemblage | l. 195-197 : « au-delà d'une dizaine, assemble par paquets dans `sheet_local_hidden` puis concatène les paquets » | aucun paquet : un seul `sheet_local_visible!M2` concaténant 66 colonnes `calculate_adapt!*2` par `&` imbriqués à gauche, soit 65 niveaux |
| Nom de colonne | l. 193 : `Conseil {nom aléa}` | `Conseil adaptation` — générique, sans l'aléa ; la table d'indicateurs d'un parc étant plate toutes méthodes confondues, un second `Conseil adaptation` écraserait le premier |

Conséquence : **régénérer la canicule d'après ce texte ne reproduirait pas le
classeur en place**, et les deux conventions coexisteraient sans que rien ne le
dise.

---

## 2. `5-classeur.md` — ajouter une ligne au tableau des feuilles

Après la ligne de `data_adapt` (vers la ligne 35) :

```
| `calculate_adapt` | numéro de fiche | condition d'affichage | une colonne par fiche |
```

---

## 3. `5-classeur.md` — remplacer la section des conseils

Remplacer intégralement le bloc des lignes 191-197 (du titre `## data_adapt et
la colonne Conseil {nom aléa}` jusqu'à « littéral, aucune formule. ») par :

```markdown
## `data_adapt`, `calculate_adapt` et la colonne `Conseil {nom aléa}`

Le nom commence par `Conseil` (sinon traité comme numérique et perdu), **et il
nomme l'aléa** : `Conseil îlot de chaleur`, pas `Conseil adaptation`. La table
d'indicateurs d'un parc est plate, toutes méthodes confondues — deux méthodes
qui publieraient `Conseil adaptation` s'écraseraient l'une l'autre. L'import
avertit désormais sur ce nom générique.

**Deux feuilles, pas une.** `data_adapt` porte le catalogue ; `calculate_adapt`
porte **une colonne par fiche**, le numéro en ligne 1 et la condition en
ligne 2 :

    calculate_adapt!J1 = 25
    calculate_adapt!J2 = SI(SOMME(<votes>) >= 1; RECHERCHEV(25; data_adapt!U2:V86; 2; FAUX); "")

La colonne `Conseil {nom aléa}` concatène ces colonnes-là. `calculate_adapt`
n'est pas déclarée : pyabcd la découvre en suivant les références, comme
`sheet_local_hidden`.

**Ce paragraphe décrivait autre chose** — un assemblage par paquets dans
`sheet_local_hidden`, et aucune feuille `calculate_adapt`. La production ne
suit pas cette description : régénérer un aléa d'après l'ancienne version de ce
texte ne reproduisait pas le classeur en place, et les deux conventions
auraient coexisté sans que rien ne le dise.

**Les votes portent sur la valeur consolidée** (`sheet_Validation`), jamais sur
`sheet_Inputs`. Deux conséquences qu'il faut tenir :

- une condition posée sur une valeur que `sheet_Validation` **réécrit** ne peut
  plus jamais être vraie. L'import le refuse en nommant la valeur de
  remplacement ;
- deux votes de polarité inverse sur un même champ d'énumération rendent la
  somme ≥ 1 **en toutes circonstances** : la fiche sort alors pour tous les
  bâtiments du parc. L'import l'avertit, et l'écran d'inventaire le nomme.
  Vérifie la polarité de chaque vote contre `saisies_{nom aléa}.md`.

**Les vingt rubriques de `data_adapt` sont servies à l'écran.** Le catalogue est
lu sur **toutes** ses colonnes, pas seulement celles que le `RECHERCHEV` cite :
la ligne 1 porte les libellés de rubrique, et l'écran d'inventaire groupe les
fiches par rubrique. Écris donc la ligne 1 avec soin, et vérifie que chaque
valeur est bien **sous** son libellé : un décalage d'une colonne n'est
détectable par aucun contrôle automatique, puisque le bloc assemblé en
colonne 22 est un littéral qui ne cite pas ses colonnes sources.

**La fiche-exemple de référence** est en `data_adapt!X3` (colonne 24), hors de
la plage que le `RECHERCHEV` cite. Ce n'est pas un résidu : c'est le patron
dont les fiches ont été dérivées, et elle est **conservée à cet usage**.
Garde-la, en colonne 24, et fais-y figurer toutes les rubriques renseignées —
c'est l'exemple concret auquel se référer quand le gabarit de `4-conseils.md`
laisse un doute.
```

---

## 4. `4-conseils.md` — préserver la fabrication par l'exemple

À ajouter après le gabarit HTML normatif (vers la ligne 45). C'est l'autre case
du lot 7 : *« Préserver la fabrication par l'exemple. Le gabarit normatif ne
disparaît pas : il devient le gabarit de rendu. »* Et elle tranche le sort de la
fiche orpheline : **promue en exemple documenté**, pas supprimée.

```markdown
**L'exemple de référence** est la fiche `data_adapt!X3` du classeur canicule
(colonne 24, hors plage de recherche). Elle est écrite avec ce gabarit et toutes
ses rubriques renseignées : relis-la quand une rubrique laisse un doute.

**Le gabarit devient un gabarit de rendu.** Quand la colonne de conseil
transporte des numéros de fiche plutôt que du HTML, c'est l'écran qui assemble
ce bloc depuis les colonnes de rubriques. Le gabarit ne disparaît pas — il
change de main. Les classes (`fiche-conseil`, `thematique`, `description`)
restent celles-ci.

**Toute valeur de bâtiment citée dans une fiche s'écrit par jeton** —
`{revetement_cour}` — résolu au rendu, jamais recopiée en littéral. Sans cela,
une valeur recopiée resterait fausse **et deviendrait invisible** le jour où le
bloc n'est plus affiché tel quel : on déplacerait le défaut au lieu de le tuer.
```

---

## 5. Ce qui est déjà fait en code, et n'a pas besoin de vous

Pour mémoire, afin que ce correctif documentaire ne soit pas pris pour la seule
réponse aux défauts qu'il décrit :

- le nom générique `Conseil adaptation` **est déjà avertie** à l'import
  ([import_checks.py](backend/pyabcd/api/v1/Excel/import_checks.py),
  contrôle `nom_de_conseil_generique`) ;
- une condition **structurellement toujours vraie** est déjà détectée,
  nommée et stockée ([conseils.py](backend/pyabcd/api/v1/Excel/conseils.py)) ;
- une condition posée sur une valeur **réécrite par la consolidation** est déjà
  avertie à l'import et **refusée** à la saisie dans l'écran de rédaction
  ([conseil_regles.py](backend/pyabcd/api/v1/Excel/conseil_regles.py)) ;
- le catalogue est déjà servi **sur toutes ses colonnes**, ce qui ressuscite les
  vingt rubriques ([sheet_catalog.py](backend/pyabcd/api/v1/Excel/sheet_catalog.py)) ;
- la convention « numéros » est déjà **écrite** (`colonne_a_numeros`), et
  aucun classeur n'a été régénéré ni réimporté, conformément à la décision
  prise sur D13.

Le **décalage des libellés de rubrique** reste, lui, non détectable
automatiquement : il se corrige par construction, et c'est ce que le paragraphe
du point 3 demande au rédacteur de vérifier à la main.
