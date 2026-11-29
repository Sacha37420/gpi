"""CRS de travail : forme des codes, domaine de validite, propositions.

**Aucun code EPSG, aucune emprise de validite n'est ecrit de memoire dans ce
fichier, et c'est le point du module.** Tout ce qui se rapporte a un systeme de
coordonnees -- son nom, son unite, jusqu'ou il est valable, quel autre prendre
quand il ne l'est plus -- est lu dans la base EPSG de `pyproj` au moment de s'en
servir. Un code recite de memoire est exactement ce que la regle du module
interdit au modele ; le code du module s'y soumet aussi.

Pourquoi un CRS de travail projete : un tampon de 500 m, une aire en m2, une
distance ne veulent rien dire en degres. Il vaut EPSG:2154 par defaut -- Lambert
93, conique conforme, en metres -- et c'est un attribut de l'**execution** :
toutes les couches d'une meme execution le partagent, parce que melanger deux
CRS dans une meme chaine d'operations est l'une des facons les plus courantes de
produire une carte fausse.

Ce que le Lambert 93 demande d'avouer :

* conforme n'est pas equivalent -- les angles sont preserves, les **surfaces**
  ne le sont pas exactement. Le biais reste petit sur la metropole, mais il
  existe, et l'operation d'aire le rappellera plutot que de laisser croire a
  l'exactitude ;
* **il ne vaut pas outre-mer.** Une couche antillaise reprojetee en 2154 sort de
  son domaine et devient fausse sans prevenir. D'ou `domain_check()`, qui compare
  l'emprise de la couche au domaine lu dans `pyproj`, et `suggest_working_crs()`,
  qui va **demander a pyproj** quels CRS projetes couvrent reellement cette
  emprise plutot que d'en reciter la liste.
"""

from __future__ import annotations

import math
import re
from typing import Any

from ...errors import CrsError

#: Forme d'un code EPSG. Seule la **forme** se verifie sans pyproj : savoir si
#: un code existe, et jusqu'ou il est valable, se lit dans la base EPSG.
EPSG_PATTERN = re.compile(r"^EPSG:\d{1,6}$")

#: Le code du systeme geographique mondial, seule reference commune dans
#: laquelle deux emprises de provenances differentes se comparent.
WGS84 = "EPSG:4326"

#: Tolerance sur la comparaison au domaine de validite, en degres. Une emprise
#: qui affleure sa bordure au bruit de flottant pres n'en sort pas vraiment ;
#: exiger l'inclusion stricte ferait refuser des couches parfaitement saines.
DOMAIN_TOLERANCE_DEG = 1e-6

#: Debordement maximal qu'une declaration `spec.hors_domaine` de l'utilisateur
#: peut couvrir, en degres, de n'importe quel cote. Le domaine publie par la
#: base EPSG est parfois plus etroit que l'usage reel d'un systeme -- le Lambert
#: II etendu y est borne a la France continentale, alors que la grille SAFRAN
#: de Meteo-France y est definie Corse comprise. Au-dela de cette marge, ce
#: n'est plus un bord mais un autre territoire (du Lambert 93 aux Antilles) :
#: aucune declaration ne le couvre.
HORS_DOMAINE_MAX_DEG = 2.0

#: Nombre de candidats dont on ouvre reellement la definition pour verifier leur
#: unite. La requete en rend parfois des centaines : les trier par surface de
#: validite croissante met les CRS locaux devant, et ce sont eux qu'on cherche.
_MAX_CANDIDATES_INSPECTED = 40

_CRS_HINT = (
    "Le systeme de coordonnees d'une donnee se lit dans le fichier ou se fait declarer "
    "par l'utilisateur. Les codes et leur domaine de validite sont verifies dans la base "
    "EPSG de pyproj, jamais recites de memoire."
)


