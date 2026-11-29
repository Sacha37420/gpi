"""
Fiabilité d'appariement — ce que l'ancien enrichissement ne notait jamais.

Trois notions, et il faut les tenir séparées :

- la **méthode** par laquelle un bâtiment du parc a été relié à un
  enregistrement d'une source : jointure sur la clé BAN, géocodage, boîte
  englobante, rapprochement d'adresse ;
- le **score** de ce rapprochement, dans [0, 1] ;
- la **maille** que la source décrit, qui ne dépend pas du rapprochement du
  tout : la BDNB décrit un `batiment_groupe`, un DPE décrit un bâtiment voire
  une partie de bâtiment, un identifiant RNB à la maille publique peut couvrir
  un ensemble de bâtiments.

La maille est la plus facile à oublier et la plus coûteuse à ignorer. Une
valeur appariée à 0,99 sur un groupe de cinq bâtiments ne dit rien de précis
sur l'un d'eux ; une valeur appariée à 0,7 sur le bâtiment lui-même en dit
davantage. C'est pourquoi `Appariement` porte `maille` et
`batiments_partageant_la_cle` : sans ces deux champs, l'arbitrage entre deux
sources discordantes n'a pas de quoi trancher, et ils ne se reconstituent pas
après coup.

Le niveau de fiabilité commande l'écriture, et c'est le seul endroit où cette
règle est écrite : **haute** écrit, **moyenne** propose, **basse** et
**écarté** n'écrivent ni ne proposent — mais conservent leur motif.
"""

from ..documents.matching import normalize_for_distance, normalized_distance
from .geo import distance_m

# --- Maille décrite par une source -----------------------------------------

MAILLE_GROUPE = "groupe"
MAILLE_BATIMENT = "batiment"
MAILLE_PARTIE = "partie_batiment"

#: Maille *par défaut* de chaque source. Le DPE est le seul cas où elle se
#: raffine au cas par cas : un enregistrement portant `partie_batiment`,
#: `etage` ou `numero_lot` décrit moins qu'un bâtiment entier.
MAILLE_PAR_SOURCE = {
    "adresse": MAILLE_BATIMENT,
    "rnb": MAILLE_GROUPE,
    "bdnb": MAILLE_GROUPE,
    "dpe_tertiaire": MAILLE_BATIMENT,
}

#: Ordre de finesse croissante. Sert à comparer deux mailles sans écrire de
#: cascade de `if` chez les appelants.
FINESSE = {MAILLE_GROUPE: 0, MAILLE_BATIMENT: 1, MAILLE_PARTIE: 2}


# --- Niveau de fiabilité ---------------------------------------------------

HAUTE = "haute"
MOYENNE = "moyenne"
BASSE = "basse"
ECARTE = "ecarte"

#: Seuls les appariements de niveau haut autorisent une écriture.
NIVEAUX_ECRIVABLES = {HAUTE}
#: Les moyens sont proposés à l'utilisateur, jamais écrits.
NIVEAUX_PROPOSABLES = {MOYENNE}

#: Ordre croissant des niveaux. Sert à plafonner une fiabilité par une autre.
ORDRE_FIABILITE = {ECARTE: 0, BASSE: 1, MOYENNE: 2, HAUTE: 3}


# --- Méthodes ---------------------------------------------------------------

METHODE_CLE_BAN = "cle_ban"
METHODE_GEOCODAGE = "geocodage"
METHODE_BBOX = "bbox"
METHODE_ADRESSE = "adresse"


# --- Seuils ----------------------------------------------------------------

#: API Adresse : au-dessus, un `housenumber` est tenu pour sûr.
ADRESSE_SCORE_HAUT = 0.8
#: En dessous, même un `housenumber` n'est plus qu'une proposition.
ADRESSE_SCORE_MOYEN = 0.5

