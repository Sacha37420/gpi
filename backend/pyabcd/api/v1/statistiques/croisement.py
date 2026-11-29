# -*- coding: utf-8 -*-
"""Le croisement des indicateurs d'un parc : familles de profils, et classement.

Module **pur** : il reçoit une matrice déjà lue, il ne lit rien. `numpy` et
`scipy` ne sont importés que par le regroupement, et seulement s'il a lieu —
tout le reste (orientation, complétude, classes, sévérité, classement) est du
Python sans dépendance, et se vérifie donc sous le lanceur de tests purs sans
rien y ajouter.

## Deux grandeurs, et non une

C'est la décision de fond, et elle ne se contourne pas :

| Grandeur | Calculée sur | Sert à |
| --- | --- | --- |
| `ecart_au_parc` | valeurs orientées, centrées-réduites | **regrouper** : la *forme* d'un profil, « enveloppe mauvaise, systèmes bons » contre « mauvais partout » |
| `severite` | classes 1→4 issues des **seuils de la méthode** | **classer** : ce qui est mauvais au sens de la méthode, pas au sens du voisinage |

Un classement par écarts au parc désignerait « les pires **de ce parc** » : sur
un parc homogène et sain, il mettrait en tête des bâtiments corrects, et le
rapport écrirait « les plus critiques » au-dessus d'une liste de bâtiments
convenables. Le classement se fait donc sur les seuils. Le regroupement, lui, a
besoin d'une échelle commune, donc des écarts.

**À dire franchement.** Sur des notes de 1 à 4 fortement corrélées, un
regroupement retrouve surtout un axe de sévérité globale. Son apport n'est pas
de trouver les pires — le classement le fait mieux — mais de dire **en quelles
familles** ils se répartissent. `distinctifs` est ce qui permet de nommer une
famille sans l'inventer.

## Ce que la complétude décide

Trois refus, et chacun évite une affirmation fausse :

1. **Un indicateur que le parc ne porte pas est retiré du croisement**, il n'est
   pas compté manquant pour tout le monde. Un groupe à treize méthodes dont
   trois n'ont jamais tourné verrait sinon chaque bâtiment tomber sous le seuil
   de complétude, et l'analyse répondrait « aucun bâtiment analysable » sur un
   parc entièrement renseigné par ailleurs.
2. **Un bâtiment sous `completude_min` ne participe pas** : il part dans
   `non_analysables`, compté et nommé. Un classement qui l'ignorerait placerait
   les bâtiments les moins remplis en tête des bons.
3. **Une valeur substituée n'apparaît jamais dans les `contributions`.** La
   médiane du parc remplace ce qui manque pour que le vecteur de regroupement
   ait une longueur fixe, et nulle part ailleurs : le rapport ne doit jamais
   écrire « mauvais à cause de X » quand X a été imputé. `substitues` nomme les
   indicateurs concernés, bâtiment par bâtiment.

## Le numéro d'une classe veut dire quelque chose

Les classes sont renumérotées par sévérité moyenne croissante : la classe 1 est
la famille la moins sévère, la dernière la plus sévère. Sans cela, un numéro
rendu par `fcluster` serait arbitraire, « la classe 3 » ne dirait rien dans un
rapport, et deux parcs voisins donneraient des numéros sans rapport.
"""

import math

from .seuils import classe, est_renseigne, nombre, normaliser_seuils, normaliser_sens, orienter

#: Au-delà de cet effectif, la classification ascendante hiérarchique n'est plus
#: tenable : `pdist` garde n²/2 flottants, soit 400 Mo pour 10 000 bâtiments.
#: On bascule alors sur `kmeans2`, qui a besoin d'une graine — donc d'un aveu.
SEUIL_BASCULE = 2000

#: La graine de `kmeans2`, fixe et rendue dans la réponse : au-dessus du seuil de
#: bascule, deux exécutions doivent produire le même rapport.
GRAINE = 20261124

#: Plafond du nombre de classes. Au-delà, un rapport cesse d'être lisible.
CLASSES_MAX = 8

