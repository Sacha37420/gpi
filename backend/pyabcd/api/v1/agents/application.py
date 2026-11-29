"""
Écrire dans le parc les propositions que l'utilisateur a validées.

**Une proposition revient du navigateur : elle ne prouve rien.** Elle est donc examinée
de nouveau par les fonctions qui ont jugé la proposition d'origine
(`parc.examiner_batiment`, `parc.examiner_site`). `existe`, `refus`, `apercu_rnb` ou le
titre qu'elle transporte sont ignorés : tout est recalculé ici.

**Chaque proposition vit seule.** Une erreur n'arrête pas les suivantes, et un site
partiellement écrit est annulé : comme un site existant est refusé, il ne pourrait plus
jamais être complété par la même voie.

**Rien ne se calcule ici** (`auto_calculate=False`) : les identifiants écrits sont rendus
pour que la page relance le calcul, comme après un import de classeur.
"""

import logging

from django.db import transaction

from ..batiments.batiments import Bats
from ..enrichment import provenance as prov
from ..enrichment.columns import resoudre
from ..enrichment.writeguard import WriteGuard
from ..Utils.Text import simplify
from . import parc, sources_parc

logger = logging.getLogger("pyabcd.agents")

#: Même plafond que les propositions d'un tour.
MAX_PROPOSITIONS = parc.MAX_PROPOSITIONS_PAR_TOUR
SOURCE_PROVENANCE = "agent_import"
LONGUEUR_LIBELLE_SOURCES = 500
LONGUEUR_ID_PROPOSITION = 64

CREE = "cree"
MIS_A_JOUR = "mis_a_jour"
REFUSE = "refuse"
ERREUR = "erreur"


class _EchecEcriture(Exception):
    """`Bats.add_line` n'a pas écrit : à lever **dans** la transaction, pour l'annuler."""


def _resultat(identifiant, statut, message, *, batiments=(), refus=(), rnb=None):
    return {
        "id": identifiant,
        "statut": statut,
        "message": message,
        "batiments": list(batiments),
        "refus": list(refus),
        "rnb": rnb,
    }


def _id_proposition(brute):
    identifiant = brute.get("id") if isinstance(brute, dict) else None
    if isinstance(identifiant, bool) or not isinstance(identifiant, (str, int)):
        return None
    return str(identifiant)[:LONGUEUR_ID_PROPOSITION]


def provenance_de(sources, email):
    """Entrée de provenance d'une proposition : ses sources, et qui l'a validée."""
    libelles = [
        f"{source['libelle']} ({source['url']})" if source.get("url") else source["libelle"]
        for source in sources
    ]
    return prov.entree(
        prov.ORIGINE_IMPORT,
        source=SOURCE_PROVENANCE,
        voie=prov.VOIE_INTERPRETATION,
        libelle_source=" ; ".join(libelles)[:LONGUEUR_LIBELLE_SOURCES] or None,
        citation=f"proposition de l'agent validée par {email}",
    )


def _ligne(id_site, id_batiment, id_section, valeurs):
    """Ligne à écrire, par noms simplifiés, comme le fait l'import de classeur.

    Les identifiants passent en dernier : rien dans `valeurs` ne peut les remplacer.
    """
    ligne = {simplify(champ): valeur for champ, valeur in valeurs.items()}
    ligne[parc.COLONNE_SITE] = id_site
    ligne[parc.COLONNE_BATIMENT] = id_batiment
    ligne[parc.COLONNE_SECTION] = id_section
    return ligne