#: Au-delà de cette distance, un enregistrement n'est plus considéré comme
#: décrivant le bâtiment, quelle que soit la ressemblance d'adresse.
DISTANCE_MAX_M = 150.0

#: Pondérations du score composite du DPE. L'adresse pèse le plus : deux
#: bâtiments voisins de 15 mètres ont des adresses différentes, alors que leur
#: distance ne les sépare presque pas.
POIDS_ADRESSE = 0.45
POIDS_DISTANCE = 0.35
POIDS_GEO_SCORE = 0.20

#: Seuils du score composite.
COMPOSITE_HAUT = 0.80
COMPOSITE_MOYEN = 0.60


def plafonner(fiabilite, plafond):
    """Le moins élevé des deux niveaux. `plafond` à `None` ne plafonne rien."""
    if plafond is None:
        return fiabilite
    if ORDRE_FIABILITE.get(fiabilite, 0) <= ORDRE_FIABILITE.get(plafond, 0):
        return fiabilite
    return plafond


def fiabilite_par_cle_ban(fiabilite_cle=None, score_cle=None):
    """Qualité d'une jointure exacte sur une clé BAN. Rend `(fiabilite, score, motif)`.

    **Une jointure exacte sur une clé approximative n'est pas une certitude**,
    et c'est le défaut que cette fonction existe pour fermer. La clé BAN est
    produite par le géocodage, qui la note : un `housenumber` à 0,62 est
    « retenu, fiabilité moyenne, signalé » au moment où l'on écrit une
    coordonnée (cf. `fiabilite_adresse` et la phase B), et il n'y a aucune
    raison qu'il devienne une preuve haute deux appels plus loin simplement
    parce que la jointure qui s'ensuit, elle, est exacte.

    Le score rendu est donc celui du **maillon le plus faible** : 1,0 quand la
    clé est de fiabilité haute, le score du géocodage sinon. Sans
    `fiabilite_cle`, on ne plafonne pas : l'appelant n'a rien à dire sur la
    provenance de la clé.
    """
    if fiabilite_cle is None or fiabilite_cle == HAUTE:
        return HAUTE, 1.0, None
    fiabilite = plafonner(HAUTE, fiabilite_cle)
    return fiabilite, score_cle, (
        f"jointure exacte, mais sur une clé BAN issue d'un géocodage "
        f"de fiabilité {fiabilite_cle}"
    )


class Appariement:
    """Le lien entre un bâtiment du parc et un enregistrement d'une source.

    Destiné à être enregistré tel quel : c'est la trace qui permet, des mois
    plus tard, de savoir pourquoi une valeur est là. Une valeur sans
    appariement n'est pas une donnée.
    """

    __slots__ = (
        "source", "methode", "score", "fiabilite", "maille",
        "batiments_partageant_la_cle", "cible", "candidat_retenu",
        "candidats_ecartes", "motif", "distance_m",
    )

    def __init__(self, source, *, methode, score=None, fiabilite=ECARTE,
                 maille=None, batiments_partageant_la_cle=1, cible=None,
                 candidat_retenu=None, candidats_ecartes=0, motif=None,
                 distance=None):
        self.source = source
        self.methode = methode
        self.score = score
        self.fiabilite = fiabilite
        self.maille = maille or MAILLE_PAR_SOURCE.get(source, MAILLE_GROUPE)
        self.batiments_partageant_la_cle = batiments_partageant_la_cle
        self.cible = cible
        self.candidat_retenu = candidat_retenu
        self.candidats_ecartes = candidats_ecartes
        self.motif = motif
        self.distance_m = distance

    @property
    def ecrivable(self):
        return self.fiabilite in NIVEAUX_ECRIVABLES

    @property
    def proposable(self):
        return self.fiabilite in NIVEAUX_PROPOSABLES

    def as_dict(self):
        return {
            "source": self.source,
            "methode": self.methode,
            "score": round(self.score, 4) if self.score is not None else None,
            "fiabilite": self.fiabilite,
            "maille": self.maille,
            "batiments_partageant_la_cle": self.batiments_partageant_la_cle,
            "cible": self.cible,
            "candidat_retenu": self.candidat_retenu,
            "candidats_ecartes": self.candidats_ecartes,
            "distance_m": round(self.distance_m, 1) if self.distance_m is not None else None,
            "motif": self.motif,
        }

    def __repr__(self):  # pragma: no cover - confort de débogage
        return (f"Appariement({self.source}, {self.methode}, {self.fiabilite}, "
                f"maille={self.maille}, score={self.score})")


