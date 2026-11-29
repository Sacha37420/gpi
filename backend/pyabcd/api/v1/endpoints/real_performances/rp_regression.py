"""
Régression climat/consommation — mathématiques pures.

Aucun import Django, aucune base, aucun réglage : ce module se teste sans
serveur (`test_rp_regression.py`, lancé par `backend/run_pure_tests.py`).
`rp_analysis_run.py` ne garde que l'orchestration — lire les relevés, choisir
les variables, écrire les modèles.

**Les cinq modèles.** Une consommation mensuelle s'explique par les degrés
jours unifiés (DJU, chauffage), par les degrés jours de froid (DJF,
refroidissement), ou par les DEUX. Sans variable climatique, deux modèles
restent, et le choix entre eux n'est pas affaire de commodité :

* la **constante** (`'constante'`) — la moyenne de tous les mois de référence,
  UN paramètre, portée par `intercept`. C'est le modèle de qui n'a pas de
  variable explicative, et il le dit : son R² vaut zéro, une constante
  n'expliquant aucune variance. C'est pour cela qu'il est le modèle par
  défaut — celui qu'on obtient quand aucune corrélation ne se mesure.
* le **profil mensuel** (`'profil_mensuel'`) — une moyenne PAR MOIS CIVIL,
  donc DOUZE paramètres, portés par `monthly_baseline`. Il capte une
  saisonnalité non thermique bien réelle — durée d'éclairement, occupation,
  longueur du mois — mais reste un modèle à douze paramètres : ajusté sur une
  seule année de référence, il reproduit cette année à l'identique, ses
  résidus sont nuls et son R² vaut 1 sans rien avoir expliqué. D'où le choix
  explicite, et non le comportement natif.

`'none'` est l'ancien nom du profil mensuel. Il n'est plus écrit, mais reste
accepté en lecture : les lignes de modèle déjà en base le portent, et les
réinterpréter en constante changerait après coup le sens d'analyses passées.

L'électricité est le cas qui impose cet éventail : le même compteur porte le
chauffage d'appoint, la climatisation et des usages insensibles au climat.

**Convention des coefficients**, valable dans toute la chaîne y compris en
base : `slope` est le coefficient de la PREMIÈRE variable déclarée — DJU pour
`'dju'` et `'dju_djf'`, DJF pour `'djf'` — et `slope_djf` celui de la seconde,
renseigné pour `'dju_djf'` seulement. Les modèles à une variable gardent ainsi
exactement le sens qu'ils avaient avant l'arrivée du modèle à deux variables.
`intercept` est l'ordonnée à l'origine des modèles climatiques, et la valeur
elle-même du modèle constant.
"""

CLIMATE_CONSTANTE = 'constante'
CLIMATE_PROFIL = 'profil_mensuel'
#: Ancien nom du profil mensuel. Lu, jamais écrit — cf. l'en-tête du module.
CLIMATE_NONE = 'none'
CLIMATE_DJU = 'dju'
CLIMATE_DJF = 'djf'
CLIMATE_DJU_DJF = 'dju_djf'
CLIMATE_TYPES = (CLIMATE_CONSTANTE, CLIMATE_PROFIL, CLIMATE_DJU, CLIMATE_DJF,
                 CLIMATE_DJU_DJF, CLIMATE_NONE)

MOIS_TOUS = tuple(range(1, 13))

# En deçà, la corrélation ne vaut pas qu'on explique la consommation par le
# climat : la constante dit la même chose sans prétendre à une loi.
PEARSON_THRESHOLD = 0.3

# Un déterminant nul au sens strict n'arrive qu'en arithmétique exacte. On
# compare donc le déterminant au produit des variances, dont il est l'ordre de
# grandeur : en dessous, les deux variables sont colinéaires à la précision des
# flottants près, et les deux coefficients qui en sortiraient seraient du bruit.
COLINEARITE_RELATIVE = 1e-9


