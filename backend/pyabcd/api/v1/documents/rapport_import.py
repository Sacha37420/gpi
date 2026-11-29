"""
Rapport de fin d'import documentaire : remplissage et fiabilité.

Chaque fichier est traité par sa propre requête. Son résumé est déposé sur le
disque du serveur sous l'identifiant de l'import, puis le rapport agrège ces
résumés. Les renvoyer depuis le navigateur dépasserait vite la limite de taille
des passerelles, et le disque est partagé par les processus gunicorn du pod.

Le rapport décrit ce que l'extraction a **trouvé**, pas ce qui a été appliqué :
l'application est une décision prise ensuite, valeur par valeur.

Les résumés sont provisoires (`DUREE_DE_VIE`) et ne sont relus que pour le même
utilisateur et le même groupe.
"""

import io
import json
import logging
import os
import re
import shutil
import tempfile
import time
import uuid
from datetime import datetime, timezone

from . import bench
from .comparaison import NIVEAU_A_RELIRE, NIVEAU_CONCORDANT, NIVEAU_CONFLIT, NIVEAU_FIABLE, NIVEAUX

logger = logging.getLogger("pyabcd.albert")

DUREE_DE_VIE = 24 * 3600
MAX_CHAMPS_AFFICHES = 30

#: L'identifiant vient du client et compose un chemin.
_IMPORT_ID = re.compile(r"[0-9a-f]{32}")

_LIBELLES = {
    NIVEAU_FIABLE: "Fiable",
    NIVEAU_CONCORDANT: "Concordant",
    NIVEAU_A_RELIRE: "À relire",
    NIVEAU_CONFLIT: "En conflit",
}


def racine():
    return os.path.join(tempfile.gettempdir(), "pyabcd_albert_imports")


def identifiant_valide(import_id):
    return isinstance(import_id, str) and bool(_IMPORT_ID.fullmatch(import_id))


# ----------------------------------------------------------------------
# Dépôt et relecture des résumés
# ----------------------------------------------------------------------

def resume_reponse(fichier, group_id, email, http_status, payload):
    """Résumé d'un fichier traité, à partir de la réponse de l'extraction."""
    payload = payload if isinstance(payload, dict) else {}
    comparaison = payload.get("comparaison") or {}
    return {
        "fichier": fichier,
        "group_id": group_id,
        "email": email,
        "cree_le": datetime.now(timezone.utc).isoformat(),
        "erreur": None if http_status < 400 else (payload.get("error") or f"HTTP_{http_status}"),
        "detail": payload.get("detail") if http_status >= 400 else None,
        "modeles": comparaison.get("modeles") or [],
        "avertissements": comparaison.get("avertissements") or [],
        "cout": (payload.get("usage") or {}).get("cost") or 0.0,
        "non_traites": len(payload.get("records_skipped") or []),
        "records": [_resume_record(r) for r in payload.get("records") or []],
    }


def _resume_record(record):
    match = record.get("match") or {}
    return {
        "index": record.get("index"),
        "intitule": record.get("intitule") or "",
        "statut": record.get("statut") or "ok",
        "erreur": record.get("erreur"),
        "rattachement": match.get("status") or "no_match",
        "remplissage": record.get("remplissage") or {},
        "champs": record.get("comparaison") or [],
        "rejected": record.get("rejected") or [],
    }


def enregistrer(import_id, resume):
    """Dépose un résumé. Rend `False` si l'identifiant n'est pas valable."""
    if not identifiant_valide(import_id):
        return False
    _purger()
    dossier = os.path.join(racine(), import_id)
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, f"{uuid.uuid4().hex}.json")
    provisoire = f"{chemin}.tmp"
    with open(provisoire, "w", encoding="utf-8") as f:
        json.dump(resume, f, ensure_ascii=False)
    os.replace(provisoire, chemin)
    return True


def charger(import_id, group_id, email):
    """Résumés de cet import, pour ce groupe et cet utilisateur."""
    if not identifiant_valide(import_id):
        return []
    dossier = os.path.join(racine(), import_id)
    try:
        noms = [n for n in os.listdir(dossier) if n.endswith(".json")]
    except FileNotFoundError:
        return []

    resumes = []
    for nom in noms:
        try:
            with open(os.path.join(dossier, nom), encoding="utf-8") as f:
                resume = json.load(f)
        except (OSError, ValueError):
            logger.warning("rapport d'import : résumé illisible %s/%s", import_id, nom)
            continue
        if resume.get("group_id") == group_id and resume.get("email") == email:
            resumes.append(resume)
    return sorted(resumes, key=lambda r: r.get("cree_le") or "")


def _purger():
    try:
        limite = time.time() - DUREE_DE_VIE
        for nom in os.listdir(racine()):
            chemin = os.path.join(racine(), nom)
            if os.path.isdir(chemin) and os.path.getmtime(chemin) < limite:
                shutil.rmtree(chemin, ignore_errors=True)
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.warning("rapport d'import : purge incomplète (%s)", exc)