# --- API Adresse -----------------------------------------------------------

def fiabilite_adresse(score, result_type):
    """Niveau de fiabilité d'un candidat de l'API Adresse. Rend `(niveau, motif)`.

    **Un `municipality` est écarté sans condition**, quel que soit son score :
    c'est le centroïde de la commune, pas une position de bâtiment. L'ancien
    code prenait `features[0]` sans rien regarder et pouvait donc placer un
    bâtiment au milieu du village avec l'air d'avoir réussi.
    """
    if score is None:
        return ECARTE, "aucun score rendu par l'API Adresse"

    type_resultat = (result_type or "").lower()

    if type_resultat == "municipality":
        return ECARTE, "résultat au niveau de la commune : centroïde, pas un bâtiment"
    if type_resultat == "locality":
        return BASSE, "résultat au niveau du lieu-dit, trop grossier pour un bâtiment"

    if type_resultat == "housenumber":
        if score >= ADRESSE_SCORE_HAUT:
            return HAUTE, None
        if score >= ADRESSE_SCORE_MOYEN:
            return MOYENNE, f"numéro trouvé mais score de {score:.2f}"
        return BASSE, f"numéro trouvé, score trop faible ({score:.2f})"

    if type_resultat == "street":
        if score >= ADRESSE_SCORE_MOYEN:
            return MOYENNE, "position au niveau de la voie, pas du numéro"
        return BASSE, f"voie seule et score faible ({score:.2f})"

    return BASSE, f"type de résultat inattendu : {result_type!r}"


# --- DPE tertiaire ---------------------------------------------------------

def proximite_adresse(adresse_parc, commune_parc, adresse_source):
    """Ressemblance de deux adresses dans [0, 1] — 1 = identiques.

    On concatène l'adresse et la commune du parc, **et c'est correct ici** :
    le `geo_adresse` du DPE porte lui aussi le code postal et la commune
    (« 10 Rue Saint-Augustin 75002 Paris »), donc comparer sans la commune
    comparerait des choses de longueurs différentes.

    Ce que l'ancien code faisait de travers n'était pas la concaténation mais
    deux autres choses : il appliquait `simplify()`, **qui tronque à 50
    caractères**, de part et d'autre — la cible concaténée pouvait donc
    atteindre 100 caractères face à un candidat plafonné à 50, et la distance
    était gonflée par la seule troncature — et il comparait le résultat à un
    **seuil absolu** de 10, qui ne veut pas dire la même chose sur une adresse
    courte et sur une adresse longue. Ici, `normalized_distance` ne tronque
    rien et rend un écart relatif.
    """
    cible = f"{adresse_parc or ''} {commune_parc or ''}".strip()
    if not cible or not (adresse_source or "").strip():
        return None
    return 1.0 - normalized_distance(cible, adresse_source)


def _score_distance(distance):
    """Convertit une distance en note dans [0, 1], nulle au-delà du plafond."""
    if distance is None:
        return None
    if distance >= DISTANCE_MAX_M:
        return 0.0
    return 1.0 - (distance / DISTANCE_MAX_M)