def normaliser_mois(valeurs):
    """Mois retenus, triés et dédoublonnés — `()` signifiant « tous les mois ».

    Un chauffage ne chauffe pas en juillet : hors de sa saison, ses relevés ne
    disent rien de la loi conso/climat et les y mêler tire la droite vers le
    bas. `()` est la valeur d'avant cette saisie — aucune restriction — et
    c'est aussi ce que rendent une liste vide, une liste de douze mois et une
    liste illisible : dans les trois cas, aucun mois n'est écarté.

    Les valeurs hors de 1..12 et celles qui ne sont pas des entiers sont
    ignorées ; l'appel qui veut les refuser compare la longueur rendue à celle
    qu'il a passée (cf. `rp_analysis_model_save`).
    """
    if not valeurs:
        return ()
    mois = set()
    for v in valeurs:
        try:
            n = int(v)
        except (TypeError, ValueError):
            continue
        if 1 <= n <= 12:
            mois.add(n)
    if not mois or len(mois) == 12:
        return ()
    return tuple(sorted(mois))


def mois_actif(mois_retenus, month) -> bool:
    """Ce mois participe-t-il au modèle ?

    Faux pour un mois hors saison : sa consommation ne sert pas à ajuster la
    droite, et son théorique vaut zéro — ce n'est pas un théorique « nul faute
    de mieux », c'est l'affirmation qu'on n'attend aucune consommation de ce
    poste ce mois-là.
    """
    return not mois_retenus or month in mois_retenus


def utilise_dju(climate_type) -> bool:
    return climate_type in (CLIMATE_DJU, CLIMATE_DJU_DJF)


def utilise_djf(climate_type) -> bool:
    return climate_type in (CLIMATE_DJF, CLIMATE_DJU_DJF)


def utilise_profil(climate_type) -> bool:
    """Ce modèle est-il un profil mensuel — douze moyennes, une par mois civil ?

    Vrai pour l'ancien nom `'none'` comme pour le nouveau : c'est le même
    modèle, et toute la chaîne doit le traiter pareil sans qu'aucun appelant
    ait à connaître l'historique du nom.
    """
    return climate_type in (CLIMATE_PROFIL, CLIMATE_NONE)


def normaliser_climat(climate_type) -> str:
    """Le nom courant d'un type de modèle — `'none'` rendu comme profil mensuel.

    Sert aux comparaisons : une consigne enregistrée sous le nouveau nom et un
    modèle calculé sous l'ancien désignent le même modèle, et les comparer
    littéralement ferait passer une consigne appliquée pour une consigne
    écartée.
    """
    return CLIMATE_PROFIL if climate_type == CLIMATE_NONE else climate_type


def pearson(x, y):
    """r = Σ(xi-x̄)(yi-ȳ) / √(Σ(xi-x̄)²·Σ(yi-ȳ)²). None si n < 3 ou série plate."""
    n = len(x)
    if n < 3:
        return None
    mx, my = sum(x) / n, sum(y) / n
    num = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y))
    den = (sum((xi - mx) ** 2 for xi in x) * sum((yi - my) ** 2 for yi in y)) ** 0.5
    return num / den if den else None


def linear_regression(x, y):
    """Rend (slope, intercept, r2). Si x est plat → slope=0, intercept=moyenne(y), r2=0."""
    n = len(x)
    if n < 2:
        return 0.0, (sum(y) / n if n else 0.0), 0.0
    mx, my = sum(x) / n, sum(y) / n
    den = sum((xi - mx) ** 2 for xi in x)
    if den == 0:
        return 0.0, my, 0.0
    slope = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y)) / den
    intercept = my - slope * mx
    y_pred = [slope * xi + intercept for xi in x]
    ss_res = sum((yi - yp) ** 2 for yi, yp in zip(y, y_pred))
    ss_tot = sum((yi - my) ** 2 for yi in y)
    r2 = 1.0 - ss_res / ss_tot if ss_tot else 1.0
    return slope, intercept, r2


