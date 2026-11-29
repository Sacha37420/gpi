"""
Banc d'essai : trois modèles de la DINUM sur le même document.

**Ce que le rapport mesure, et ce qu'il ne mesure pas.** Il mesure une
**dispersion** — les modèles disent-ils la même chose ? — et un **taux de
remplissage**. Il ne mesure pas la justesse, et c'est une limite de fond, pas
une lacune à combler plus tard : *l'unanimité n'est pas la vérité*. Trois
modèles de lignée voisine se trompent aux mêmes endroits, et un `geo_adresse`
mal rattaché le sera identiquement par les trois. Une concordance est donc
l'absence d'un signal, pas une preuve ; un désaccord, lui, est un signal
fiable qu'il y a là quelque chose à relire.

C'est pourquoi **ce module ne désigne aucun gagnant**. Il classe, il chiffre le
coût, et la personne épingle `ALBERT_MODEL_TEXT`.

**Trois invariants de méthode.**

1. **Une seule lecture.** Le document est OCRisé — ou converti — **une fois**,
   et le même texte part vers les trois modèles. Trois OCR du même PDF
   tripleraient la facture à la page, et surtout les modèles ne liraient plus
   le même texte : la comparaison ne voudrait plus rien dire.
2. **Un seul découpage.** Les enregistrements sont délimités une fois, avant la
   comparaison. Un écart entre deux modèles est alors un écart d'extraction,
   jamais un écart de découpage.
3. **Un modèle en panne n'est pas un mauvais modèle.** Une erreur est confinée
   à l'appel qui l'a produite ; un modèle qui n'a jamais répondu est retiré des
   dénominateurs, parce que l'y laisser le ferait passer pour un modèle qui ne
   trouve rien. Son absence est dite explicitement.

**Le chiffre de tête est l'intersection** : la part des champs que *tous* les
modèles ont remplie **avec des valeurs concordantes**. C'est le seul taux qui
dise ce qu'on pourrait écrire sans relecture humaine. L'union, elle, est le
plafond théorique — à relire champ par champ.

**Deux dénominateurs, et il faut les deux.** Les champs *soumis* sont ceux de
toutes les méthodes, comme en production ; les champs *du parc* sont ceux que
la table du groupe porte réellement, donc les seuls applicables. Un taux
calculé sur 372 champs ne veut rien dire ; un taux calculé sur un ensemble
différent de celui que la production soumet ne la prédit pas. On rend donc les
taux sur les champs du parc, et le nombre de champs soumis à côté.
"""

import logging
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings

from ..albert import catalog
from ..albert.client import AlbertUsage
from ..albert.errors import AlbertError, AlbertModelNotFound
from .extraction import extract_from_text

logger = logging.getLogger("pyabcd.albert")

#: Nombre de modèles comparés par défaut. Trois : au-delà, le coût croît
#: linéairement sans que la dispersion en dise beaucoup plus.
NB_MODELES_DEFAUT = 3

#: Qualification de l'accord sur un champ, pour un enregistrement donné.
ACCORD_UNANIME = "unanime"
#: Tous ceux qui ont répondu sont d'accord, mais tous n'ont pas répondu. Le
#: silence n'est **pas** un désaccord : un modèle qui s'abstient n'a pas tort.
ACCORD_CONCORDANT = "concordant"
ACCORD_MAJORITAIRE = "majoritaire"
ACCORD_PARTAGE = "partage"
ACCORD_UNIQUE = "unique"

#: Accords qui demandent une relecture humaine.
ACCORDS_EN_DESACCORD = (ACCORD_MAJORITAIRE, ACCORD_PARTAGE)

#: Exemples conservés par champ dans l'agrégat. Assez pour juger une règle,
#: pas assez pour que le rapport devienne le document lui-même.
MAX_EXEMPLES = 5


# ----------------------------------------------------------------------
# Choix des modèles
# ----------------------------------------------------------------------