#: Effectif minimal pour tenter un regroupement. En dessous, quatre bâtiments
#: répartis en deux familles ne décrivent rien.
EFFECTIF_MIN = 4

#: Au-delà de cet effectif, la silhouette est évaluée sur un échantillon tiré
#: avec la graine : la matrice des distances complètes coûterait n² flottants.
SILHOUETTE_MAX = 2000

#: En dessous de cet écart au parc, un indicateur ne « distingue » pas une
#: classe : le nommer dans un rapport serait lui prêter un sens qu'il n'a pas.
ECART_DISTINCTIF = 0.5

#: Classe à partir de laquelle un indicateur explique qu'un bâtiment soit mal
#: placé : 3 = « mauvais » au sens des seuils de sa méthode.
CLASSE_CONTRIBUTIVE = 3

#: Nombre maximal de contributions nommées pour un bâtiment.
CONTRIBUTIONS_MAX = 5


# ── Lecture des indicateurs demandés ─────────────────────────────────────────


def _indicateurs_propres(indicateurs):
    """Les indicateurs utilisables, dans l'ordre reçu.

    Chaque entrée attendue : `{"colonne": str, "nom": str, "seuils": list|None,
    "sens": str|None}`. `seuils` à `None` fait retomber sur l'échelle de note,
    exactement comme les statistiques le font déjà.
    """
    propres = []
    vus = set()
    for brut in indicateurs or []:
        if not isinstance(brut, dict):
            continue
        colonne = brut.get("colonne")
        if not isinstance(colonne, str) or not colonne or colonne in vus:
            continue
        vus.add(colonne)
        propres.append({
            "colonne": colonne,
            "nom": brut.get("nom") or colonne,
            "seuils": normaliser_seuils(brut.get("seuils")),
            "sens": normaliser_sens(brut.get("sens")),
        })
    return propres


# ── Statistiques de référence du parc ────────────────────────────────────────


def _mediane(valeurs):
    if not valeurs:
        return None
    ordonnees = sorted(valeurs)
    milieu = len(ordonnees) // 2
    if len(ordonnees) % 2:
        return ordonnees[milieu]
    return (ordonnees[milieu - 1] + ordonnees[milieu]) / 2.0


def _moyenne(valeurs):
    return sum(valeurs) / len(valeurs) if valeurs else None


def _ecart_type(valeurs):
    """Écart type de population. `None` si moins de deux valeurs."""
    if len(valeurs) < 2:
        return None
    moyenne = sum(valeurs) / len(valeurs)
    return math.sqrt(sum((v - moyenne) ** 2 for v in valeurs) / len(valeurs))


def _reference_du_parc(lignes, indicateurs):
    """Par indicateur : moyenne, écart type et médiane des valeurs **orientées**.

    La référence est le parc **demandé**, bâtiments non analysables compris :
    ils en font partie, et les écarter de la référence rendrait les écarts au
    parc dépendants du seuil de complétude.
    """
    reference = {}
    for indicateur in indicateurs:
        colonne = indicateur["colonne"]
        orientees, brutes = [], []
        for ligne in lignes:
            valeur = (ligne.get("valeurs") or {}).get(colonne)
            if not est_renseigne(valeur):
                continue
            brutes.append(nombre(valeur))
            orientees.append(orienter(valeur, indicateur["seuils"], indicateur["sens"]))
        reference[colonne] = {
            "renseignes": len(orientees),
            "moyenne_orientee": _moyenne(orientees),
            "ecart_type_oriente": _ecart_type(orientees),
            "mediane_orientee": _mediane(orientees),
            "moyenne_brute": _moyenne(brutes),
        }
    return reference


