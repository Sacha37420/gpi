# -*- coding: utf-8 -*-
"""
Organisation des formulaires de saisie : sections, sous-sections, et champs
affectés à chacune.

Sixième réglage de groupe stocké en JSON dans `usergroup` (colonne
`formtemplate`), à côté des templates et du masquage, et suivant la même
conduite : une colonne créée à la première écriture, un gardien qui refuse ce
qui ne se relit pas, et un défaut livré avec le code quand rien n'est réglé.

**Le défaut, c'est l'organisation automatique** : une section par méthode de
calcul, et les champs « COTATION … » regroupés sous un bouton. Un groupe sans
réglage (`null`) ne voit donc rien changer. Dès qu'un réglage est enregistré,
il **remplace** l'organisation automatique.

Forme attendue :

    {"sections": [
        {"titre": "Identification",
         "champs": ["Nom établissement", "Usage"],
         "sous_sections": [
             {"titre": "Localisation", "champs": ["Commune", "Adresse"]}
         ]}
    ]}

Un champ est désigné par le **nom de l'input** (`inputs.name`), qui est aussi
la clé de la saisie : deux méthodes qui déclarent le même nom partagent le même
champ, donc la même place dans le formulaire.

Trois règles, et chacune a sa raison :

1. **Un champ n'apparaît qu'une fois.** Deux occurrences du même champ dans un
   formulaire, ce sont deux zones de saisie qui écrivent la même valeur et
   dont l'une contredit l'autre à l'écran. C'est une erreur.
2. **Un champ non affecté n'est pas perdu** : le formulaire le range dans une
   dernière section « Autres champs ». Une méthode ajoutée au groupe après le
   réglage ne disparaît donc pas du formulaire — elle attend qu'on la range.
3. **Un nom inconnu du groupe n'est pas une erreur** mais un avertissement :
   une méthode retirée du groupe peut revenir, et son champ retrouvera sa
   place. Le formulaire, lui, n'affiche que les champs qui existent.

Deux niveaux seulement (sections, sous-sections) : c'est ce qu'un formulaire
lit sans se perdre, et ce que l'export hors ligne sait rendre.
"""

import json

#: Bornes larges : elles n'existent que pour qu'un réglage absurde (collé par
#: erreur, produit par un script) ne fasse pas tomber l'écran qui le lit.
MAX_SECTIONS = 100
MAX_SOUS_SECTIONS = 100
MAX_CHAMPS = 5000
MAX_TITRE = 200

#: Nom de la section où le formulaire range les champs non affectés.
SECTION_RESTE = "Autres champs"

CLES_SECTION = {"titre", "champs", "sous_sections"}
CLES_SOUS_SECTION = {"titre", "champs"}


def _verifier_titre(valeur, chemin, erreurs):
    if not isinstance(valeur, str) or not valeur.strip():
        erreurs.append(f"{chemin}.titre : un titre non vide est attendu.")
        return
    if len(valeur) > MAX_TITRE:
        erreurs.append(f"{chemin}.titre : {MAX_TITRE} caractères au plus.")


def _verifier_champs(valeur, chemin, vus, erreurs, avertissements, connus):
    if valeur is None:
        return 0
    if not isinstance(valeur, list):
        erreurs.append(f"{chemin}.champs : une liste de noms de champs est attendue.")
        return 0
    for i, nom in enumerate(valeur):
        if not isinstance(nom, str) or not nom.strip():
            erreurs.append(f"{chemin}.champs[{i}] : un nom de champ non vide est attendu.")
            continue
        if nom in vus:
            erreurs.append(
                f"{chemin}.champs[{i}] : « {nom} » est déjà rangé dans « {vus[nom]} ». "
                "Un champ ne peut figurer qu'à un seul endroit.")
            continue
        vus[nom] = chemin
        if connus is not None and nom not in connus:
            avertissements.append(
                f"« {nom} » ({chemin}) n'est un champ d'aucune méthode du groupe : "
                "il ne s'affichera pas tant qu'une méthode ne le déclare pas.")
    return len(valeur)


