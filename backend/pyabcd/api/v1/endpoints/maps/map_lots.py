# -*- coding: utf-8 -*-
"""
Lots et profil d'une carte GeoJSON — fonctions PURES : ni base, ni requête.

**Le lot, c'est le `spa_id`.** Une carte peut cumuler plusieurs fichiers : la
carte d'inondation importée département par département, par exemple, avec le
code du département pour lot. Réimporter un lot le remplace, sans toucher aux
autres lots de la même carte. C'était déjà l'usage du `spa_id` ; ce qui change,
c'est où il vit :

- il est rangé dans une **colonne** de la table des features, et non plus
  cherché par un `LIKE '%"spa_id": …%'` dans le texte JSON des propriétés — ce
  motif dépendait des espaces de `json.dumps`, et `_` y était un joker ;
- les propriétés de la feature restent **celles du fichier** : plus aucun
  suffixe `_paquetN` n'est écrit dans la donnée de l'utilisateur ;
- un GeoJSON qui n'a pas de `spa_id` en reçoit un à l'import (le frontend le
  demande, le nom du fichier par défaut). Sans cela, réimporter une carte
  classique en doublait toutes les features.

**L'import se fait en deux temps.** Les paquets (envoyés en parallèle)
s'insèrent sous un `import_id` ; chacun efface d'abord ce qu'un envoi
précédent du MÊME paquet du MÊME import a laissé, si bien qu'un paquet relancé
ne se double pas. Puis `/v1/mapfinalize` vérifie que tous les paquets sont là
et, seulement alors, supprime l'ancienne version du lot. Un import incomplet
est annulé, et l'ancienne version reste en place : c'est ce qui corrige le cas
d'un fichier réimporté avec moins de paquets, dont les paquets en trop
restaient en base.

**Le profil** décrit chaque attribut sur toute la carte : nature des valeurs,
bornes numériques, valeurs distinctes. C'est lui que le paramétrage des règles
lit pour proposer un attribut, analyser sa correspondance avec le type d'une
donnée d'entrée et préremplir les bornes de la représentation — sans
télécharger la carte.

Ces fonctions sont exercées par `test_map_lots_pure.py`.
"""
import json
import math
import re

#: Un lot : lettres (accents compris), chiffres, `_`, `.`, `-` et espaces, 80
#: caractères au plus, sans commencer par un séparateur. Assez large pour un
#: code de département, un nom de commune ou un nom de fichier.
MOTIF_LOT = re.compile(r"^\w[\w.\- ]{0,79}$")

#: L'identifiant d'un import, tiré au sort par le frontend (UUID le plus
#: souvent). Il n'a pas de sens pour l'utilisateur.
MOTIF_IMPORT_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")

#: Une table de features, telle que `map_add` la nomme (`map_` + nom simplifié).
#: Tout nom de table interpolé dans du SQL passe par ce motif.
MOTIF_TABLE_CARTE = re.compile(r"^map_[a-z0-9_]+$")

#: Valeurs distinctes retenues par attribut. Au-delà, la liste est tronquée et
#: dite incomplète : un attribut qui a plus de 200 valeurs n'est pas une
#: nomenclature qu'on mappe à la main.
MAX_DISTINCTES = 200

#: Attributs décrits par carte. Borne la taille du profil, qui est relu à
#: chaque ouverture du paramétrage.
MAX_ATTRIBUTS = 100

#: Une valeur plus longue n'entre pas dans les distinctes (c'est un texte
#: libre, pas une modalité) : la liste est alors dite incomplète.
LONGUEUR_MAX_VALEUR = 200

_NOMBRE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


def lot_valide(lot):
    return isinstance(lot, str) and bool(MOTIF_LOT.match(lot))


def import_id_valide(import_id):
    return isinstance(import_id, str) and bool(MOTIF_IMPORT_ID.match(import_id))


def table_valide(table):
    return isinstance(table, str) and bool(MOTIF_TABLE_CARTE.match(table))


def cle_de_valeur(valeur):
    """La valeur telle que le frontend l'écrit avec `String(valeur)`.

    C'est la clé des correspondances de valeurs : le profil est calculé ici, la
    correspondance est appliquée là-bas, et les deux doivent nommer une valeur
    de la même façon. `12.0` devient donc `"12"` (comme en JavaScript), un
    booléen `"true"`/`"false"`. `None`, et les flottants non finis — qu'un
    GeoJSON valide ne peut pas porter —, n'ont pas de clé.
    """
    if valeur is None:
        return None
    if isinstance(valeur, bool):
        return "true" if valeur else "false"
    if isinstance(valeur, int):
        return str(valeur)
    if isinstance(valeur, float):
        if math.isnan(valeur) or math.isinf(valeur):
            return None
        if valeur.is_integer() and abs(valeur) < 1e21:
            return str(int(valeur))
        return repr(valeur)
    if isinstance(valeur, str):
        return valeur
    return json.dumps(valeur, ensure_ascii=False)