def _retenir_indicateurs(indicateurs, reference):
    """`(retenus, disperses, ecartes)`.

    `retenus` comptent dans la complétude et la sévérité ; `disperses` sont ceux
    qui entrent dans le vecteur de regroupement ; `ecartes` sont nommés avec leur
    raison, parce qu'un indicateur qui disparaît d'une analyse sans un mot se
    cherche longtemps.
    """
    retenus, disperses, ecartes = [], [], []
    for indicateur in indicateurs:
        stats = reference[indicateur["colonne"]]
        if stats["renseignes"] < 2:
            ecartes.append({
                "colonne": indicateur["colonne"],
                "nom": indicateur["nom"],
                "raison": (
                    "moins de deux valeurs renseignées dans le parc : ni centrable, "
                    "ni comparable. Retiré du croisement plutôt que compté manquant "
                    "pour tous les bâtiments."
                ),
            })
            continue
        retenus.append(indicateur)
        if stats["ecart_type_oriente"] and stats["ecart_type_oriente"] > 1e-12:
            disperses.append(indicateur)
        else:
            ecartes.append({
                "colonne": indicateur["colonne"],
                "nom": indicateur["nom"],
                "raison": (
                    "toutes les valeurs du parc sont identiques : l'indicateur ne "
                    "sépare aucune famille. Il reste compté dans la sévérité et la "
                    "complétude, il n'entre pas dans le regroupement."
                ),
            })
    return retenus, disperses, ecartes


# ── Un bâtiment ───────────────────────────────────────────────────────────────


def _lire_batiment(ligne, retenus, disperses, reference):
    """Ce qu'on sait d'un bâtiment avant tout regroupement."""
    valeurs = ligne.get("valeurs") or {}
    classes_par_indicateur, ecarts, brutes, manquants = {}, {}, {}, []

    for indicateur in retenus:
        colonne = indicateur["colonne"]
        valeur = valeurs.get(colonne)
        if not est_renseigne(valeur):
            manquants.append(colonne)
            continue
        brutes[colonne] = nombre(valeur)
        classes_par_indicateur[colonne] = classe(valeur, indicateur["seuils"], indicateur["sens"])
        stats = reference[colonne]
        if stats["ecart_type_oriente"] and stats["ecart_type_oriente"] > 1e-12:
            ecarts[colonne] = (
                orienter(valeur, indicateur["seuils"], indicateur["sens"])
                - stats["moyenne_orientee"]
            ) / stats["ecart_type_oriente"]

    classes_valides = [c for c in classes_par_indicateur.values() if c is not None]
    completude = (len(classes_valides) / len(retenus)) if retenus else 0.0

    # Le vecteur de regroupement : une case par indicateur dispersé, la médiane
    # du parc là où la valeur manque. `substitues` nomme ces cases, et elles
    # n'apparaissent nulle part ailleurs.
    vecteur, substitues = [], []
    for indicateur in disperses:
        colonne = indicateur["colonne"]
        stats = reference[colonne]
        if colonne in ecarts:
            vecteur.append(ecarts[colonne])
        else:
            substitues.append(colonne)
            vecteur.append(
                (stats["mediane_orientee"] - stats["moyenne_orientee"])
                / stats["ecart_type_oriente"]
            )

    return {
        "id": ligne.get("id"),
        "identifiants": ligne.get("identifiants") or {},
        "classes": classes_par_indicateur,
        "ecarts": ecarts,
        "brutes": brutes,
        "manquants": manquants,
        "substitues": substitues,
        "completude": completude,
        "severite": _moyenne(classes_valides),
        "vecteur": vecteur,
    }


def _contributions(batiment, retenus):
    """Ce qui explique la place d'un bâtiment, **sur ses valeurs réelles**.

    Les indicateurs « mauvais » ou « très mauvais » au sens de leur méthode,
    les plus sévères d'abord. Si aucun ne l'est, le plus éloigné du parc, pour
    qu'un bâtiment du classement ne soit jamais présenté sans un mot sur son
    motif.
    """
    noms = {i["colonne"]: i["nom"] for i in retenus}
    candidats = [
        {
            "indicateur": colonne,
            "nom": noms.get(colonne, colonne),
            "classe": rang,
            "valeur": batiment["brutes"].get(colonne),
            "ecart_au_parc": batiment["ecarts"].get(colonne),
        }
        for colonne, rang in batiment["classes"].items()
        if rang is not None
    ]
    contributives = [c for c in candidats if c["classe"] >= CLASSE_CONTRIBUTIVE]
    if contributives:
        contributives.sort(
            key=lambda c: (-c["classe"], -(c["ecart_au_parc"] or 0.0), c["indicateur"])
        )
        return contributives[:CONTRIBUTIONS_MAX]
    candidats.sort(key=lambda c: (-(c["ecart_au_parc"] or 0.0), c["indicateur"]))
    return candidats[:1]