# ----------------------------------------------------------------------
# Agrégation
# ----------------------------------------------------------------------

def _compteurs():
    return {"cases": 0, "renseignes": 0, "par_niveau": {n: 0 for n in NIVEAUX}}


def _ajouter(compteurs, remplissage):
    compteurs["cases"] += remplissage.get("champs_du_parc") or 0
    compteurs["renseignes"] += remplissage.get("renseignes") or 0
    for niveau, nombre in (remplissage.get("par_niveau") or {}).items():
        if niveau in compteurs["par_niveau"]:
            compteurs["par_niveau"][niveau] += nombre


def _taux(compteurs):
    niveaux = compteurs["par_niveau"]
    cases = compteurs["cases"]
    return {
        **compteurs,
        "taux_remplissage": bench._taux(compteurs["renseignes"], cases),
        "taux_applicable": bench._taux(niveaux[NIVEAU_FIABLE] + niveaux[NIVEAU_CONCORDANT], cases),
        "taux_a_verifier": bench._taux(niveaux[NIVEAU_A_RELIRE] + niveaux[NIVEAU_CONFLIT], cases),
    }


def construire(resumes):
    """Rapport agrégé : global, par fichier, par champ et par modèle."""
    total = _compteurs()
    par_fichier, par_champ, par_modele, avertissements = [], {}, {}, []
    batiments = batiments_en_erreur = rattaches = ecartees = non_traites = 0
    cout = 0.0

    for resume in resumes:
        compteurs = _compteurs()
        records = resume.get("records") or []
        en_erreur = sum(1 for r in records if r.get("statut") == "erreur")
        lies = sum(1 for r in records if r.get("rattachement") in ("matched", "fuzzy_match"))
        rejets = sum(len(r.get("rejected") or []) for r in records)

        for record in records:
            _ajouter(compteurs, record.get("remplissage") or {})
            _ajouter(total, record.get("remplissage") or {})
            for champ in record.get("champs") or []:
                _compter_champ(par_champ, champ)

        for etat in resume.get("modeles") or []:
            _compter_modele(par_modele, etat)

        batiments += len(records)
        batiments_en_erreur += en_erreur
        rattaches += lies
        ecartees += rejets
        non_traites += resume.get("non_traites") or 0
        cout += resume.get("cout") or 0.0
        avertissements += [f"{resume.get('fichier')} : {a}" for a in resume.get("avertissements") or []]

        erreur = resume.get("erreur")
        partiel = en_erreur or resume.get("non_traites")
        par_fichier.append({
            "fichier": resume.get("fichier"),
            "statut": "erreur" if erreur else ("partiel" if partiel else "ok"),
            "erreur": erreur,
            "detail": resume.get("detail"),
            "batiments": len(records),
            "batiments_en_erreur": en_erreur,
            "batiments_non_traites": resume.get("non_traites") or 0,
            "rattaches": lies,
            "valeurs_ecartees": rejets,
            **_taux(compteurs),
        })

    champs = sorted(par_champ.values(),
                    key=lambda c: (-(c[NIVEAU_CONFLIT] + c[NIVEAU_A_RELIRE]), c["champ"]))
    return {
        "global": {
            "fichiers": len(resumes),
            "fichiers_en_erreur": sum(1 for f in par_fichier if f["statut"] == "erreur"),
            "batiments": batiments,
            "batiments_en_erreur": batiments_en_erreur,
            "batiments_non_traites": non_traites,
            "rattaches": rattaches,
            "valeurs_ecartees": ecartees,
            "cout": round(cout, 6),
            **_taux(total),
        },
        "par_fichier": par_fichier,
        "champs_a_verifier": [c for c in champs if c[NIVEAU_CONFLIT] or c[NIVEAU_A_RELIRE]][:MAX_CHAMPS_AFFICHES],
        "modeles": sorted(par_modele.values(), key=lambda m: m["modele"]),
        "avertissements": avertissements,
    }


def _compter_champ(par_champ, champ):
    ligne = par_champ.setdefault(champ["champ"], {"champ": champ["champ"], **{n: 0 for n in NIVEAUX}})
    ligne[champ["niveau"]] += 1


def _compter_modele(par_modele, etat):
    ligne = par_modele.setdefault(etat.get("modele"), {
        "modele": etat.get("modele"), "fichiers_repondus": 0, "fichiers_muets": 0,
        "parts_tronquees": 0, "erreurs": {}, "cout": 0.0,
    })
    ligne["fichiers_repondus" if etat.get("repondu") else "fichiers_muets"] += 1
    ligne["parts_tronquees"] += etat.get("parts_tronquees") or 0
    ligne["cout"] += (etat.get("usage") or {}).get("cost") or 0.0
    for code, nombre in (etat.get("erreurs") or {}).items():
        ligne["erreurs"][code] = ligne["erreurs"].get(code, 0) + nombre


# ----------------------------------------------------------------------
# Export Excel
# ----------------------------------------------------------------------

