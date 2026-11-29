"""
La fiche de référence : les données externes rendues vérifiables.

Albert ne reçoit pas un objet JSON mais un **bloc de texte stable**, bâti ici.
Ce n'est pas une coquetterie : c'est ce qui permet de réemployer la chaîne de
vérification de la lecture de documents **sans la modifier**. Une valeur doit
se lire dans sa citation, et la citation dans la source ; il faut donc que la
source soit un texte où l'on puisse chercher.

**La fiche est faite de sections, et la section est l'unité de preuve.**
`sections()` rend `{source: texte}`, `assembler()` en fait le bloc soumis au
modèle. Les deux ne sont pas interchangeables : le bloc sert à *demander*, la
section à *vérifier*. Une valeur dont la citation se lit dans la fiche mais
dans la section d'une **autre** source n'est pas prouvée — elle est attribuée
à une maille et à une fiabilité qui ne sont pas les siennes, et c'est la
maille qui commande l'écriture. `prefill` vérifie donc chaque valeur contre la
seule section de la source qu'elle déclare.

La fiche porte, pour chaque source, sa **maille** et sa **fiabilité
d'appariement** — pour que le modèle qui arbitre voie sur quoi il arbitre.

**Il n'y a aucune table de projection, et c'est délibéré.** Une projection
déclarée affirmerait : « ce champ de la source EST ce champ de pyabcd », sans
interprétation. Aucune correspondance ne mérite cette affirmation, et deux
raisons indépendantes s'y opposent.

**La maille, d'abord.** La BDNB décrit un `batiment_groupe` et un identifiant
RNB à la maille publique peut couvrir un ensemble de bâtiments. Poser une de
leurs valeurs sur UNE ligne du parc est donc toujours une attribution à
justifier — même quand les deux sources s'accordent sur le chiffre. Deux
sources concordantes à la maille du groupe ne font pas une valeur de bâtiment.

**La définition, ensuite.** Les libellés de pyabcd portent leur propre
définition réglementaire, et elle diffère presque toujours. « Année de
construction (ou dernière rénovation majeure) » n'est pas l'`annee_construction`
d'un DPE : la parenthèse change ce que le champ attend. `surface_utile`,
« Surface (SDP en m²) » et « Surface habitable » sont trois surfaces
réglementaires distinctes. Projeter l'une sur l'autre produirait exactement
l'erreur que tout le dispositif combat : une valeur juste, rangée dans le
mauvais champ.

Tout passe donc par l'interprétation (`prefill`), où le modèle reçoit le
**sens** du champ et la **maille** de chaque source, doit citer d'où il tire sa
valeur, et où cette citation est vérifiée. C'est plus lent qu'une projection
et c'est la seule voie honnête.
"""

import logging

from .matching import MAILLE_PAR_SOURCE

logger = logging.getLogger("pyabcd.enrichment")

#: Champs de chaque source repris dans la fiche, avec leur ordre d'affichage.
#: On ne recopie pas tout : la fiche BDNB complète fait des centaines de
#: colonnes dont la plupart sont des identifiants internes ou des coefficients
#: départementaux (`tv016_departement_*`), qui n'apprennent rien sur le
#: bâtiment et dilueraient la fiche.
CHAMPS_FICHE = {
    "dpe_tertiaire": [
        "geo_adresse",
        "annee_construction",
        "tr002_type_batiment_libelle",
        "tr013_type_erp_type",
        "tr012_categorie_erp_categorie",
        "secteur_activite",
        "surface_utile",
        "shon",
        "surface_habitable",
        "surface_thermique_lot",
        "nombre_niveaux",
        "classe_consommation_energie",
        "consommation_energie",
        "classe_estimation_ges",
        "estimation_ges",
        "date_etablissement_dpe",
        "nom_methode_dpe",
        "partie_batiment",
        "etage",
        "numero_lot",
    ],
    "bdnb": [
        "annee_construction",
        "usage_principal_batiment_najat",
        "nb_niveau",
        "hauteur_mean",
        "s_geom_groupe",
        "classe_bilan_dpe",
        "conso_3_usages_ep_m2_arrete_2012",
        "materiaux_structure_mur_exterieur",
        "type_batiment_groupe",
    ],
}

#: Marque d'absence du jeu ADEME. À ne surtout pas recopier dans la fiche :
#: « \\N » y passerait pour une valeur, et un modèle pourrait l'extraire.
ABSENCES = {None, "", "\\N", "\\n", "NULL", "null"}