class _Application:
    def __init__(self, group_row, email, *, garde, identifiants, bats, rnb, atomique):
        self.group_id = group_row["id"]
        self.base = group_row["tablename"]
        self.email = email
        self.garde = garde
        self.identifiants = identifiants
        self._bats = bats
        self.rnb = rnb
        self.atomique = atomique

    def _ouvrir_bats(self):
        """Le `Bats` de l'appel, construit à la première écriture.

        Toujours **avant** d'ouvrir la transaction d'une proposition : sa construction
        peut ajouter des colonnes à la table, ce qu'un échec ne doit pas défaire.
        """
        if self._bats is None:
            self._bats = Bats(self.base)
        return self._bats

    @staticmethod
    def _ecrire(bats, ligne, provenance):
        resultat = bats.add_line(ligne, auto_calculate=False, provenance=provenance)
        if resultat.get("status") != "success":
            raise _EchecEcriture(resultat.get("message") or "écriture refusée")
        return resultat

    def _retenir(self, id_site, id_batiment, id_section):
        """Tient l'index à jour : deux propositions d'un même envoi peuvent se recouper."""
        self.identifiants.sites[id_site] = self.identifiants.sites.get(id_site, 0) + 1
        self.identifiants.triplets.add((id_site, id_batiment, id_section))

    # ── Par type de proposition ──────────────────────────────────────────────

    def batiment(self, brute, identifiant):
        examen = parc.examiner_batiment(brute, self.group_id, self.garde)
        refus = examen["refus"]
        if examen["erreurs"]:
            return _resultat(identifiant, REFUSE, " ; ".join(examen["erreurs"]), refus=refus)

        triplet = (examen["id_site"], examen["id_batiment"], examen["id_section"])
        if triplet in self.identifiants.triplets and not examen["valeurs"]:
            return _resultat(
                identifiant, REFUSE,
                "Ce bâtiment existe déjà et aucune valeur n'a été acceptée : rien à écrire.",
                refus=refus,
            )

        provenance = provenance_de(examen["sources"], self.email)
        bats = self._ouvrir_bats()
        try:
            with self.atomique():
                ecrit = self._ecrire(bats, _ligne(*triplet, examen["valeurs"]), provenance)
        except _EchecEcriture as exc:
            return _resultat(identifiant, ERREUR, f"Écriture impossible : {exc}", refus=refus)

        self._retenir(*triplet)
        cree = str(ecrit.get("operation") or "").startswith("created")
        return _resultat(
            identifiant,
            CREE if cree else MIS_A_JOUR,
            "Bâtiment créé." if cree else "Bâtiment mis à jour.",
            batiments=ecrit.get("building_id") or [],
            refus=refus,
        )

    def _lignes_du_site(self, examen, batiments):
        """Une ligne par bâtiment RNB, ou la ligne du site s'il n'y en a aucun."""
        id_site = examen["id_site"]
        if not batiments:
            return [_ligne(id_site, id_site, id_site, examen["valeurs"])]

        colonnes = resoudre(self.garde.colonnes)
        lignes = []
        for batiment in batiments:
            ligne = _ligne(id_site, batiment["rnb_id"], batiment["rnb_id"], examen["valeurs"])
            # Écrites seulement là où elles existent : `add_row` créerait sinon la colonne.
            if batiment.get("lat") is not None and "latitude" in colonnes and "longitude" in colonnes:
                ligne[colonnes["latitude"]] = batiment["lat"]
                ligne[colonnes["longitude"]] = batiment["lon"]
            lignes.append(ligne)
        return lignes

    def site(self, brute, identifiant):
        examen = parc.examiner_site(brute, self.group_id, self.garde)
        refus = examen["refus"]
        if examen["erreurs"]:
            return _resultat(identifiant, REFUSE, " ; ".join(examen["erreurs"]), refus=refus)
        id_site = examen["id_site"]
        if id_site in self.identifiants.sites:
            return _resultat(identifiant, REFUSE, f"Le site {id_site} existe déjà.", refus=refus)

        trouve, erreur = self.rnb(examen["adresse"], examen["commune"])
        if erreur:
            # Une panne n'est pas « aucun bâtiment » : créer ici figerait un site vide, que
            # la règle du site existant empêcherait ensuite de refaire.
            logger.warning("agent parc : RNB indisponible (%s)", erreur)
            return _resultat(
                identifiant, ERREUR,
                "Le RNB est indisponible : rien n'a été créé. Réessayez plus tard.",
                refus=refus,
            )

        batiments = list({b["rnb_id"]: b for b in trouve["batiments"]}.values())
        provenance = provenance_de(examen["sources"], self.email)
        lignes = self._lignes_du_site(examen, batiments)
        bats = self._ouvrir_bats()
        ids = []
        try:
            with self.atomique():
                for ligne in lignes:
                    ids += self._ecrire(bats, ligne, provenance).get("building_id") or []
        except _EchecEcriture as exc:
            return _resultat(
                identifiant, ERREUR, f"Écriture impossible, site annulé : {exc}", refus=refus,
            )

        for ligne in lignes:
            self._retenir(ligne[parc.COLONNE_SITE], ligne[parc.COLONNE_BATIMENT], ligne[parc.COLONNE_SECTION])
        if batiments:
            message = f"Site créé : {len(batiments)} bâtiment(s) d'après le RNB."
        else:
            message = "Aucun bâtiment trouvé au RNB : le site a été créé avec une seule ligne."
        return _resultat(
            identifiant, CREE, message,
            batiments=ids, refus=refus,
            rnb={"trouves": len(batiments), "methode": trouve.get("methode")},
        )

    def traiter(self, brute):
        identifiant = _id_proposition(brute)
        nature = brute.get("type") if isinstance(brute, dict) else None
        traitements = {"batiment": self.batiment, "site_rnb": self.site}
        traitement = traitements.get(nature) if isinstance(nature, str) else None
        if traitement is None:
            return _resultat(identifiant, REFUSE, "Type de proposition inconnu.")
        try:
            return traitement(brute, identifiant)
        except Exception:
            # Le détail reste au journal : il peut citer des tables ou des requêtes.
            logger.exception("agent parc : proposition %s non appliquée", identifiant)
            return _resultat(identifiant, ERREUR, "Écriture impossible : erreur interne.")


def appliquer(group_row, propositions, email, *, bats=None, garde=None, identifiants=None,
              rnb=None, atomique=None):
    """Écrit des propositions validées. Rend `{resultats, batiments_a_recalculer}`.

    `bats`, `garde`, `identifiants`, `rnb` et `atomique` ne servent qu'à exercer ce module
    sans base ni réseau. Un même `Bats` et une même porte servent tout l'appel.
    """
    if len(propositions) > MAX_PROPOSITIONS:
        raise ValueError("TROP_DE_PROPOSITIONS")

    application = _Application(
        group_row,
        email,
        garde=garde if garde is not None else WriteGuard.pour_groupe(group_row["id"]),
        identifiants=identifiants if identifiants is not None else parc.lire_identifiants(group_row),
        bats=bats,
        rnb=rnb or sources_parc.rechercher_rnb,
        atomique=atomique or transaction.atomic,
    )
    resultats = [application.traiter(brute) for brute in propositions]
    return {
        "resultats": resultats,
        "batiments_a_recalculer": list(dict.fromkeys(
            batiment for resultat in resultats for batiment in resultat["batiments"]
        )),
    }