def modeles_a_comparer(client, demandes=None, *, nombre=NB_MODELES_DEFAUT):
    """Modèles à comparer, vérifiés contre le catalogue de la clé.

    Trois sources, dans cet ordre : les noms passés par l'appelant, le réglage
    `ALBERT_MODELS_BENCH`, puis les premiers modèles de génération du
    catalogue **dans l'ordre déterministe de `catalog.ordonner`** — le même
    que celui du choix automatique, pour que le banc compare par défaut le
    modèle qui sert en production et ses deux suivants, et non trois modèles
    au hasard.

    Un nom demandé mais absent du catalogue lève : si l'on veut comparer un
    modèle précis, le remplacer en silence par un autre fausserait tout.
    """
    explicites = demandes or _regles()
    if explicites:
        for nom in explicites:
            if catalog.find_model(client, nom) is None:
                servis = [m["id"] for m in catalog.models_for_role(client, "text")]
                raise AlbertModelNotFound(
                    f"Le modèle « {nom} » est absent du catalogue Albert de cette clé. "
                    f"Modèles de génération servis : {', '.join(servis) or 'aucun'}.",
                    model=nom,
                )
        return list(explicites)

    candidats = catalog.ordonner(catalog.models_for_role(client, "text"))
    if not candidats:
        raise AlbertModelNotFound(
            "Aucun modèle de génération n'est servi pour cette clé Albert : "
            "vérifier ses droits avec /v1/me."
        )
    # Le modèle de production d'abord, y compris s'il est épinglé hors de tête.
    production = catalog.resolve_model(client, "text")
    noms = [production] + [m["id"] for m in candidats if m["id"] != production]
    return noms[:nombre]


def _regles():
    brut = getattr(settings, "ALBERT_MODELS_BENCH", None)
    if not brut:
        return []
    if isinstance(brut, str):
        return [nom.strip() for nom in brut.split(",") if nom.strip()]
    return [str(nom).strip() for nom in brut if str(nom).strip()]


# ----------------------------------------------------------------------
# Comparaison
# ----------------------------------------------------------------------

def extraire_tout(client, parts, fields, modeles, *, source_label="Document OCRisé",
                  nouveau_client=None, parallelisme=1):
    """Extrait chaque part avec chaque modèle, une panne restant confinée à son appel.

    En parallèle, chaque appel reçoit son client par `nouveau_client` : une
    session HTTP et un cumul d'usage ne se partagent pas entre fils. Les
    résultats sont relevés dans l'ordre des tâches, donc de façon reproductible.
    """
    resultat = {"extraits": {}, "erreurs": {}, "usages": {}, "tronquees": {},
                "echecs": {}, "premiere_erreur": None}

    def executer(part, modele):
        if nouveau_client is None:
            return extract_from_text(client, part["text"], fields,
                                     model=modele, source_label=source_label)
        with nouveau_client() as propre:
            return extract_from_text(propre, part["text"], fields,
                                     model=modele, source_label=source_label)

    def relever(part, modele, lire):
        try:
            extrait = lire()
        except AlbertError as exc:
            # Confiné à l'appel : les autres modèles et les autres parts
            # restent exploitables, et le motif est compté.
            erreurs = resultat["erreurs"].setdefault(modele, {})
            erreurs[exc.code] = erreurs.get(exc.code, 0) + 1
            resultat["echecs"].setdefault(part["index"], {})[modele] = exc.code
            resultat["premiere_erreur"] = resultat["premiere_erreur"] or exc
            logger.warning("comparaison : %s en échec sur la part %s (%s)",
                           modele, part["index"], exc.code)
            return
        resultat["extraits"][(part["index"], modele)] = extrait
        resultat["usages"][modele] = resultat["usages"].get(modele, AlbertUsage()) + extrait["usage"]
        if extrait["truncated"]:
            resultat["tronquees"][modele] = resultat["tronquees"].get(modele, 0) + 1

    taches = [(part, modele) for part in parts for modele in modeles]
    if parallelisme > 1 and len(taches) > 1:
        with ThreadPoolExecutor(max_workers=parallelisme) as pool:
            futurs = [(p, m, pool.submit(executer, p, m)) for p, m in taches]
            for part, modele, futur in futurs:
                relever(part, modele, futur.result)
    else:
        for part, modele in taches:
            relever(part, modele, lambda p=part, m=modele: executer(p, m))
    return resultat