#: Champs des sources qui renseignent sur la typologie du bâtiment. Employés
#: par la porte de cohérence, jamais écrits : ce sont des indices, pas des
#: valeurs de parc.
CHAMPS_TYPOLOGIE = {
    "dpe_tertiaire": [
        "tr002_type_batiment_libelle",
        "tr013_type_erp_type",
        "secteur_activite",
    ],
    "bdnb": [
        "usage_principal_batiment_najat",
        "type_batiment_groupe",
    ],
}


#: Champs des sources où **zéro est une valeur**, pas une absence. Un DPE
#: portant `etage : 0` décrit un rez-de-chaussée ; le confondre avec un champ
#: non renseigné retire de la fiche l'indication qui dit que l'enregistrement
#: ne couvre qu'une partie du bâtiment.
ZERO_SIGNIFICATIF = {"etage", "numero_lot", "partie_batiment"}


def est_absent(valeur, champ=None):
    """La valeur est-elle une absence déguisée ?

    Le jeu ADEME écrit `\\N` et des zéros textuels (« 0.00 ») pour des champs
    non renseignés. Les prendre pour des valeurs ferait écrire une surface
    nulle là où la donnée manque — plus trompeur qu'une case vide.

    `champ` permet d'excepter les champs de `ZERO_SIGNIFICATIF`, où le zéro
    est une information. Sans `champ`, tout zéro est une absence : c'est le
    comportement d'origine, et le plus prudent pour une quantité.
    """
    if valeur in ABSENCES:
        return True
    texte = str(valeur).strip()
    if not texte:
        return True
    if champ in ZERO_SIGNIFICATIF:
        return False
    try:
        return float(texte.replace(",", ".")) == 0.0
    except ValueError:
        return False


def sections(donnees_par_source, appariements_par_source):
    """Données de référence d'un bâtiment, **une entrée de texte par source**.

    Chaque section annonce sa source, sa maille et sa fiabilité : le modèle
    qui arbitre a besoin de les voir, et un humain qui relit la trace aussi.
    Les champs absents sont **omis**, pas rendus vides — une ligne
    « surface_utile : » invite à inventer.

    Une source sans aucune valeur lisible n'a pas de section : elle ne pourra
    donc ni être citée, ni servir de source déclarée.
    """
    par_source = {}
    for source, donnees in (donnees_par_source or {}).items():
        if not donnees:
            continue
        appariement = (appariements_par_source or {}).get(source)
        lignes = []
        for champ in CHAMPS_FICHE.get(source, sorted(donnees)):
            valeur = donnees.get(champ)
            if est_absent(valeur, champ):
                continue
            lignes.append(f"{champ} : {valeur}")
        if not lignes:
            continue
        par_source[source] = _entete(source, appariement) + "\n" + "\n".join(lignes)
    return par_source


def assembler(par_source):
    """Bloc soumis au modèle : les sections, dans l'ordre, séparées d'une ligne vide.

    C'est **la** façon d'assembler une fiche : `prefill` l'emploie pour que le
    texte soumis soit exactement la concaténation des sections contre
    lesquelles il vérifiera. Deux assemblages différents rouvriraient le trou
    que la vérification par section ferme.
    """
    return "\n\n".join((par_source or {}).values())


def fiche(donnees_par_source, appariements_par_source):
    """Fiche complète en un seul bloc — commodité de lecture et de trace."""
    return assembler(sections(donnees_par_source, appariements_par_source))


def _entete(source, appariement):
    maille = (appariement.maille if appariement else MAILLE_PAR_SOURCE.get(source, "groupe"))
    details = [f"maille : {maille}"]
    if appariement is not None:
        details.append(f"appariement : {appariement.fiabilite}")
        if appariement.methode:
            details.append(f"méthode : {appariement.methode}")
        if appariement.batiments_partageant_la_cle > 1:
            details.append(
                f"{appariement.batiments_partageant_la_cle} bâtiments du parc partagent cet appariement"
            )
    return f"--- source {source} ({', '.join(details)}) ---"


def indices_typologie(donnees_par_source):
    """Indications de typologie portées par les sources, pour la porte de cohérence."""
    indices = []
    for source, champs in CHAMPS_TYPOLOGIE.items():
        donnees = (donnees_par_source or {}).get(source) or {}
        for champ in champs:
            valeur = donnees.get(champ)
            if not est_absent(valeur, champ):
                indices.append({"source": source, "champ": champ, "valeur": str(valeur).strip()})
    return indices

# `champs_disponibles()` a été retiré : il devait servir à ne lancer un paquet
# d'extraction que s'il avait de quoi se nourrir, et l'appel de sélection de
# `prefill` fait ce travail mieux — il décide par le *sens* des champs, pas par
# la présence d'un nom. Une fonction morte qui décrit une conception abandonnée
# coûte plus qu'elle ne rapporte.