def vers_excel(resumes):
    """Classeur du rapport, en octets."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    rapport = construire(resumes)
    classeur = Workbook()
    synthese = classeur.active
    synthese.title = "Synthèse"
    g = rapport["global"]
    niveaux = g["par_niveau"]
    _remplir(synthese, Font, ["Indicateur", "Valeur"], [
        ["Fichiers traités", g["fichiers"]],
        ["Fichiers en erreur", g["fichiers_en_erreur"]],
        ["Bâtiments analysés", g["batiments"]],
        ["Bâtiments en erreur", g["batiments_en_erreur"]],
        ["Bâtiments détectés non traités", g["batiments_non_traites"]],
        ["Bâtiments rattachés au parc", g["rattaches"]],
        ["Cases à renseigner (bâtiments × champs du parc)", g["cases"]],
        ["Cases renseignées", g["renseignes"]],
        ["Taux de remplissage", g["taux_remplissage"]],
        ["Taux applicable par défaut", g["taux_applicable"]],
        ["Taux à vérifier", g["taux_a_verifier"]],
        *[[_LIBELLES[n], niveaux[n]] for n in NIVEAUX],
        ["Valeurs écartées", g["valeurs_ecartees"]],
        ["Coût Albert", g["cout"]],
        ["Lecture", "Le niveau mesure l'accord entre modèles sur des valeurs citées ; "
                    "il ne prouve pas leur justesse."],
    ])

    _feuille(classeur, Font, "Par fichier",
             ["Fichier", "Statut", "Erreur", "Bâtiments", "En erreur", "Non traités", "Rattachés",
              "Cases", "Renseignées", "Taux remplissage", "Taux applicable", "Taux à vérifier",
              *[_LIBELLES[n] for n in NIVEAUX], "Valeurs écartées"],
             [[f["fichier"], f["statut"], f["erreur"], f["batiments"], f["batiments_en_erreur"],
               f["batiments_non_traites"], f["rattaches"], f["cases"], f["renseignes"],
               f["taux_remplissage"], f["taux_applicable"], f["taux_a_verifier"],
               *[f["par_niveau"][n] for n in NIVEAUX], f["valeurs_ecartees"]]
              for f in rapport["par_fichier"]])

    valeurs, ecartees = [], []
    for resume in resumes:
        for record in resume.get("records") or []:
            debut = [resume.get("fichier"), record.get("intitule") or (record.get("index") or 0) + 1]
            for champ in record.get("champs") or []:
                premiere = (champ.get("classes") or [{}])[0]
                valeurs.append([
                    *debut, champ["champ"], _LIBELLES[champ["niveau"]], champ.get("valeur"),
                    f"{champ.get('repondants')}/{champ.get('interroges')}",
                    " | ".join(f"{c['valeur']} ({', '.join(c['modeles'])})" for c in champ.get("classes") or []),
                    premiere.get("libelle_source"), premiere.get("page"), premiere.get("citation"),
                ])
            for rejet in record.get("rejected") or []:
                ecartees.append([*debut, rejet.get("name"), rejet.get("value"), rejet.get("reason"),
                                 ", ".join(rejet.get("modeles") or [])])

    _feuille(classeur, Font, "Valeurs",
             ["Fichier", "Bâtiment", "Champ", "Niveau", "Valeur proposée", "Réponses",
              "Valeurs par modèle", "Libellé du document", "Page", "Citation"], valeurs)
    _feuille(classeur, Font, "Valeurs écartées",
             ["Fichier", "Bâtiment", "Champ", "Valeur", "Motif", "Modèles"], ecartees)
    _feuille(classeur, Font, "Modèles",
             ["Modèle", "Fichiers avec réponse", "Fichiers sans réponse", "Parts tronquées",
              "Erreurs", "Coût"],
             [[m["modele"], m["fichiers_repondus"], m["fichiers_muets"], m["parts_tronquees"],
               ", ".join(f"{code} × {n}" for code, n in sorted(m["erreurs"].items())),
               round(m["cout"], 6)]
              for m in rapport["modeles"]])

    sortie = io.BytesIO()
    classeur.save(sortie)
    return sortie.getvalue()


def _feuille(classeur, Font, titre, entetes, lignes):
    _remplir(classeur.create_sheet(titre), Font, entetes, lignes)


def _remplir(feuille, Font, entetes, lignes):
    feuille.append(entetes)
    for cellule in feuille[1]:
        cellule.font = Font(bold=True)
    feuille.freeze_panes = "A2"
    for ligne in lignes:
        feuille.append([_cellule(v) for v in ligne])
        for cellule in feuille[feuille.max_row]:
            # Le texte vient de documents déposés : « =… » ne doit jamais
            # devenir une formule à l'ouverture du classeur.
            if isinstance(cellule.value, str):
                cellule.data_type = "s"
    for colonne in feuille.columns:
        largeur = max(len(str(c.value)) if c.value is not None else 0 for c in colonne)
        feuille.column_dimensions[colonne[0].column_letter].width = min(max(12, largeur + 2), 60)


def _cellule(valeur):
    if valeur is None or isinstance(valeur, (int, float)):
        return valeur
    return str(valeur)