def comparer(client, parts, fields, modeles, *, noms_applicables=None,
             source_label="Document OCRisé"):
    """Extrait chaque part avec chaque modèle, puis compare. Rend le rapport.

    `parts` vient de `splitting.split_into_records` — le découpage est donc
    déjà fait, et commun aux trois modèles. `noms_applicables` est la liste des
    champs que le parc porte réellement ; à défaut, tous les champs soumis sont
    tenus pour applicables.
    """
    noms_soumis = [champ["name"] for champ in fields]
    applicables = [nom for nom in noms_soumis
                   if noms_applicables is None or nom in set(noms_applicables)]

    extraction = extraire_tout(client, parts, fields, modeles, source_label=source_label)
    extraits = extraction["extraits"]
    erreurs = extraction["erreurs"]
    usages = extraction["usages"]
    tronquees = extraction["tronquees"]

    actifs = [m for m in modeles
              if any((part["index"], m) in extraits for part in parts)]

    par_enregistrement = [
        _comparer_une_part(part, actifs, extraits, noms_soumis) for part in parts
    ]

    rapport = {
        "modeles": _etat_des_modeles(modeles, actifs, usages, erreurs, tronquees),
        "denominateurs": {
            "champs_soumis": len(noms_soumis),
            "champs_du_parc": len(applicables),
            "enregistrements": len(parts),
        },
        "incoherences": {
            "par_enregistrement": par_enregistrement,
            "par_champ": _incoherences_par_champ(par_enregistrement),
        },
        "remplissage": _remplissage(parts, actifs, extraits, applicables),
        "avertissements": _avertissements(modeles, actifs, tronquees, erreurs),
    }
    _journaliser(rapport)
    return rapport


def _comparer_une_part(part, actifs, extraits, noms_soumis):
    """Champs sur lesquels au moins un modèle s'est prononcé, et leur accord."""
    presents = [m for m in actifs if (part["index"], m) in extraits]
    champs = []

    for nom in noms_soumis:
        valeurs = {}
        for modele in presents:
            valeur = extraits[(part["index"], modele)]["values"].get(nom)
            if valeur not in (None, ""):
                valeurs[modele] = valeur
        if not valeurs:
            continue

        classes = _classes(valeurs)
        accord = _accord(classes, len(valeurs), len(presents))
        champs.append({
            "champ": nom,
            "repondants": len(valeurs),
            "interroges": len(presents),
            "accord": accord,
            "ecart_relatif": _ecart_relatif(classes),
            "classes": [
                {
                    "valeur": classe["valeur"],
                    "modeles": classe["modeles"],
                    "citations": {
                        m: (extraits[(part["index"], m)]["provenance"].get(nom) or {}).get("citation")
                        for m in classe["modeles"]
                    },
                    "libelles_source": {
                        m: (extraits[(part["index"], m)]["provenance"].get(nom) or {}).get("libelle_source")
                        for m in classe["modeles"]
                    },
                }
                for classe in classes
            ],
        })

    en_desaccord = sum(1 for c in champs if c["accord"] in ACCORDS_EN_DESACCORD)
    return {
        "enregistrement": part["index"],
        "intitule": part.get("intitule") or "",
        "pages": part.get("pages") or [],
        "champs_renseignes": len(champs),
        "champs_en_desaccord": en_desaccord,
        "champs": champs,
    }


def _classes(valeurs):
    """Regroupe les modèles par valeur **concordante**, pas par chaîne égale.

    « 1234,50 » et « 1234.5 » sont le même nombre : les compter comme deux
    désaccords ferait payer un examen humain pour une différence de virgule.
    La concordance est celle de l'enrichissement — `valeurs_concordent` —, et
    non une seconde implémentation : deux comparateurs finiraient par divergir,
    et le même couple de valeurs serait un conflit ici et pas là.
    """
    # Import différé : `enrichment.matching` importe `documents.matching`, et
    # importer l'inverse au chargement du module ferait dépendre tout le
    # paquet `documents` du paquet `enrichment`.
    from ..enrichment.matching import valeurs_concordent

    classes = []
    for modele, valeur in valeurs.items():
        for classe in classes:
            if valeurs_concordent(classe["valeur"], valeur):
                classe["modeles"].append(modele)
                break
        else:
            classes.append({"valeur": valeur, "modeles": [modele]})
    return classes