# ── Regroupement ──────────────────────────────────────────────────────────────


def _silhouette(distances, etiquettes, numpy):
    """Silhouette moyenne, calculée sur une matrice de distances déjà bâtie.

    Un singleton vaut 0 par convention : il n'a pas de distance intra-classe, et
    lui donner 1 ferait préférer les découpages qui isolent un bâtiment.
    """
    etq = numpy.asarray(etiquettes)
    uniques = numpy.unique(etq)
    if uniques.size < 2:
        return 0.0
    effectif = distances.shape[0]
    moyennes = numpy.zeros((effectif, uniques.size))
    tailles = numpy.zeros(uniques.size)
    for rang, valeur in enumerate(uniques):
        masque = etq == valeur
        taille = int(masque.sum())
        tailles[rang] = taille
        moyennes[:, rang] = distances[:, masque].sum(axis=1) / taille
    index = numpy.searchsorted(uniques, etq)
    scores = numpy.zeros(effectif)
    for i in range(effectif):
        propre = int(index[i])
        taille = tailles[propre]
        if taille <= 1:
            continue  # singleton : 0
        interne = moyennes[i, propre] * taille / (taille - 1)
        autres = [r for r in range(uniques.size) if r != propre]
        externe = float(moyennes[i, autres].min())
        plus_grand = max(interne, externe)
        if plus_grand > 0:
            scores[i] = (externe - interne) / plus_grand
    return float(scores.mean())


def _distances(matrice, numpy):
    """Distances euclidiennes, par le produit de Gram : n² flottants, pas n²·d."""
    gram = matrice @ matrice.T
    carres = numpy.diag(gram)
    brut = carres[:, None] + carres[None, :] - 2.0 * gram
    return numpy.sqrt(numpy.maximum(brut, 0.0))