def apparier_dpe(enregistrement, *, adresse_parc, commune_parc, lat_parc, lon_parc,
                 cle_ban=None, fiabilite_cle=None, score_cle=None, candidats_ecartes=0):
    """Apparie un enregistrement DPE à un bâtiment. Rend un `Appariement`.

    **La jointure sur la clé BAN court-circuite tout le reste** : si le
    `geo_id` du DPE est la clé BAN du bâtiment, c'est le même point d'adresse,
    et aucun score approché n'apportera plus de certitude — mais pas plus de
    certitude *que la clé elle-même*, d'où le plafonnement par
    `fiabilite_cle` (voir `fiabilite_par_cle_ban`).

    Sinon, trois composantes pondérées : ressemblance d'adresse, distance
    géométrique, et le `geo_score` que l'enregistrement porte lui-même — que
    l'ancien code n'a jamais lu. Une composante absente est retirée du calcul
    et son poids redistribué, plutôt que comptée pour zéro : ne pas savoir
    n'est pas savoir que c'est mauvais.
    """
    geo_id = (enregistrement or {}).get("geo_id")
    maille = MAILLE_PARTIE if _est_partie_de_batiment(enregistrement) else MAILLE_BATIMENT

    if cle_ban and geo_id and str(geo_id) == str(cle_ban):
        fiabilite, score, motif = fiabilite_par_cle_ban(fiabilite_cle, score_cle)
        return Appariement(
            "dpe_tertiaire", methode=METHODE_CLE_BAN, score=score, fiabilite=fiabilite,
            maille=maille, cible=adresse_parc, candidat_retenu=str(geo_id),
            candidats_ecartes=candidats_ecartes, motif=motif,
        )

    distance = distance_m(
        lat_parc, lon_parc,
        (enregistrement or {}).get("latitude"), (enregistrement or {}).get("longitude"),
    )
    composantes = [
        (POIDS_ADRESSE, proximite_adresse(adresse_parc, commune_parc, (enregistrement or {}).get("geo_adresse"))),
        (POIDS_DISTANCE, _score_distance(distance)),
        (POIDS_GEO_SCORE, _lire_geo_score(enregistrement)),
    ]
    score = _moyenne_ponderee(composantes)

    if score is None:
        return Appariement(
            "dpe_tertiaire", methode=METHODE_ADRESSE, fiabilite=ECARTE, maille=maille,
            cible=adresse_parc, candidat_retenu=str(geo_id) if geo_id else None,
            candidats_ecartes=candidats_ecartes, distance=distance,
            motif="aucune composante d'appariement calculable",
        )

    if distance is not None and distance >= DISTANCE_MAX_M:
        fiabilite, motif = ECARTE, f"enregistrement à {distance:.0f} m du bâtiment"
    elif score >= COMPOSITE_HAUT:
        fiabilite, motif = HAUTE, None
    elif score >= COMPOSITE_MOYEN:
        fiabilite, motif = MOYENNE, f"appariement composite de {score:.2f}"
    else:
        fiabilite, motif = BASSE, f"appariement composite trop faible ({score:.2f})"

    return Appariement(
        "dpe_tertiaire", methode=METHODE_ADRESSE, score=score, fiabilite=fiabilite,
        maille=maille, cible=adresse_parc,
        candidat_retenu=str(geo_id) if geo_id else None,
        candidats_ecartes=candidats_ecartes, distance=distance, motif=motif,
    )


def _est_partie_de_batiment(enregistrement):
    """Le DPE porte-t-il sur une partie de bâtiment plutôt que sur l'ensemble ?

    `\\N` est la marque d'absence du jeu ADEME — à ne pas confondre avec une
    valeur renseignée.
    """
    for champ in ("partie_batiment", "numero_lot", "etage"):
        valeur = (enregistrement or {}).get(champ)
        if valeur in (None, "", "\\N", 0, "0"):
            continue
        return True
    return False


def _lire_geo_score(enregistrement):
    brut = (enregistrement or {}).get("geo_score")
    try:
        valeur = float(brut)
    except (TypeError, ValueError):
        return None
    return valeur if 0.0 <= valeur <= 1.0 else None