def verifier(objet, champs_connus=None):
    """Rend `(erreurs, avertissements)`.

    `champs_connus` : noms des inputs des méthodes du groupe, ou `None` pour ne
    pas les contrôler. Une **erreur** est un réglage qui ne se relirait pas ;
    un **avertissement** porte sur l'intention (section vide, champ inconnu,
    champs du groupe laissés à « Autres champs »).
    """
    erreurs, avertissements = [], []
    connus = set(champs_connus) if champs_connus is not None else None

    if not isinstance(objet, dict):
        return ["Le réglage doit être un objet {\"sections\": [...]}."], []
    inconnues = set(objet) - {"sections"}
    if inconnues:
        erreurs.append(f"Clés inconnues : {', '.join(sorted(inconnues))}.")
    sections = objet.get("sections")
    if not isinstance(sections, list):
        return erreurs + ["« sections » doit être une liste."], avertissements
    if len(sections) > MAX_SECTIONS:
        return erreurs + [f"{MAX_SECTIONS} sections au plus."], avertissements

    vus = {}
    total = 0
    for i, section in enumerate(sections):
        chemin = f"sections[{i}]"
        if not isinstance(section, dict):
            erreurs.append(f"{chemin} : un objet {{titre, champs, sous_sections}} est attendu.")
            continue
        inconnues = set(section) - CLES_SECTION
        if inconnues:
            erreurs.append(f"{chemin} : clés inconnues {', '.join(sorted(inconnues))}.")
        _verifier_titre(section.get("titre"), chemin, erreurs)
        lieu = f"section « {section.get('titre')} »" if isinstance(section.get("titre"), str) else chemin
        n = _verifier_champs(section.get("champs"), lieu, vus, erreurs, avertissements, connus)

        sous = section.get("sous_sections")
        if sous is None:
            sous = []
        if not isinstance(sous, list):
            erreurs.append(f"{chemin}.sous_sections : une liste est attendue.")
            sous = []
        if len(sous) > MAX_SOUS_SECTIONS:
            erreurs.append(f"{chemin}.sous_sections : {MAX_SOUS_SECTIONS} au plus.")
            sous = []
        for j, ss in enumerate(sous):
            chemin_ss = f"{chemin}.sous_sections[{j}]"
            if not isinstance(ss, dict):
                erreurs.append(f"{chemin_ss} : un objet {{titre, champs}} est attendu.")
                continue
            inconnues = set(ss) - CLES_SOUS_SECTION
            if inconnues:
                erreurs.append(f"{chemin_ss} : clés inconnues {', '.join(sorted(inconnues))}.")
            _verifier_titre(ss.get("titre"), chemin_ss, erreurs)
            lieu_ss = (f"sous-section « {ss.get('titre')} »"
                       if isinstance(ss.get("titre"), str) else chemin_ss)
            n_ss = _verifier_champs(ss.get("champs"), lieu_ss, vus, erreurs, avertissements, connus)
            if n_ss == 0:
                avertissements.append(f"La {lieu_ss} ne contient aucun champ : elle ne s'affichera pas.")
            n += n_ss
        if n == 0:
            avertissements.append(f"La {lieu} ne contient aucun champ : elle ne s'affichera pas.")
        total += n

    if total > MAX_CHAMPS:
        erreurs.append(f"{MAX_CHAMPS} champs au plus.")

    if connus is not None and not erreurs:
        restants = len(connus - set(vus))
        if restants:
            avertissements.append(
                f"{restants} champ(s) du groupe ne sont rangés nulle part : "
                f"le formulaire les affichera dans « {SECTION_RESTE} ».")
    return erreurs, avertissements


def lire(brut):
    """Le réglage enregistré, ou `None` s'il n'y en a pas — ou s'il ne se relit
    plus. Dans ce dernier cas le formulaire retombe sur l'organisation
    automatique : mieux vaut un formulaire rangé autrement qu'un formulaire
    vide."""
    if brut is None or brut == "":
        return None
    try:
        objet = json.loads(brut) if isinstance(brut, str) else brut
    except (TypeError, ValueError):
        return None
    erreurs, _ = verifier(objet)
    return None if erreurs else objet