def _accord(classes, repondants, interroges):
    if repondants <= 1:
        return ACCORD_UNIQUE
    if len(classes) == 1:
        return ACCORD_UNANIME if repondants == interroges else ACCORD_CONCORDANT
    tailles = sorted((len(c["modeles"]) for c in classes), reverse=True)
    return ACCORD_MAJORITAIRE if tailles[0] > tailles[1] else ACCORD_PARTAGE


def _ecart_relatif(classes):
    """Écart relatif entre les valeurs numériques en présence. `None` sinon.

    Utile à l'œil : 1945 contre 1974 ne diffèrent que de 1,5 %, et ce sont
    pourtant deux dates de construction distinctes. Le chiffre ne tranche
    rien — il dit seulement si le désaccord porte sur un ordre de grandeur ou
    sur une décimale.
    """
    if len(classes) < 2:
        return None
    nombres = []
    for classe in classes:
        nombre = _nombre(classe["valeur"])
        if nombre is None:
            return None
        nombres.append(nombre)
    echelle = max(abs(n) for n in nombres)
    if not echelle:
        return None
    return round((max(nombres) - min(nombres)) / echelle, 4)


def _nombre(valeur):
    try:
        return float(str(valeur).replace(",", ".").replace(" ", ""))
    except (TypeError, ValueError):
        return None


def _incoherences_par_champ(par_enregistrement):
    """Agrège par champ, et classe par **dispersion**.

    C'est la sortie la plus actionnable du rapport : un champ en tête de ce
    classement signale presque toujours une **aide de champ insuffisante** —
    donc une correction à faire dans `inputs.help`, pas dans le code. Les
    modèles ne s'y accordent pas parce que le champ ne dit pas assez ce qu'il
    attend.
    """
    agregats = {}
    for enreg in par_enregistrement:
        for champ in enreg["champs"]:
            agregat = agregats.setdefault(champ["champ"], {
                "champ": champ["champ"],
                "enregistrements_renseignes": 0,
                "accords": {},
                "exemples": [],
            })
            agregat["enregistrements_renseignes"] += 1
            agregat["accords"][champ["accord"]] = agregat["accords"].get(champ["accord"], 0) + 1
            if champ["accord"] in ACCORDS_EN_DESACCORD and len(agregat["exemples"]) < MAX_EXEMPLES:
                agregat["exemples"].append({
                    "enregistrement": enreg["enregistrement"],
                    "classes": champ["classes"],
                    "ecart_relatif": champ["ecart_relatif"],
                })

    lignes = []
    for agregat in agregats.values():
        en_desaccord = sum(agregat["accords"].get(a, 0) for a in ACCORDS_EN_DESACCORD)
        total = agregat["enregistrements_renseignes"]
        agregat["en_desaccord"] = en_desaccord
        agregat["dispersion"] = round(en_desaccord / total, 4) if total else 0.0
        lignes.append(agregat)

    lignes.sort(key=lambda a: (-a["dispersion"], -a["en_desaccord"], a["champ"]))
    return lignes


# ----------------------------------------------------------------------
# Taux de remplissage
# ----------------------------------------------------------------------