def _moyenne_ponderee(composantes):
    """Moyenne des composantes disponibles, poids redistribués."""
    presentes = [(poids, note) for poids, note in composantes if note is not None]
    if not presentes:
        return None
    total_poids = sum(poids for poids, _ in presentes)
    return sum(poids * note for poids, note in presentes) / total_poids


def meilleur_dpe(enregistrements, **contexte):
    """Meilleur candidat DPE et son appariement. Rend `(enregistrement, appariement)`.

    Rend `(None, appariement)` quand aucun candidat n'atteint un niveau
    exploitable : l'appariement porte alors le motif, ce qui permet de dire à
    l'utilisateur *pourquoi* rien n'a été retenu au lieu de lui montrer un
    écran vide.
    """
    if not enregistrements:
        return None, Appariement(
            "dpe_tertiaire", methode=METHODE_BBOX, fiabilite=ECARTE,
            cible=contexte.get("adresse_parc"), motif="aucun DPE dans la zone",
        )

    evalues = []
    for enregistrement in enregistrements:
        evalues.append((enregistrement, apparier_dpe(enregistrement, **contexte)))

    # Tri : fiabilité d'abord, score ensuite. `FINESSE` n'intervient pas ici —
    # tous les candidats viennent de la même source, donc de la même maille.
    ordre = {HAUTE: 0, MOYENNE: 1, BASSE: 2, ECARTE: 3}
    evalues.sort(key=lambda couple: (ordre[couple[1].fiabilite], -(couple[1].score or 0.0)))

    enregistrement, appariement = evalues[0]
    appariement.candidats_ecartes = len(evalues) - 1
    if appariement.fiabilite in (BASSE, ECARTE):
        return None, appariement
    return enregistrement, appariement


def plus_fine(maille_a, maille_b):
    """Laquelle des deux mailles décrit le plus petit objet."""
    return maille_a if FINESSE.get(maille_a, 0) >= FINESSE.get(maille_b, 0) else maille_b


def valeurs_concordent(a, b, *, tolerance_relative=0.0, tolerance_absolue=0.0):
    """Deux valeurs issues de sources différentes disent-elles la même chose ?

    C'est l'orchestrateur qui décide qu'il y a conflit, pas le modèle — on ne
    paie un arbitrage que pour un désaccord réel.

    **Par défaut, deux nombres doivent être égaux**, et c'est délibéré : une
    tolérance *relative* est sans objet sur une année. 1945 contre 1974 ne
    diffèrent que de 1,5 % et sont pourtant deux dates de construction
    distinctes — un seuil relatif de 2 % les aurait déclarées concordantes et
    aurait écrit la première sans arbitrer. L'égalité numérique suffit
    d'ailleurs à absorber le seul cas qui compte vraiment, l'écriture : « 1234,50 »
    et « 1234.5 » sont le même nombre.

    Les deux tolérances restent disponibles pour un appelant qui connaît la
    nature du champ : `tolerance_absolue=2` sur une année, `tolerance_relative`
    sur une surface issue de deux relevés.
    """
    if a is None or b is None:
        return True
    texte_a, texte_b = str(a).strip(), str(b).strip()
    if not texte_a or not texte_b:
        return True
    if normalize_for_distance(texte_a) == normalize_for_distance(texte_b):
        return True

    nombre_a, nombre_b = _nombre(texte_a), _nombre(texte_b)
    if nombre_a is None or nombre_b is None:
        return False
    if nombre_a == nombre_b:
        return True

    ecart = abs(nombre_a - nombre_b)
    if tolerance_absolue and ecart <= tolerance_absolue:
        return True
    if tolerance_relative:
        echelle = max(abs(nombre_a), abs(nombre_b))
        return echelle > 0 and ecart / echelle <= tolerance_relative
    return False


def _nombre(texte):
    try:
        return float(texte.replace(",", ".").replace(" ", ""))
    except (TypeError, ValueError):
        return None
