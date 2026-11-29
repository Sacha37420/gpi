"""
Phase 3/4 (to_do_calculate.md) — bascule vers le moteur SQL.

**Bascule activée par défaut pour tous les kinds depuis le 2026-08-04**,
décision explicite de l'utilisateur après validation du rapport de parité
(.doc/documentation_technique/historique/PHASE3_REPORT.md — 1 254 600 comparaisons, 0
divergence, bench_small + bench_medium) et test du repli automatique.
L'ancien moteur (ExcelCalculator / basic_extraction.Calculation) n'est plus
le chemin de calcul principal pour calculateForce — il reste dans le code,
"archivé" au sens où il ne sert plus que (a) de repli automatique en cas
d'erreur SQL ci-dessous, (b) pour l'import/ré-export Excel, qui en a
toujours besoin (cf. to_do_calculate.md, hors périmètre de cette migration).

Portée : `calculateForce` (les 9 kinds), le point d'entrée central du calcul
de groupe. Le chemin parallèle de `batiments.py` (classe `Bats`/`calculation`,
utilisée par `add_line`/`recalculate_building`) n'est PAS concerné — hors
périmètre explicite de to_do_calculate.md, non modifié.

Configuration (variable d'environnement SQL_ENGINE_KINDS) :
- **absente** (défaut) : SQL pour TOUS les kinds.
- **vide** (`SQL_ENGINE_KINDS=`) : échappatoire explicite — force l'ancien
  moteur Python pour tout, sans redéploiement de code, si un problème
  imprévu apparaissait en production.
- **liste de kind_ids** (ex. `SQL_ENGINE_KINDS=8,3`) : comportement d'origine
  de la Phase 3, seuls les kinds listés utilisent SQL — utile pour revenir à
  un déploiement progressif si besoin (ex. après ajout d'un nouveau kind non
  encore validé par un rapport de parité).

Pour un kind basculé, calculateForce utilise le compilateur SQL comme source
de vérité, et retombe AUTOMATIQUEMENT sur l'ancien moteur Python UNIQUEMENT
en cas d'erreur SQL (exception de compilation, timeout, erreur d'exécution)
— jamais en cas de divergence silencieuse. Une cellule de sortie SQL à NULL
est un échec de calcul (cf. rapport Phase 2 — équivalent SQL d'une exception
Python).

Granularité des échecs (changé le 2026-08-26, décision utilisateur) : la
version d'origine reproduisait le "tout ou rien par bâtiment" du moteur
Python — un seul NULL et le bâtiment entier était exclu, sans qu'on sache
quelle colonne avait échoué. Désormais `compute_kind_via_sql` nomme les
colonnes en échec une par une, et calculateForce écrit partiellement : les
colonnes réussies sont persistées, celles en échec explicitement remises à
NULL (jamais laissées à leur valeur d'un calcul précédent, qui serait
périmée). Ces noms de colonnes alimentent la table {tablename}errors.

Portée du calcul (changé le 2026-11-19, to_do_recalcul.md §3) : le SQL ne
calculait que des parcs entiers, quels que soient les `bat_ids` reçus — qui ne
servaient qu'à repérer les bâtiments absents du résultat. Désormais
`compute_kind_via_sql` filtre par bâtiment, sauf si l'appelant demande
explicitement `tout_le_parc=True` (le choix lui appartient : passer cinquante
mille identifiants dans un `= ANY` à la place d'un parcours complet peut
dégrader le plan).

Garde-fou de durée (D8) : `SET LOCAL statement_timeout`, réglable par
SQL_ENGINE_TIMEOUT_MS (portée filtrée) et SQL_ENGINE_TIMEOUT_MS_PARC (parc
entier). **Les deux valent 60 000 ms par défaut, comme avant** : les régler
différemment demande la mesure du lot 0 de to_do_recalcul.md, et inventer un
chiffre ici reviendrait à déplacer le repli silencieux plutôt qu'à le
supprimer. Le dépassement, lui, est désormais journalisé avec la portée et le
nombre de bâtiments, pour que le journal de production puisse enfin répondre à
la question « le repli Python est-il atteint, et à quelle fréquence ? ».
"""
import logging
import os

logger = logging.getLogger(__name__)

_raw = os.getenv("SQL_ENGINE_KINDS")  # None si la variable est absente de l'environnement

#: Garde-fou de durée, en millisecondes (cf. en-tête, D8).
TIMEOUT_MS = int(os.getenv("SQL_ENGINE_TIMEOUT_MS", "60000"))
TIMEOUT_MS_PARC = int(os.getenv("SQL_ENGINE_TIMEOUT_MS_PARC", str(TIMEOUT_MS)))

if _raw is None:
    _MODE = "all"    # défaut depuis le 2026-08-04 : SQL pour tous les kinds
    SWITCHED_KIND_IDS = frozenset()
elif _raw.strip() == "":
    _MODE = "none"    # échappatoire explicite : Python pour tout
    SWITCHED_KIND_IDS = frozenset()
else:
    _MODE = "list"
    SWITCHED_KIND_IDS = frozenset(int(k) for k in _raw.split(",") if k.strip())


def is_switched(kind_id: int) -> bool:
    if _MODE == "all":
        return True
    if _MODE == "none":
        return False
    return kind_id in SWITCHED_KIND_IDS


class SqlEngineError(Exception):
    """Levée si le calcul SQL échoue — l'appelant doit alors retomber sur le moteur Python."""