def normalize_code(raw: Any, *, quoi: str = "Le systeme de coordonnees") -> str:
    """Ramene un code a la forme `EPSG:<code>`, ou refuse en disant laquelle est attendue.

    Accepte au passage la forme URN que porte un GeoJSON interne
    (`urn:ogc:def:crs:EPSG::2154`), parce que c'est celle que le fichier ecrit
    lui-meme. Tout le reste -- « lambert93 », « 2154 » nu, un WKT complet -- est
    refuse : deviner ce qu'un libelle libre veut dire est precisement la
    porte par laquelle une couche entiere se decale de plusieurs centaines de
    metres sans que rien ne le signale.
    """
    texte = str(raw if raw is not None else "").strip().replace(" ", "").upper()
    texte = texte.replace("URN:OGC:DEF:CRS:EPSG::", "EPSG:").replace("EPSG::", "EPSG:")
    if not EPSG_PATTERN.match(texte):
        raise CrsError(
            f"{quoi} doit s'ecrire 'EPSG:<code>' (recu : {raw!r}). Un libelle libre ne se "
            "traduit pas en code : demande a l'utilisateur celui de sa donnee. Un fichier "
            "qui porte son CRS n'a pas besoin qu'on le declare.",
            hint=_CRS_HINT,
        )
    return texte


def crs_details(code: str, *, quoi: str = "Le systeme de coordonnees") -> dict[str, Any]:
    """Ce que la base EPSG de `pyproj` dit d'un code : nom, unite, domaine.

    C'est la seule source de verite du module sur un CRS. `area_of_use` peut
    valoir `None` -- certains codes n'en declarent pas -- et cette absence se
    propage telle quelle : une couche dont le domaine est inconnu ne sera pas
    refusee, elle sera signalee.
    """
    from pyproj import CRS
    from pyproj.exceptions import CRSError as PyprojCrsError

    normalise = normalize_code(code, quoi=quoi)
    try:
        crs = CRS.from_user_input(normalise)
    except PyprojCrsError as exc:
        raise CrsError(
            f"{quoi} '{normalise}' est introuvable dans la base EPSG de pyproj : {exc}",
            hint=_CRS_HINT,
        ) from exc

    domaine = crs.area_of_use
    axes = list(crs.axis_info or [])
    return {
        "code": normalise,
        "name": crs.name,
        "epsg": crs.to_epsg(),
        "kind": "geographique" if crs.is_geographic else "projete",
        "unit": axes[0].unit_name if axes else "inconnue",
        "area_of_use": None
        if domaine is None
        else {
            "name": domaine.name,
            "west": float(domaine.west),
            "south": float(domaine.south),
            "east": float(domaine.east),
            "north": float(domaine.north),
        },
    }


def is_metric(details: dict[str, Any]) -> bool:
    """Vrai si les coordonnees de ce CRS se comptent en metres."""
    return "metre" in str(details.get("unit", "")).lower().replace("meter", "metre")


def working_crs_details(code: str) -> dict[str, Any]:
    """Detail d'un CRS de travail, refuse s'il ne rend pas des metres.

    Un tampon de 500 m, une aire en m2 ou une distance n'ont aucun sens en
    degres : accepter un CRS geographique comme CRS de travail rendrait des
    nombres parfaitement presentables et faux de plusieurs ordres de grandeur.
    """
    details = crs_details(code, quoi="Le CRS de travail")
    if details["kind"] == "geographique" or not is_metric(details):
        raise CrsError(
            f"Le CRS de travail {details['code']} ({details['name']}) est "
            f"{details['kind']} et s'exprime en {details['unit']} : un tampon, une aire "
            "ou une distance n'y voudraient rien dire. Choisis un CRS projete en metres.",
            hint=_CRS_HINT,
        )
    return details


def to_wgs84_bounds(
    bounds: tuple[float, float, float, float], code: str
) -> tuple[float, float, float, float]:
    """Emprise ramenee en longitude / latitude, seule reference de comparaison.

    `transform_bounds` echantillonne le pourtour du rectangle plutot que ses
    quatre coins : sur une projection conique, le bord nord d'une emprise est un
    arc, et ne transformer que les coins rognerait ce que la couche couvre
    reellement.
    """
    valeurs = _finite_bounds(bounds)
    if normalize_code(code) == WGS84:
        return valeurs

    from pyproj import Transformer

    transformer = Transformer.from_crs(normalize_code(code), WGS84, always_xy=True)
    transformees = transformer.transform_bounds(*valeurs)
    return _finite_bounds(transformees, quoi="L'emprise reprojetee en WGS84")