def bivariate_regression(x1, x2, y):
    """Moindres carrés de y = a1·x1 + a2·x2 + b.

    Rend `(a1, a2, b, r2, degenere)`. `degenere` à vrai signale que le système
    n'a pas de solution utilisable — moins de trois points, une variable plate,
    ou les deux variables colinéaires — et que les coefficients rendus (tous
    nuls) ne doivent pas être employés : l'appelant retombe sur un modèle à une
    variable. Le cas n'a rien de théorique ici, DJU et DJF étant fortement
    anti-corrélés sur une année.
    """
    n = len(y)
    if n < 3:
        return 0.0, 0.0, 0.0, 0.0, True

    m1, m2, my = sum(x1) / n, sum(x2) / n, sum(y) / n
    d1 = [v - m1 for v in x1]
    d2 = [v - m2 for v in x2]
    dy = [v - my for v in y]

    s11 = sum(v * v for v in d1)
    s22 = sum(v * v for v in d2)
    s12 = sum(a * b for a, b in zip(d1, d2))
    s1y = sum(a * b for a, b in zip(d1, dy))
    s2y = sum(a * b for a, b in zip(d2, dy))

    det = s11 * s22 - s12 * s12
    if s11 <= 0 or s22 <= 0 or det <= COLINEARITE_RELATIVE * s11 * s22:
        return 0.0, 0.0, 0.0, 0.0, True

    a1 = (s22 * s1y - s12 * s2y) / det
    a2 = (s11 * s2y - s12 * s1y) / det
    b = my - a1 * m1 - a2 * m2

    y_pred = [a1 * v1 + a2 * v2 + b for v1, v2 in zip(x1, x2)]
    ss_res = sum((yi - yp) ** 2 for yi, yp in zip(y, y_pred))
    ss_tot = sum(v * v for v in dy)
    r2 = 1.0 - ss_res / ss_tot if ss_tot else 1.0
    return a1, a2, b, r2, False


def variables_pour_electricite(r_dju, r_djf, seuil=PEARSON_THRESHOLD):
    """Quelles variables retenir pour un compteur d'électricité.

    Les deux corrélations sont mesurées sur les années de référence, et c'est
    leur VALEUR ABSOLUE qui compte : une consommation qui monte avec le froid
    et une autre qui monte avec la chaleur sont toutes deux expliquées par leur
    variable, de signes opposés. Les deux au-dessus du seuil → les deux
    variables ; aucune → la baseline mensuelle, qui ne prétend à aucune loi.

    `r_dju`/`r_djf` valent None quand la corrélation n'a pas pu être calculée
    (série climatique absente du site, ou moins de trois mois communs).

    Aucune des deux au-dessus du seuil rend la **constante**, et non le profil
    mensuel : rien n'a été mesuré qui explique cette consommation, et c'est ce
    qu'un modèle à un paramètre énonce. Le profil mensuel en poserait douze
    pour affirmer une saisonnalité que personne n'a demandé de vérifier.
    """
    forte_dju = r_dju is not None and abs(r_dju) >= seuil
    forte_djf = r_djf is not None and abs(r_djf) >= seuil
    if forte_dju and forte_djf:
        return CLIMATE_DJU_DJF
    if forte_dju:
        return CLIMATE_DJU
    if forte_djf:
        return CLIMATE_DJF
    return CLIMATE_CONSTANTE


def modele_brut(climate_type, slope, slope_djf, intercept, dju, djf, baseline_du_mois):
    """Valeur du modèle AVANT le plancher à zéro.

    C'est sur elle que se mesurent R², CV(RMSE) et NMBE : les résidus d'un
    ajustement sont ceux de la droite ajustée, et ne doivent rien à un
    plafonnement appliqué ensuite. `theorique` ajoute ce plancher.
    """
    if climate_type == CLIMATE_DJU_DJF:
        return slope * dju + (slope_djf or 0.0) * djf + intercept
    if climate_type == CLIMATE_DJU:
        return slope * dju + intercept
    if climate_type == CLIMATE_DJF:
        return slope * djf + intercept
    if climate_type == CLIMATE_CONSTANTE:
        # Un seul paramètre, et il vit dans `intercept` : c'est bien l'ordonnée
        # à l'origine d'un modèle dont toutes les pentes sont nulles. Aucune
        # colonne nouvelle, et la formule s'affiche comme celle des autres.
        return intercept
    return baseline_du_mois


def theorique(climate_type, slope, slope_djf, intercept, dju, djf, baseline_du_mois):
    """Consommation attendue d'un mois, jamais négative.

    Le plafonnement à zéro n'est pas cosmétique : une droite ajustée sur des
    mois de chauffe prolongée jusqu'à un mois d'été donne un théorique négatif,
    c'est-à-dire un gain supérieur à la consommation réelle.
    """
    return max(modele_brut(climate_type, slope, slope_djf, intercept, dju, djf, baseline_du_mois), 0.0)