def _candidats_classes(classes, effectif):
    """Les nombres de classes à essayer.

    `classes=None` → de 2 à `min(8, effectif/10)` : une famille de moins de dix
    bâtiments sur un parc de six cents n'est pas une famille, c'est un reste.
    """
    plafond_structurel = min(CLASSES_MAX, effectif - 1)
    if classes is not None:
        demande = max(2, min(int(classes), plafond_structurel))
        return [demande]
    haut = min(plafond_structurel, max(2, effectif // 10))
    return list(range(2, haut + 1)) or [2]


def _sans_regroupement(raison, seuil_bascule):
    """Le détail d'un regroupement qui n'a pas eu lieu, et sa raison."""
    return {
        "methode": None,
        "methode_raison": raison,
        "seuil_bascule": seuil_bascule,
        "graine": None,
        "classes": None,
        "silhouettes": {},
        "silhouette_sur": 0,
    }


def _regrouper(vecteurs, classes, seuil_bascule, graine):
    """`(etiquettes, detail)` — les familles de profils, ou `None` et la raison.

    Un échec n'est pas une absence : la raison est rendue, le rapport l'écrit, et
    le classement, lui, est produit de toute façon.
    """
    detail = _sans_regroupement(None, seuil_bascule)
    effectif = len(vecteurs)
    dimension = len(vecteurs[0]) if vecteurs else 0

    if dimension == 0:
        detail["methode_raison"] = (
            "aucun indicateur dispersé : il n'y a rien sur quoi regrouper."
        )
        return None, detail
    if effectif < EFFECTIF_MIN:
        detail["methode_raison"] = (
            f"{effectif} bâtiment(s) analysable(s) : il en faut au moins {EFFECTIF_MIN} "
            "pour que des familles décrivent quelque chose."
        )
        return None, detail

    try:
        import numpy
        from scipy.cluster.hierarchy import fcluster, linkage
        from scipy.cluster.vq import kmeans2
    except Exception as erreur:  # pragma: no cover - dépend de l'image déployée
        detail["methode_raison"] = (
            f"regroupement indisponible ({erreur.__class__.__name__}: {erreur}) : "
            "numpy et scipy sont requis. Le classement, lui, n'en dépend pas."
        )
        return None, detail

    matrice = numpy.asarray(vecteurs, dtype=float)
    hierarchique = effectif <= seuil_bascule
    if hierarchique:
        detail["methode"] = "ward"
        detail["methode_raison"] = (
            f"classification ascendante hiérarchique (Ward) : {effectif} bâtiments, "
            f"soit au plus {seuil_bascule}. Déterministe, aucune graine."
        )
        liaison = linkage(matrice, method="ward")
    else:
        detail["methode"] = "kmeans2"
        detail["graine"] = graine
        detail["methode_raison"] = (
            f"k-moyennes à graine fixe ({graine}) : {effectif} bâtiments, au-delà du "
            f"seuil de {seuil_bascule} où la matrice des distances de Ward ne tient "
            "plus en mémoire."
        )

    # Les distances servent à la silhouette, jamais au regroupement lui-même.
    # Au-delà de SILHOUETTE_MAX, un échantillon tiré avec la graine : la matrice
    # complète coûterait n² flottants.
    if effectif <= SILHOUETTE_MAX:
        echantillon = numpy.arange(effectif)
    else:
        echantillon = numpy.random.default_rng(graine).choice(
            effectif, size=SILHOUETTE_MAX, replace=False
        )
        echantillon.sort()
    distances = _distances(matrice[echantillon], numpy)
    detail["silhouette_sur"] = int(len(echantillon))

    meilleur = None
    for k in _candidats_classes(classes, effectif):
        if hierarchique:
            etiquettes = fcluster(liaison, k, criterion="maxclust")
        else:
            _centres, brutes = kmeans2(matrice, k, minit="++", seed=graine, missing="warn")
            etiquettes = numpy.asarray(brutes) + 1
        score = _silhouette(distances, numpy.asarray(etiquettes)[echantillon], numpy)
        detail["silhouettes"][str(k)] = round(score, 4)
        if meilleur is None or score > meilleur[0]:
            meilleur = (score, k, etiquettes)

    if meilleur is None:  # pragma: no cover - _candidats_classes rend au moins un k
        detail["methode"] = None
        detail["methode_raison"] = "aucun nombre de classes essayable."
        return None, detail

    _score, k, etiquettes = meilleur
    detail["classes"] = int(k)
    return [int(e) for e in etiquettes], detail


def _renumeroter(batiments, etiquettes):
    """Renumérote les classes par sévérité moyenne croissante.

    `fcluster` et `kmeans2` numérotent dans l'ordre de leur mécanique interne :
    « la classe 3 » ne voudrait rien dire dans un rapport. Après ce passage,
    la classe 1 est la famille la moins sévère et la dernière la plus sévère.
    """
    severites = {}
    for batiment, etiquette in zip(batiments, etiquettes):
        severites.setdefault(etiquette, []).append(batiment["severite"] or 0.0)
    ordre = sorted(severites, key=lambda e: (_moyenne(severites[e]) or 0.0, e))
    correspondance = {ancienne: rang for rang, ancienne in enumerate(ordre, start=1)}
    return [correspondance[e] for e in etiquettes]


def _profils(batiments, retenus):
    """Un profil par classe : effectif, moyennes réelles, écarts, distinctifs.

    Les moyennes et les écarts d'une classe sont calculés sur les **valeurs
    réelles** de ses membres : une case substituée n'entre dans aucun des deux.
    Un indicateur que personne de la classe ne renseigne vaut `None`, et non 0.
    """
    par_classe = {}
    for batiment in batiments:
        par_classe.setdefault(batiment["classe"], []).append(batiment)

    profils = []
    for numero in sorted(par_classe):
        membres = par_classe[numero]
        moyennes, ecarts = {}, {}
        for indicateur in retenus:
            colonne = indicateur["colonne"]
            brutes = [m["brutes"][colonne] for m in membres if colonne in m["brutes"]]
            moyennes[colonne] = _moyenne(brutes)
            vus = [m["ecarts"][colonne] for m in membres if colonne in m["ecarts"]]
            ecarts[colonne] = _moyenne(vus)

        nommables = [(c, e) for c, e in ecarts.items() if e is not None]
        nommables.sort(key=lambda couple: (-abs(couple[1]), couple[0]))
        distinctifs = [c for c, e in nommables if abs(e) >= ECART_DISTINCTIF][:3]
        if not distinctifs and nommables:
            distinctifs = [nommables[0][0]]

        profils.append({
            "classe": numero,
            "effectif": len(membres),
            "severite_moyenne": _arrondir(_moyenne([m["severite"] or 0.0 for m in membres])),
            "completude_moyenne": _arrondir(_moyenne([m["completude"] for m in membres])),
            "moyennes": {c: _arrondir(v) for c, v in moyennes.items()},
            "ecarts_au_parc": {c: _arrondir(v) for c, v in ecarts.items()},
            "distinctifs": distinctifs,
        })
    return profils


def _arrondir(valeur, chiffres=4):
    return None if valeur is None else round(float(valeur), chiffres)


# ── Le croisement ─────────────────────────────────────────────────────────────


def croiser(lignes, indicateurs, *, classes=None, completude_min=0.6, pires=8,
            classement=50, seuil_bascule=SEUIL_BASCULE, graine=GRAINE):
    """Croise les indicateurs d'un parc : familles de profils, et classement.

    `lignes` : `[{"id": 101, "identifiants": {...}, "valeurs": {colonne: valeur}}]`,
    une par bâtiment de la population retenue. `indicateurs` : la liste ordonnée
    des indicateurs du croisement, chacun avec ses `seuils` et son `sens`.

    Les clés de `valeurs` et toutes celles de la réponse sont des **noms de
    colonne** — la même convention que `/v1/statsgetdata`. Le nom affiché voyage
    à côté, dans `nom`, jamais comme clé : deux conventions de clés dans une
    seule réponse finiraient par se croiser.

    Rend la réponse décrite au § 5 du document technique 11. Le classement est
    toujours produit ; le regroupement peut manquer, et dit alors pourquoi.
    """
    propres = _indicateurs_propres(indicateurs)
    lignes = [ligne for ligne in (lignes or []) if isinstance(ligne, dict)]

    if not propres:
        return _vide("aucun indicateur exploitable n'a été demandé.", completude_min, len(lignes))
    if not lignes:
        return _vide("la population est vide : aucun bâtiment à croiser.", completude_min, 0)

    reference = _reference_du_parc(lignes, propres)
    retenus, disperses, ecartes_indicateurs = _retenir_indicateurs(propres, reference)
    if not retenus:
        reponse = _vide(
            "aucun indicateur n'est renseigné sur au moins deux bâtiments du parc.",
            completude_min,
            len(lignes),
        )
        reponse["indicateurs_ecartes"] = ecartes_indicateurs
        return reponse

    lus = [_lire_batiment(ligne, retenus, disperses, reference) for ligne in lignes]

    analysables, non_analysables = [], []
    sans_aucune_valeur = 0
    for batiment in lus:
        if batiment["severite"] is None:
            sans_aucune_valeur += 1
            non_analysables.append(batiment)
        elif batiment["completude"] < completude_min:
            non_analysables.append(batiment)
        else:
            analysables.append(batiment)

    if analysables:
        etiquettes, detail = _regrouper(
            [b["vecteur"] for b in analysables], classes, seuil_bascule, graine
        )
    else:
        etiquettes, detail = None, _sans_regroupement(
            f"aucun bâtiment n'atteint le seuil de complétude de {completude_min} : "
            f"{sans_aucune_valeur} sans aucune valeur, "
            f"{len(non_analysables) - sans_aucune_valeur} trop peu renseignés.",
            seuil_bascule,
        )
    if etiquettes is not None:
        etiquettes = _renumeroter(analysables, etiquettes)
    for batiment, etiquette in zip(analysables, etiquettes or [None] * len(analysables)):
        batiment["classe"] = etiquette

    # Le classement : sévérité décroissante, puis complétude décroissante — à
    # sévérité égale, le bâtiment le mieux renseigné est le plus sûrement
    # mauvais — puis l'identifiant, pour que deux exécutions s'ordonnent pareil.
    analysables.sort(key=lambda b: (-(b["severite"] or 0.0), -b["completude"], b["id"] or 0))

    plafond = max(0, int(classement))
    detailles = analysables[:plafond] if plafond else analysables
    nombre_pires = max(0, int(pires))

    return {
        "indicateurs": [i["colonne"] for i in retenus],
        "noms": {i["colonne"]: i["nom"] for i in retenus},
        "indicateurs_disperses": [i["colonne"] for i in disperses],
        "indicateurs_ecartes": ecartes_indicateurs,
        "effectif_parc": len(lignes),
        "effectif_analyse": len(analysables),
        "ecartes": {
            "completude": len(non_analysables) - sans_aucune_valeur,
            "aucune_valeur": sans_aucune_valeur,
            "seuil": completude_min,
        },
        "methode": detail["methode"],
        "methode_raison": detail["methode_raison"],
        "seuil_bascule": detail["seuil_bascule"],
        "graine": detail["graine"],
        "classes": detail["classes"],
        "silhouettes": detail["silhouettes"],
        "silhouette_sur": detail["silhouette_sur"],
        "profils": _profils(analysables, retenus) if etiquettes is not None else [],
        "batiments": [
            {
                "id": b["id"],
                "identifiants": b["identifiants"],
                "classe": b.get("classe"),
                "severite": _arrondir(b["severite"]),
                "completude": _arrondir(b["completude"]),
                "contributions": [
                    {
                        "indicateur": c["indicateur"],
                        "nom": c["nom"],
                        "classe": c["classe"],
                        "valeur": _arrondir(c["valeur"]),
                        "ecart_au_parc": _arrondir(c["ecart_au_parc"]),
                    }
                    for c in _contributions(b, retenus)
                ],
                "substitues": b["substitues"],
                "manquants": b["manquants"],
            }
            for b in detailles
        ],
        "classement_tronque": len(detailles) < len(analysables),
        "pires": [b["id"] for b in analysables[:nombre_pires]],
        "non_analysables": [
            {
                "id": b["id"],
                "identifiants": b["identifiants"],
                "completude": _arrondir(b["completude"]),
                "renseignes": len([c for c in b["classes"].values() if c is not None]),
            }
            for b in sorted(non_analysables, key=lambda b: (b["completude"], b["id"] or 0))
        ],
    }


def _vide(raison, completude_min, effectif_parc):
    """Une réponse qui dit pourquoi elle est vide, et non une réponse vide."""
    return {
        "indicateurs": [],
        "noms": {},
        "indicateurs_disperses": [],
        "indicateurs_ecartes": [],
        "effectif_parc": effectif_parc,
        "effectif_analyse": 0,
        "ecartes": {"completude": 0, "aucune_valeur": 0, "seuil": completude_min},
        "methode": None,
        "methode_raison": raison,
        "seuil_bascule": SEUIL_BASCULE,
        "graine": None,
        "classes": None,
        "silhouettes": {},
        "silhouette_sur": 0,
        "profils": [],
        "batiments": [],
        "classement_tronque": False,
        "pires": [],
        "non_analysables": [],
    }