def domain_check(
    bounds_wgs84: tuple[float, float, float, float], details: dict[str, Any]
) -> dict[str, Any]:
    """Compare une emprise au domaine de validite lu dans `pyproj`.

    Rend le detail plutot qu'un simple oui / non : un refus doit pouvoir dire de
    combien de degres et de quel cote la couche deborde, sinon l'agent ne sait
    pas si sa donnee est ultramarine ou si elle porte simplement une entite
    aberrante.
    """
    domaine = details.get("area_of_use")
    if domaine is None:
        return {
            "known": False,
            "inside": True,
            "domain": None,
            "overflow": [],
            "max_overflow_deg": 0.0,
            "message": (
                f"{details['code']} ne declare pas de domaine de validite dans la base "
                "EPSG : rien ne permet de verifier que la couche y est."
            ),
        }

    west, south, east, north = bounds_wgs84
    ecarts = {
        "ouest": domaine["west"] - west,
        "sud": domaine["south"] - south,
        "est": east - domaine["east"],
        "nord": north - domaine["north"],
    }
    debords = [
        f"{cote} de {ecart:.3f} deg" for cote, ecart in ecarts.items() if ecart > DOMAIN_TOLERANCE_DEG
    ]

    return {
        "known": True,
        "inside": not debords,
        "domain": domaine,
        "overflow": debords,
        "max_overflow_deg": max(0.0, *ecarts.values()),
        "message": (
            f"L'emprise tient dans le domaine de validite de {details['code']} "
            f"({domaine['name']})."
            if not debords
            else f"L'emprise deborde du domaine de validite de {details['code']} "
            f"({domaine['name']}) : {', '.join(debords)}."
        ),
    }


def suggest_working_crs(
    bounds_wgs84: tuple[float, float, float, float], *, limit: int = 4
) -> list[dict[str, Any]]:
    """CRS projetes en metres qui couvrent reellement cette emprise, selon `pyproj`.

    **Rien n'est recite ici.** La question est posee a la base EPSG -- « quels
    CRS projetes contiennent cette emprise ? » --, les reponses sont triees par
    surface de validite croissante, ce qui met les systemes locaux devant les
    systemes continentaux, puis filtrees sur l'unite metre.

    Rend une liste vide plutot que de lever : ne pas savoir quoi proposer est un
    moins mauvais resultat que proposer un code invente, et l'appelant sait
    alors demander a l'utilisateur.
    """
    try:
        from pyproj.aoi import AreaOfInterest
        from pyproj.database import query_crs_info
        from pyproj.enums import PJType
    except Exception:  # noqa: BLE001 - une pyproj trop ancienne ne doit pas casser le refus
        return []

    west, south, east, north = _finite_bounds(bounds_wgs84)
    try:
        candidats = query_crs_info(
            auth_name="EPSG",
            pj_types=PJType.PROJECTED_CRS,
            area_of_interest=AreaOfInterest(
                west_lon_degree=west,
                south_lat_degree=south,
                east_lon_degree=east,
                north_lat_degree=north,
            ),
            contains=True,
            allow_deprecated=False,
        )
    except Exception:  # noqa: BLE001 - diagnostic, jamais bloquant
        return []

    candidats = [info for info in candidats if getattr(info, "area_of_use", None) is not None]
    candidats.sort(key=_domain_area)

    propositions: list[dict[str, Any]] = []
    for info in candidats[:_MAX_CANDIDATES_INSPECTED]:
        try:
            details = crs_details(f"EPSG:{info.code}")
        except CrsError:  # pragma: no cover - code annonce par la base mais illisible
            continue
        if details["kind"] == "geographique" or not is_metric(details):
            continue
        propositions.append(
            {
                "code": details["code"],
                "name": details["name"],
                "area_of_use": details["area_of_use"],
            }
        )
        if len(propositions) >= limit:
            break
    return propositions