# ---------------------------------------------------------------------------
# Qualité d'ajustement — les critères de l'IPMVP
#
# L'IPMVP ne fixe pas lui-même de seuils chiffrés : il renvoie à l'ASHRAE
# Guideline 14, dont l'annexe B donne, POUR DES DONNÉES MENSUELLES, les trois
# bornes ci-dessous. Elles ne valent pas pour des données horaires, où
# CV(RMSE) est admis jusqu'à 30 % et NMBE jusqu'à ±10 % : toute la chaîne ici
# agrège au mois, d'où le jeu mensuel.
# ---------------------------------------------------------------------------

IPMVP_R2_MIN = 0.75
IPMVP_CV_RMSE_MAX = 20.0   # %
IPMVP_NMBE_MAX = 5.0       # %, en valeur absolue


def nb_parametres(climate_type, nb_mois_baseline=12):
    """Nombre de paramètres ajustés — le `p` de (n − p) de l'ASHRAE G14.

    Une régression sur une variable en estime deux (pente et ordonnée à
    l'origine), sur deux variables trois. La **constante** en estime UN, d'où
    (n − 1) degrés de liberté : ses CV(RMSE) et NMBE sont calculables dès une
    seule année de référence, là où le profil mensuel n'en laissait aucun. Le
    **profil mensuel**, lui, estime une moyenne PAR MOIS présent : douze sur
    une année complète, moins si la période de référence a été raccourcie ou si
    le compteur a une saison.
    """
    if climate_type == CLIMATE_DJU_DJF:
        return 3
    if climate_type in (CLIMATE_DJU, CLIMATE_DJF):
        return 2
    if climate_type == CLIMATE_CONSTANTE:
        return 1
    return max(1, int(nb_mois_baseline))


def coefficient_determination(y, y_pred):
    """R² = 1 − SCE/SCT. None sans point ; 1.0 si la série est plate et exacte.

    Calculé à partir des résidus, et non par la formule propre à chaque
    régression : le profil mensuel en a un lui aussi — la part de la
    consommation qu'explique le mois de l'année — là où une version antérieure
    lui attribuait un 0 qui la faisait passer pour un modèle sans valeur.

    Deux valeurs sont ici des résultats et non des accidents, et l'affichage ne
    doit pas chercher à les adoucir : la **constante** rend exactement 0, ses
    résidus étant les écarts à la moyenne, ce qui énonce qu'elle n'explique
    aucune variance ; le **profil mensuel ajusté sur une seule année** rend
    exactement 1, ses résidus étant nuls, ce qui n'énonce aucune qualité mais
    le fait qu'il recopie sa référence.
    """
    n = len(y)
    if n == 0:
        return None
    moyenne = sum(y) / n
    sct = sum((yi - moyenne) ** 2 for yi in y)
    sce = sum((yi - yp) ** 2 for yi, yp in zip(y, y_pred))
    if sct == 0:
        return 1.0 if sce == 0 else 0.0
    return 1.0 - sce / sct


def indices_qualite(y, y_pred, n_parametres):
    """`(cv_rmse, nmbe)` en POURCENTAGE, selon l'ASHRAE Guideline 14 annexe B.

        CV(RMSE) = √( Σ(yi − ŷi)² / (n − p) ) / ȳ × 100
        NMBE     =    Σ(yi − ŷi)   / ((n − p) · ȳ) × 100

    `(None, None)` quand ils n'ont pas de sens : moins de points que de
    paramètres — une baseline mensuelle ajustée sur une seule année n'a aucun
    degré de liberté résiduel —, ou une consommation moyenne nulle, par
    laquelle on ne peut pas normaliser.

    **À lire en sachant ceci** : sur la période qui a SERVI à l'ajustement, le
    NMBE d'un moindre carré avec ordonnée à l'origine est nul par
    construction, les résidus se compensant exactement. Il ne discrimine donc
    rien ici — ce sont R² et CV(RMSE) qui jugent. Il est calculé et montré
    parce que l'IPMVP le demande dans le triplet, et parce qu'il cesse d'être
    nul dès qu'on applique le modèle ailleurs.
    """
    n = len(y)
    ddl = n - int(n_parametres)
    if n == 0 or ddl <= 0:
        return None, None
    moyenne = sum(y) / n
    if moyenne == 0:
        return None, None
    residus = [yi - yp for yi, yp in zip(y, y_pred)]
    rmse = (sum(r * r for r in residus) / ddl) ** 0.5
    return rmse / moyenne * 100.0, sum(residus) / (ddl * moyenne) * 100.0