def nombre_de(valeur):
    """La valeur comme nombre, ou `None` si elle n'en est pas un.

    Accepte les nombres JSON et les textes numériques, virgule décimale
    comprise (`"12,5"`) : c'est la forme qu'ont les nombres dans bien des
    fichiers produits en France. Un booléen n'est pas un nombre.
    """
    if isinstance(valeur, bool) or valeur is None:
        return None
    if isinstance(valeur, (int, float)):
        nombre = float(valeur)
        return nombre if math.isfinite(nombre) else None
    if isinstance(valeur, str):
        texte = valeur.strip().replace(",", ".")
        if _NOMBRE.match(texte):
            nombre = float(texte)
            return nombre if math.isfinite(nombre) else None
    return None


def _nature(valeur):
    if isinstance(valeur, bool):
        return "booleen"
    if isinstance(valeur, (int, float)):
        return "nombre"
    if isinstance(valeur, str):
        return "texte"
    return "autre"


def _absente(valeur):
    return valeur is None or (isinstance(valeur, str) and not valeur.strip())


class _Attribut:
    __slots__ = ("presents", "natures", "numeriques", "min", "max",
                 "distinctes", "completes")

    def __init__(self):
        self.presents = 0
        self.natures = {"nombre": 0, "texte": 0, "booleen": 0, "autre": 0}
        self.numeriques = 0
        self.min = None
        self.max = None
        self.distinctes = {}
        self.completes = True

    def ajouter(self, valeur):
        self.presents += 1
        nature = _nature(valeur)
        self.natures[nature] += 1

        nombre = nombre_de(valeur)
        if nombre is not None:
            self.numeriques += 1
            self.min = nombre if self.min is None else min(self.min, nombre)
            self.max = nombre if self.max is None else max(self.max, nombre)

        if nature == "autre":
            # Un objet ou une liste n'est pas une modalité qu'on mappe.
            self.completes = False
            return
        cle = cle_de_valeur(valeur)
        if cle is None or len(cle) > LONGUEUR_MAX_VALEUR:
            self.completes = False
            return
        if cle in self.distinctes:
            self.distinctes[cle] += 1
        elif len(self.distinctes) < MAX_DISTINCTES:
            self.distinctes[cle] = 1
        else:
            self.completes = False

    def rendre(self, total):
        distinctes = sorted(self.distinctes.items(), key=lambda kv: (kv[0].casefold(), kv[0]))
        return {
            "presents": self.presents,
            "absents": total - self.presents,
            "natures": dict(self.natures),
            "numeriques": self.numeriques,
            "min": self.min,
            "max": self.max,
            "distinctes": [[cle, n] for cle, n in distinctes],
            "distinctes_completes": self.completes,
        }


class Profileur:
    """Accumule le profil d'une carte, feature par feature.

    Une classe plutôt qu'une fonction sur une liste : le profil se calcule sur
    toute la table, lue par tranches, et il ne faut pas la tenir en mémoire.
    """

    def __init__(self):
        self.total = 0
        self.lots = {}
        self.attributs = {}
        self.attributs_tronques = False

    def ajouter(self, proprietes, lot=None):
        self.total += 1
        if lot is not None:
            self.lots[lot] = self.lots.get(lot, 0) + 1
        if not isinstance(proprietes, dict):
            return
        for nom, valeur in proprietes.items():
            if _absente(valeur):
                continue
            attribut = self.attributs.get(nom)
            if attribut is None:
                if len(self.attributs) >= MAX_ATTRIBUTS:
                    self.attributs_tronques = True
                    continue
                attribut = self.attributs[nom] = _Attribut()
            attribut.ajouter(valeur)

    def rendre(self):
        return {
            "version": 1,
            "features": self.total,
            "lots": dict(sorted(self.lots.items())),
            "attributs": {
                nom: attribut.rendre(self.total)
                for nom, attribut in sorted(self.attributs.items(), key=lambda kv: kv[0].casefold())
            },
            "attributs_tronques": self.attributs_tronques,
        }


def profil_des_features(lignes):
    """Profil d'un ensemble de features, données comme `(propriétés, lot)`."""
    profileur = Profileur()
    for proprietes, lot in lignes:
        profileur.ajouter(proprietes, lot)
    return profileur.rendre()


def paquets_manquants(attendus, recus):
    """Les numéros de paquet (de 0 à `attendus - 1`) qui ne sont pas arrivés."""
    deja = {p for p in recus if isinstance(p, int)}
    return [p for p in range(attendus) if p not in deja]