def compute_kind_via_sql(kind_id: int, group_basename: str, bat_ids: list,
                         tout_le_parc: bool = False):
    """
    Calcule un kind entier via le compilateur SQL pour les seuls bat_ids
    donnés — ou pour tout le parc si `tout_le_parc=True`, auquel cas `bat_ids`
    ne sert plus qu'à nommer les bâtiments attendus. Retourne
    (ind_by_id, def_by_id, failed_by_id).

    ind_by_id / def_by_id : {bat_id: {colonne: valeur}}. Contrairement à la
    version d'origine (« tout ou rien par bâtiment », cf. en-tête de ce
    fichier), TOUTES les colonnes de sortie du kind sont présentes pour chaque
    bâtiment revenu du SQL, une colonne en échec valant None — calculateForce
    les écrit telles quelles (écriture partielle : les colonnes réussies sont
    persistées, celles en échec explicitement remises à NULL, décision
    utilisateur du 2026-08-26).

    failed_by_id : {bat_id: {"indicators": [col, ...], "default": [col, ...]}}
    pour les seuls bâtiments ayant au moins une colonne en échec — c'est la
    granularité par indicator/default qui alimente la table {tablename}errors.
    Un bâtiment absent du résultat SQL (ne devrait pas arriver) est signalé
    avec la totalité des colonnes du kind et n'est PAS écrit, faute de ligne.

    Rappel de sémantique (cf. `expression_compiler.py`) : une feuille
    (input/default/littéral) est toujours résolue en texte non-NULL, donc un
    NULL en sortie signifie exclusivement « échec de calcul propagé » — jamais
    « valeur vide ». C'est ce qui rend la détection par colonne fiable.

    Lève SqlEngineError sur toute erreur de compilation/exécution SQL —
    l'appelant doit alors basculer sur le moteur Python pour tout le kind.
    """
    from django.db import connection, transaction
    from . import compiled_cache
    from .kind_compiler import KindCompiler, injecter_batiments
    from .expression_compiler import CompileError
    from .dependency_graph import CycleError

    filtre = not tout_le_parc
    timeout_ms = TIMEOUT_MS_PARC if tout_le_parc else TIMEOUT_MS
    portee = "parc entier" if tout_le_parc else f"{len(bat_ids)} bâtiment(s)"
    try:
        # Le texte compilé ne dépend que de (kind, groupe, présence du filtre) :
        # il est gardé par compiled_cache, les identifiants étant substitués
        # au marqueur juste après.
        compiled = compiled_cache.obtenir(
            kind_id, group_basename, filtre,
            lambda: KindCompiler(kind_id, group_basename,
                                 filtre_batiments=filtre).compile())
        sql = injecter_batiments(compiled["sql"], bat_ids) if filtre else compiled["sql"]
        # transaction.atomic() imbriqué = SAVEPOINT Postgres : calculateForce
        # tourne dans le atomic() englobant de CurrentUserMiddleware (toute la
        # requête, cf. middleware.py), qui ne connaît pas de rollback partiel.
        # Sans ce savepoint, une vraie erreur d'exécution SQL (pas seulement
        # une erreur de compilation Python) laisse la transaction Postgres
        # "aborted" : repli sur le moteur Python inclus, TOUTE requête
        # suivante sur cette connexion échoue avec "current transaction is
        # aborted" — y compris pour les kinds suivants de la même requête
        # (constaté le 2026-09-08 : kind_id en échec puis tous les kinds
        # suivants échouent en cascade). Le savepoint isole l'échec au kind
        # concerné.
        with transaction.atomic():
            with connection.cursor() as c:
                c.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
                c.execute(sql)
                cols = [d[0] for d in c.description]
                rows = c.fetchall()
    except (CompileError, CycleError) as e:
        raise SqlEngineError(f"Erreur de compilation SQL pour kind_id={kind_id}: {e}") from e
    except Exception as e:
        raise SqlEngineError(
            f"Erreur d'exécution SQL pour kind_id={kind_id} (portée={portee}, "
            f"statement_timeout={int(timeout_ms)} ms): {e}") from e

    ind_cols = compiled["indicator_columns"]
    def_cols = compiled["default_columns"]

    ind_by_id = {}
    def_by_id = {}
    failed_by_id = {}
    seen_bat_ids = set()

    for row in rows:
        row_dict = dict(zip(cols, row))
        bat_id = row_dict["id"]
        seen_bat_ids.add(bat_id)
        ind_vals = {c: row_dict.get(f"ind__{c}") for c in ind_cols}
        def_vals = {c: row_dict.get(f"def__{c}") for c in def_cols}

        # Les colonnes NULL sont nommées une par une (et non plus réduites à un
        # booléen « ce bâtiment a échoué ») : c'est le prérequis de la table
        # errors, qui doit citer l'indicator/default fautif par son nom.
        failed_ind = [c for c, v in ind_vals.items() if v is None]
        failed_def = [c for c, v in def_vals.items() if v is None]
        if failed_ind or failed_def:
            failed_by_id[bat_id] = {"indicators": failed_ind, "default": failed_def}

        # Écrit même partiellement : les colonnes en échec restent à None et
        # seront persistées en NULL par calculateForce.
        if ind_vals:
            ind_by_id[bat_id] = ind_vals
        if def_vals:
            def_by_id[bat_id] = def_vals

    for bat_id in bat_ids:
        if bat_id not in seen_bat_ids:
            # Absent du résultat SQL (ne devrait pas arriver) : aucune valeur à
            # écrire, tout le kind est en échec pour ce bâtiment.
            failed_by_id[bat_id] = {"indicators": list(ind_cols), "default": list(def_cols)}

    logger.info(
        "SQL_ENGINE_KINDS kind_id=%s group=%s portée=%s: %d/%d bâtiments sans aucune "
        "colonne en échec via SQL",
        kind_id, group_basename, portee,
        len(bat_ids) - len(failed_by_id), len(bat_ids),
    )
    return ind_by_id, def_by_id, failed_by_id