def _remplissage(parts, actifs, extraits, applicables):
    """Taux par champ, par enregistrement, et global.

    `intersection` exige **tous les modèles actifs et une seule classe de
    valeurs** : c'est ce qu'on pourrait écrire sans relecture. `union` est ce
    qu'on obtiendrait en combinant les trois, et il demande un examen champ par
    champ. Les deux sont nécessaires : l'un dit le plancher sûr, l'autre le
    plafond atteignable.
    """
    valeurs = {}
    for part in parts:
        for modele in actifs:
            extrait = extraits.get((part["index"], modele))
            if extrait is None:
                continue
            for nom, valeur in (extrait["values"] or {}).items():
                if valeur not in (None, ""):
                    valeurs[(part["index"], nom, modele)] = valeur

    def rempli(index, nom, modele):
        return (index, nom, modele) in valeurs

    def accord_total(index, nom):
        presentes = {m: valeurs[(index, nom, m)] for m in actifs if rempli(index, nom, m)}
        if len(presentes) != len(actifs) or not actifs:
            return False
        return len(_classes(presentes)) == 1

    indices = [part["index"] for part in parts]

    par_champ = []
    for nom in applicables:
        par_modele = {
            m: _taux(sum(1 for i in indices if rempli(i, nom, m)), len(indices))
            for m in actifs
        }
        union = sum(1 for i in indices if any(rempli(i, nom, m) for m in actifs))
        intersection = sum(1 for i in indices if accord_total(i, nom))
        par_champ.append({
            "champ": nom,
            "par_modele": par_modele,
            "union": _taux(union, len(indices)),
            "intersection": _taux(intersection, len(indices)),
        })
    par_champ.sort(key=lambda ligne: (-(ligne["union"] or 0), ligne["champ"]))

    par_enregistrement = []
    for index in indices:
        par_modele = {
            m: _taux(sum(1 for nom in applicables if rempli(index, nom, m)), len(applicables))
            for m in actifs
        }
        union = sum(1 for nom in applicables if any(rempli(index, nom, m) for m in actifs))
        intersection = sum(1 for nom in applicables if accord_total(index, nom))
        par_enregistrement.append({
            "enregistrement": index,
            "par_modele": par_modele,
            "union": _taux(union, len(applicables)),
            "intersection": _taux(intersection, len(applicables)),
        })

    cases = len(indices) * len(applicables)
    return {
        "par_champ": par_champ,
        "par_enregistrement": par_enregistrement,
        "global": {
            "par_modele": {
                m: _taux(sum(1 for i in indices for nom in applicables if rempli(i, nom, m)), cases)
                for m in actifs
            },
            "union": _taux(
                sum(1 for i in indices for nom in applicables
                    if any(rempli(i, nom, m) for m in actifs)), cases),
            "intersection": _taux(
                sum(1 for i in indices for nom in applicables if accord_total(i, nom)), cases),
        },
    }


def _taux(numerateur, denominateur):
    """Part dans [0, 1], arrondie. `None` quand il n'y a rien à diviser.

    `None` et non `0.0` : « aucun champ applicable » n'est pas « aucun champ
    rempli », et afficher 0 % ferait croire à un échec là où il n'y a pas de
    mesure.
    """
    if not denominateur:
        return None
    return round(numerateur / denominateur, 4)


# ----------------------------------------------------------------------
# État des modèles et avertissements
# ----------------------------------------------------------------------

def _etat_des_modeles(modeles, actifs, usages, erreurs, tronquees):
    etats = []
    for modele in modeles:
        usage = usages.get(modele)
        etats.append({
            "modele": modele,
            "repondu": modele in actifs,
            "erreurs": erreurs.get(modele, {}),
            "parts_tronquees": tronquees.get(modele, 0),
            "usage": usage.as_dict() if usage is not None else None,
        })
    return etats


def _avertissements(modeles, actifs, tronquees, erreurs):
    """Ce qui empêche de lire le rapport au premier degré.

    Un modèle dont la fenêtre a tronqué la source n'a pas « moins bien
    extrait » : il a lu moins de document. Le taire ferait condamner un modèle
    pour la taille de sa fenêtre, ce qui est une information utile mais pas la
    même.
    """
    messages = []
    muets = [m for m in modeles if m not in actifs]
    if muets:
        messages.append(
            "Aucune réponse de " + ", ".join(muets) +
            " : ces modèles sont retirés des taux et de la comparaison. "
            "Les y laisser les ferait passer pour des modèles qui ne trouvent rien."
        )
    for modele, nombre in sorted(tronquees.items()):
        messages.append(
            f"{modele} : {nombre} part(s) tronquée(s) faute de fenêtre de contexte. "
            "Son taux de remplissage porte donc sur un document plus court que "
            "celui des autres."
        )
    for modele, codes in sorted(erreurs.items()):
        if modele in actifs:
            messages.append(
                f"{modele} : {sum(codes.values())} appel(s) en échec "
                f"({', '.join(sorted(codes))}) — ses taux portent sur les parts restantes."
            )
    return messages


def _journaliser(rapport):
    global_ = rapport["remplissage"]["global"]
    logger.info(
        "banc d'essai modeles=%s enregistrements=%s champs_parc=%s "
        "intersection=%s union=%s cout=%s",
        ",".join(e["modele"] for e in rapport["modeles"]),
        rapport["denominateurs"]["enregistrements"],
        rapport["denominateurs"]["champs_du_parc"],
        global_["intersection"], global_["union"],
        {e["modele"]: round((e["usage"] or {}).get("cost", 0.0), 6) for e in rapport["modeles"]},
    )