def outside_domain_error(
    details: dict[str, Any],
    verdict: dict[str, Any],
    bounds_wgs84: tuple[float, float, float, float],
    *,
    declaration_refusee: bool = False,
    declaration_possible: bool = True,
) -> CrsError:
    """Le refus d'une couche hors domaine, avec les CRS que `pyproj` propose a la place.

    Refuser sans proposer laisserait l'agent chercher un code de tete -- c'est-a-dire
    faire exactement ce que ce module lui interdit.

    Quand le debordement reste sous `HORS_DOMAINE_MAX_DEG`, le refus dit aussi
    qu'une declaration de l'utilisateur peut l'accepter -- la decision lui
    revient, jamais a l'agent. `declaration_refusee` : une declaration a ete
    faite, mais le debordement depasse ce qu'elle peut couvrir.
    `declaration_possible=False` pour un lecteur qui ne sait pas l'honorer (le
    raster) : proposer une declaration sans effet serait pire que se taire.
    """
    marge = ""
    if declaration_refusee:
        marge = (
            f" La declaration `spec.hors_domaine` ne couvre qu'un debordement de "
            f"{HORS_DOMAINE_MAX_DEG} deg au plus ; celui-ci atteint "
            f"{verdict['max_overflow_deg']:.3f} deg : ce n'est plus un bord, c'est un autre "
            "territoire."
        )
    elif declaration_possible and verdict.get("max_overflow_deg", 0.0) <= HORS_DOMAINE_MAX_DEG:
        marge = (
            " Si l'utilisateur sait que ce CRS est utilise au-dela de son domaine publie "
            "(une grille de reference definie dans ce systeme, par exemple), c'est a LUI "
            'de l\'accepter : `spec.hors_domaine = {"accepte": true, "origine": '
            '"utilisateur"}` sur la source. Demande-le-lui, ne le declare pas de toi-meme.'
        )
    propositions = suggest_working_crs(bounds_wgs84)
    if propositions:
        remplacants = "; ".join(f"{p['code']} ({p['name']})" for p in propositions)
        suite = (
            " CRS projetes en metres qui couvrent cette emprise, d'apres la base EPSG de "
            f"pyproj : {remplacants}. Demande a l'utilisateur lequel est le CRS de travail "
            "de son territoire, puis ouvre l'execution avec `spec.crs_travail`."
        )
    else:
        suite = (
            " La base EPSG n'a propose aucun CRS projete en metres couvrant cette emprise : "
            "demande son CRS de travail a l'utilisateur et passe-le dans `spec.crs_travail`."
        )
    return CrsError(
        f"{verdict['message']} Reprojeter cette couche vers {details['code']} la rendrait "
        f"fausse sans prevenir.{marge}{suite}",
        hint=_CRS_HINT,
    )


def _domain_area(info: Any) -> float:
    """Surface approchee du domaine de validite, en degres carres.

    Sert uniquement a classer des candidats : un CRS local passe avant un CRS
    continental. Aucun besoin d'exactitude geodesique pour cela.
    """
    domaine = info.area_of_use
    return abs(domaine.east - domaine.west) * abs(domaine.north - domaine.south)


def _finite_bounds(
    bounds: Any, *, quoi: str = "L'emprise"
) -> tuple[float, float, float, float]:
    """Emprise en quatre flottants finis, ou refus.

    Une couche vide ou entierement sans geometrie rend des bornes `nan` : les
    laisser passer produirait un domaine de validite « verifie » sur du vide.
    """
    try:
        valeurs = tuple(float(v) for v in bounds)
    except (TypeError, ValueError) as exc:
        raise CrsError(f"{quoi} n'est pas exploitable : {bounds!r}", hint=_CRS_HINT) from exc
    if len(valeurs) != 4 or any(math.isnan(v) or math.isinf(v) for v in valeurs):
        raise CrsError(
            f"{quoi} n'est pas exploitable : {bounds!r}. Une couche sans aucune geometrie "
            "valide n'a pas d'emprise, et rien ne peut etre verifie sur elle.",
            hint=_CRS_HINT,
        )
    return valeurs[0], valeurs[1], valeurs[2], valeurs[3]


__all__ = [
    "DOMAIN_TOLERANCE_DEG",
    "EPSG_PATTERN",
    "HORS_DOMAINE_MAX_DEG",
    "WGS84",
    "crs_details",
    "domain_check",
    "is_metric",
    "normalize_code",
    "outside_domain_error",
    "suggest_working_crs",
    "to_wgs84_bounds",
    "working_crs_details",
]
