"""
L'agent qui propose le mappage d'orchestration du parc (bilan thermique, lot 9).

**Il propose, il n'enregistre rien.** La sortie de ce module ne touche ni
`tb_parc_config` ni une étude : elle remplit l'éditeur de la page Parc, et
c'est l'utilisateur qui regarde les combinaisons puis clique « Enregistrer ».
Même règle, même raison et même forme que `display.agent`.

**Pourquoi c'est un usage à faible risque malgré son effet massif.** Un mappage
décide des paramètres de CHAQUE bâtiment d'un parc : une règle fausse fait
calculer trois cents bâtiments de travers, et le résultat est plausible. Trois
choses rendent ça acceptable :

1. **Tout l'espace de sortie est fermé par des données que nous possédons.**
   Un nom de cible vient de `parc.MAPPABLE_TARGETS`, une colonne d'input de
   `parc.input_columns`, une clef de combinaison de `parc.distinct_combos` —
   donc des combinaisons **réellement présentes** dans le parc —, un
   identifiant de paroi du catalogue, une valeur numérique de ses bornes. Le
   modèle ne peut pas inventer : il choisit dans des listes.
2. **Rien n'est proposé sans passer la validation du serveur** (`verify`), qui
   est celle de l'enregistrement, plus un essai à blanc de chaque valeur.
3. **Rien n'est appliqué sans un humain**, et le pipeline consigne ensuite la
   source de chaque choix (`parc.evaluate` → `notes`).

**Les seuils des inputs numériques ne sont PAS produits par le modèle.** Ils
sont calculés par le serveur sur la distribution observée
(`parc.quantile_thresholds`) et passés par `thresholds_for`. Un seuil est un
nombre : le laisser inventer violerait le premier interdit du socle, et ferait
dépendre un découpage de classes d'un tirage de modèle.

**Deux étages, comme `enrichment.prefill`, et pour la même raison.** Soumettre
les 22 cibles avec leurs combinaisons et l'aide de 372 inputs sature la
fenêtre. Un premier appel bon marché ne porte que des NOMS et répond « quel
input détermine quelle cible ? » ; puis un appel par cible retenue, avec les
combinaisons réelles, l'aide des inputs et l'espace de valeurs. Une cible qui
échoue n'emporte pas les autres.

**Ce que l'agent ne peut pas garantir**, et qui reste à la relecture : qu'un
rattachement soit JUSTE. Que « Type de chauffage » détermine le modèle de murs
est une hypothèse de l'utilisateur, pas un fait vérifiable mécaniquement. D'où
le `pourquoi` exigé de chaque règle, et la couverture affichée : combien de
bâtiments tombent sur le mappage, combien sur un défaut.
"""

import json
import logging

from ..albert.client import AlbertUsage
from ..albert.completions import build_messages, chat_json
from ..albert.errors import AlbertError
from ..documents.prompts import SOCLE

logger = logging.getLogger("pyabcd.albert")

#: Cibles remplies au plus dans une proposition. Chacune coûte un appel : le
#: plafond est une garde de dépense, pas une limite du mappage (l'utilisateur
#: peut relancer, ou compléter à la main).
MAX_TARGETS = 8
#: Inputs par règle — la borne du serveur (`parc.MAX_MAPPING_INPUTS`).
MAX_RULE_INPUTS = 3
#: Combinaisons écrites dans un prompt de remplissage. Au-delà, les plus
#: fréquentes d'abord : une queue de combinaisons à un bâtiment ne vaut pas
#: la fenêtre de contexte qu'elle coûte, et le défaut de la règle les couvre.
MAX_COMBOS_IN_PROMPT = 120
#: Une réponse de remplissage est courte (une valeur par combinaison). La
#: marge est large parce qu'une troncature fait échouer l'appel.
MAX_TOKENS_SELECTION = 4000
MAX_TOKENS_FILL = 6000

#: Ce que cette tâche change au socle, et qu'il faut dire : le socle interdit
#: de produire un nombre, or une valeur de réglage EST un nombre. La
#: dérogation est explicite et bornée, sinon un modèle discipliné refuserait
#: tout — ou, pire, s'autoriserait en silence bien plus que ça.
DEROGATION = """
---

CE QUE CETTE TÂCHE CHANGE AU SOCLE, et rien d'autre.

Tu ne lis ici aucune donnée de bâtiment et tu n'en écris aucune. Tu règles un
MODÈLE DE CALCUL : les valeurs que tu rends sont des réglages (un pourcentage
de vitrage, un modèle de paroi, une consigne), choisis dans un espace fermé
qu'on te fournit. Ce ne sont pas des valeurs mesurées, et tu ne dois jamais
présenter l'une d'elles comme lue dans une source.

Trois choses restent interdites, sans exception :

1. Tu ne produis AUCUNE valeur hors de l'espace fourni — ni un nom de cible,
   ni une colonne d'input, ni une clef de combinaison, ni un identifiant de
   paroi, ni un nombre hors des bornes. Tout ce que tu rends est recopié
   d'une liste qu'on t'a donnée.
2. Tu ne calcules aucun seuil, aucune classe, aucune moyenne. Les classes de
   valeurs des inputs numériques sont calculées par le serveur et te sont
   fournies telles quelles.
3. Tu ne complètes pas par vraisemblance. Une combinaison dont l'input ne dit
   rien de la cible se laisse SANS valeur : le défaut du groupe s'y applique,
   et c'est le bon résultat. Un mappage à moitié rempli dont chaque ligne est
   justifiée vaut infiniment mieux qu'un mappage complet dont la moitié est
   devinée — parce que personne, ensuite, ne saura laquelle est laquelle, et
   que ce réglage s'appliquera à tous les bâtiments du parc."""


SELECTION_SYSTEM = SOCLE + DEROGATION + """

---

Ta tâche : dire quels inputs du parc déterminent quels paramètres du bilan
thermique, et seulement ceux dont tu es sûr.

On te fournit la liste des PARAMÈTRES réglables (les « cibles »), chacun avec
son sens et son unité, et la liste des INPUTS du parc, chacun avec son type et
ses valeurs possibles quand c'est une liste fermée.

- Une règle associe UNE cible à un à trois inputs. Au-delà d'un input, les
  combinaisons se multiplient et deviennent ingérables : n'en prends deux ou
  trois que si la cible dépend vraiment des deux (par exemple une époque de
  construction ET une rénovation connue).
- Ne retiens une cible que si l'input la DÉTERMINE. « Année de construction »
  détermine un modèle de murs ; « Nom de l'établissement » ne détermine rien.
  Un input qui ressemble au nom de la cible sans en parler ne compte pas.
- Le « pourquoi » dit en une phrase ce que l'input apprend sur la cible. S'il
  te faut un « probablement » ou un « souvent » pour l'écrire, c'est que la
  règle n'est pas sûre : ne la rends pas.
- Une liste vide est une réponse normale et utile. Beaucoup de parcs n'ont
  aucun input qui renseigne la physique du bâtiment.
- Tu ne rends ni valeur, ni seuil, ni table : seulement les couples
  cible / inputs. Les valeurs sont demandées ensuite, cible par cible."""


FILL_SYSTEM = SOCLE + DEROGATION + """

---

Ta tâche : donner, pour UN paramètre du bilan thermique, la valeur à retenir
pour chaque combinaison d'inputs réellement présente dans le parc.

On te fournit : le paramètre avec son sens, son unité et son espace de valeurs
(bornes, ou liste fermée) ; les inputs de la règle avec leur sens et leurs
valeurs ; et la liste des combinaisons observées, chacune avec sa clef, les
valeurs qu'elle représente et le nombre de bâtiments concernés.

- Une valeur par combinaison, au plus. La clef est recopiée EXACTEMENT de la
  liste fournie. Une clef absente de la liste fait rejeter la ligne.
- Laisse sans valeur toute combinaison que les inputs ne permettent pas de
  trancher — y compris « ∅ » (valeur manquante) et « non numérique ». C'est
  attendu, ce n'est pas un échec, et c'est préférable à une valeur plausible.
- « defaut » est la valeur de repli des bâtiments dont la combinaison n'est
  pas dans la table ou ne se résout pas. Ne le donne que s'il existe une
  valeur raisonnable pour « tous les autres » ; sinon omets-le, et c'est le
  défaut du groupe, saisi par l'utilisateur, qui s'appliquera.
- Les valeurs doivent être MONOTONES quand la cible l'est : si une classe
  d'année de construction plus récente vaut un mur mieux isolé, l'ordre des
  classes doit se retrouver dans l'ordre des valeurs. Une inversion est le
  signe d'une erreur de lecture des classes.
- Le « commentaire » est en une ou deux phrases, pour l'utilisateur : ce que
  tu as supposé, et ce que tu n'as pas pu trancher. C'est le seul endroit où
  tu t'adresses à lui."""


def selection_schema(targets, cols):
    """Schéma de la sélection : deux énumérations fermées, et rien d'ouvert.

    `targets` et `cols` sont les listes réelles ; les y refermer rend un nom
    inventé impossible à la génération comme à la vérification."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["regles"],
        "properties": {
            "regles": {
                "type": "array",
                "maxItems": 40,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["cible", "inputs", "pourquoi"],
                    "properties": {
                        "cible": {"type": "string", "enum": list(targets)},
                        "inputs": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": MAX_RULE_INPUTS,
                            "items": {"type": "string", "enum": list(cols)},
                        },
                        "pourquoi": {"type": "string", "minLength": 10, "maxLength": 300},
                    },
                },
            },
            "commentaire": {"type": "string", "maxLength": 600},
        },
    }


def value_schema(spec):
    """Espace de valeurs d'une cible, en JSON Schema — fermé dans les trois
    cas : liste d'identifiants, liste de chaînes, ou bornes numériques."""
    if spec['kind'] == 'model':
        return {"type": "integer", "enum": list(spec['ids'])}
    if spec['kind'] == 'enum':
        return {"type": "string", "enum": list(spec['values'])}
    return {"type": "number", "minimum": spec['min'], "maximum": spec['max']}


def fill_schema(spec, keys):
    """Schéma du remplissage d'une cible. `keys` : les clefs de combinaison
    réelles. `defaut` n'est pas requis — on préfère une absence à un `null`,
    qui se confond avec « je n'ai pas su »."""
    valeur = value_schema(spec)
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["valeurs"],
        "properties": {
            "valeurs": {
                "type": "array",
                "maxItems": max(len(keys), 1),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["clef", "valeur"],
                    "properties": {
                        "clef": {"type": "string", "enum": list(keys)},
                        "valeur": valeur,
                    },
                },
            },
            "defaut": valeur,
            "commentaire": {"type": "string", "maxLength": 500},
        },
    }


def propose(client, *, targets, inputs, combos_for, thresholds_for, verify,
            model=None, max_targets=MAX_TARGETS, reparations=1):
    """Propose un mappage d'orchestration. Rend `(rapport, usage)`.

    `targets` : {cible: spec} de `targets.resolve()` — espaces déjà fermés.
    `inputs` : les inputs mappables du groupe, {'col', 'name', 'type',
    'discrete', 'numeric', 'choices', 'help'}.
    `combos_for(specs)` : les combinaisons réelles du parc pour des inputs de
    règle normalisés — `parc.distinct_combos`.
    `thresholds_for(col)` : les classes d'un input numérique, calculées par le
    serveur ; `[]` ou None quand elles ne peuvent pas l'être (l'input est
    alors écarté, jamais deviné).
    `verify(mapping)` : la validation du serveur, `(erreurs, avertissements)`.

    Le rapport porte `propose` (le mappage, prêt pour l'éditeur), `retenues`,
    `ecartees` (avec le motif — un écart est un résultat, pas un silence),
    `couverture` par cible, `erreurs`, `avertissements`, `appels`.
    """
    if not targets:
        return _sans_appel("aucune cible n'a pu être proposée : bornes ou catalogue "
                           "des parois introuvables"), None
    mappables = [i for i in inputs if i.get('discrete') or i.get('numeric')]
    if not mappables:
        return _sans_appel("aucun input de ce groupe n'est exploitable par un mappage "
                           "(ni discret, ni numérique)"), None

    cols = [i['col'] for i in mappables]
    par_col = {i['col']: i for i in mappables}
    usage = AlbertUsage()
    appels = 0

    conversation = build_messages(
        SELECTION_SYSTEM, _message_selection(targets, mappables))
    try:
        reponse, consommation, _meta = chat_json(
            conversation,
            schema=selection_schema(list(targets), cols),
            schema_name="mappage_selection",
            client=client,
            model=model,
            max_tokens=MAX_TOKENS_SELECTION,
        )
    except AlbertError as exc:
        logger.warning("agent de mappage : sélection refusée (%s)", exc.code)
        raise
    appels += 1
    usage = usage + consommation

    retenues, ecartees = _trier_selection(reponse.get('regles') or [], targets, par_col,
                                          thresholds_for, max_targets)
    commentaire_general = reponse.get('commentaire')

    mapping = {}
    details = []
    couverture = {}
    avertissements = []
    for choix in retenues:
        target = choix['cible']
        combos, tronque = combos_for(choix['specs'])
        lisibles = [c for c in combos if c.get('key') is not None]
        if not lisibles:
            ecartees.append({'cible': target,
                             'motif': "aucune combinaison lisible dans le parc pour ces inputs "
                                      "(valeurs manquantes, ou non numériques)"})
            continue
        montrees = sorted(lisibles, key=lambda c: -(c.get('count') or 0))[:MAX_COMBOS_IN_PROMPT]
        if tronque or len(montrees) < len(lisibles):
            avertissements.append(
                f"« {targets[target]['label']} » : {len(lisibles)} combinaisons présentes, "
                f"{len(montrees)} soumises (les plus fréquentes) — les autres retomberont sur le "
                "défaut de la règle."
            )
        try:
            rule, commentaire, tentatives, consommation, erreurs = _remplir(
                client, target, targets[target], choix, montrees, par_col, verify,
                model=model, reparations=reparations)
        except AlbertError as exc:
            logger.warning("agent de mappage : remplissage de %s refusé (%s)", target, exc.code)
            raise
        appels += tentatives
        usage = usage + consommation
        if rule is None:
            ecartees.append({'cible': target,
                             'motif': "proposition refusée par la validation du serveur : "
                                      + " ; ".join(erreurs[:3])})
            continue
        mapping[target] = rule
        sans_valeur = [c['values'] for c in montrees if c['key'] not in rule['table']]
        couverture[target] = {
            'combinaisons': len(lisibles),
            'mappees': len(rule['table']),
            'sans_valeur': len(sans_valeur),
            'batiments_mappes': sum(c.get('count') or 0 for c in montrees
                                    if c['key'] in rule['table']),
            'defaut': rule.get('default'),
        }
        details.append({'cible': target, 'pourquoi': choix['pourquoi'],
                        'commentaire': commentaire,
                        'inputs': [s['col'] for s in choix['specs']]})

    erreurs, avertissements_serveur = ([], [])
    if mapping:
        erreurs, avertissements_serveur = verify(mapping)
    if erreurs:
        # Les règles ont pourtant passé la validation une par une : un refus
        # ici est un désaccord ENTRE règles. On rend le mappage sous `refuse`
        # plutôt que de le laisser remplir l'éditeur.
        logger.warning("agent de mappage : mappage assemblé refusé : %s", erreurs[:5])
        return {
            'appel_effectue': True,
            'propose': None,
            'refuse': mapping,
            'retenues': details,
            'ecartees': ecartees,
            'couverture': couverture,
            'commentaire': commentaire_general,
            'erreurs': erreurs,
            'avertissements': avertissements + avertissements_serveur,
            'appels': appels,
        }, usage

    return {
        'appel_effectue': True,
        'propose': mapping,
        'refuse': None,
        'retenues': details,
        'ecartees': ecartees,
        'couverture': couverture,
        'commentaire': commentaire_general,
        'erreurs': [],
        'avertissements': avertissements + avertissements_serveur,
        'appels': appels,
    }, usage


# ── Détail ───────────────────────────────────────────────────────────────────


def _trier_selection(regles, targets, par_col, thresholds_for, max_targets):
    """Règles retenues et règles écartées, avec le motif de chaque écart.

    Ce qui se décide ici, et pas dans le schéma : une cible proposée deux
    fois, un input répété, un numérique dont le serveur ne sait pas calculer
    les classes, et le plafond de dépense. Aucun de ces cas n'est une faute du
    modèle — ce sont des décisions qui nous appartiennent."""
    retenues, ecartees, vues = [], [], set()
    for regle in regles:
        target = regle.get('cible')
        if target not in targets:
            continue                      # le schéma l'a déjà fermé ; garde de ceinture
        if target in vues:
            ecartees.append({'cible': target, 'motif': "cible proposée plusieurs fois : "
                                                       "seule la première est retenue"})
            continue
        cols = []
        for col in regle.get('inputs') or []:
            if col in par_col and col not in cols:
                cols.append(col)
        if not cols:
            ecartees.append({'cible': target, 'motif': "aucun input exploitable"})
            continue
        specs, probleme = [], None
        for col in cols:
            info = par_col[col]
            thresholds = None
            if info.get('numeric') and not info.get('discrete'):
                thresholds = [float(t) for t in (thresholds_for(col) or [])]
                if not thresholds:
                    probleme = (f"l'input « {info['name']} » est numérique et ses classes de "
                                "valeurs n'ont pas pu être calculées sur ce parc (valeurs "
                                "absentes ou toutes identiques)")
                    break
            specs.append({'col': col, 'thresholds': thresholds, 'default': None})
        if probleme:
            ecartees.append({'cible': target, 'motif': probleme})
            continue
        vues.add(target)
        if len(retenues) >= max_targets:
            ecartees.append({'cible': target,
                             'motif': f"au-delà des {max_targets} cibles d'une proposition "
                                      "(relancez pour les suivantes)"})
            continue
        retenues.append({'cible': target, 'specs': specs,
                         'pourquoi': regle.get('pourquoi') or ''})
    return retenues, ecartees


def _remplir(client, target, spec, choix, combos, par_col, verify, *, model, reparations):
    """Table d'une cible, vérifiée par le serveur, avec une reprise au plus.

    Rend `(rule, commentaire, appels, usage, erreurs)` — `rule` à None quand
    la validation refuse encore après reprise."""
    keys = [c['key'] for c in combos]
    schema = fill_schema(spec, keys)
    conversation = build_messages(
        FILL_SYSTEM, _message_remplissage(target, spec, choix, combos, par_col))
    usage = AlbertUsage()
    appels = 0
    erreurs = []
    reponse = {}
    for tentative in range(reparations + 1):
        reponse, consommation, _meta = chat_json(
            conversation,
            schema=schema,
            schema_name=f"mappage_{target.replace('.', '_')}",
            client=client,
            model=model,
            max_tokens=MAX_TOKENS_FILL,
        )
        appels += 1
        usage = usage + consommation
        rule = _rule_from(reponse, choix['specs'])
        erreurs, _avertissements = verify({target: rule})
        if not erreurs:
            return rule, reponse.get('commentaire'), appels, usage, []
        if tentative < reparations:
            conversation = conversation + [
                {"role": "assistant", "content": json.dumps(reponse, ensure_ascii=False)},
                {"role": "user", "content": _consigne_reparation(erreurs)},
            ]
    return None, reponse.get('commentaire'), appels, usage, erreurs


def _rule_from(reponse, specs):
    """Règle au format du serveur. Une clef répétée garde sa PREMIÈRE valeur :
    un modèle qui se contredit sur une combinaison n'a pas à être arbitré par
    l'ordre de lecture."""
    table = {}
    for entree in reponse.get('valeurs') or []:
        clef = entree.get('clef')
        if clef is not None and clef not in table:
            table[clef] = entree.get('valeur')
    return {'inputs': specs, 'table': table, 'default': reponse.get('defaut')}


def _message_selection(targets, inputs):
    lignes = ["PARAMÈTRES réglables (les cibles) :", ""]
    for target, spec in targets.items():
        lignes.append(f"- « {target} » — {spec['label']}")
        lignes.append(f"  Sens : {spec['sense']}")
        lignes.append(f"  Valeurs : {_espace_texte(spec)}")
    lignes += ["", f"INPUTS du parc ({len(inputs)}), et aucun autre :", ""]
    for info in inputs:
        lignes.append(f"- « {info['col']} » — {info['name']} ({_type_texte(info)})")
    lignes += [
        "",
        ("Rends les couples cible / inputs dont tu es sûr, avec leur pourquoi. "
         "Pas de valeurs : elles seront demandées cible par cible."),
    ]
    return "\n".join(lignes)


def _message_remplissage(target, spec, choix, combos, par_col):
    lignes = [
        f"PARAMÈTRE à régler : « {target} » — {spec['label']}",
        f"Sens : {spec['sense']}",
        f"Valeurs admises : {_espace_texte(spec)}",
        "",
        "INPUTS de la règle :",
    ]
    for rule_spec in choix['specs']:
        info = par_col[rule_spec['col']]
        lignes.append(f"- « {info['col']} » — {info['name']} ({_type_texte(info)})")
        aide = (info.get('help') or '').strip()
        if aide:
            lignes.append(f"  Sens du champ : {aide}")
        if rule_spec['thresholds']:
            classes = ", ".join(f"{t:g}" for t in rule_spec['thresholds'])
            lignes.append(f"  Classes calculées par le serveur, aux seuils : {classes}")
    lignes += ["", f"COMBINAISONS observées dans le parc ({len(combos)}) :", ""]
    for combo in combos:
        valeurs = " × ".join(f"« {v} »" for v in combo.get('values') or [])
        lignes.append(f"- clef {combo['key']} — {valeurs} "
                      f"({combo.get('count') or 0} bâtiment(s))")
    lignes += [
        "",
        ("Donne la valeur de chaque combinaison que les inputs permettent de trancher, en "
         "recopiant sa clef exactement. Laisse les autres sans valeur."),
    ]
    return "\n".join(lignes)


def _espace_texte(spec):
    if spec['kind'] == 'model':
        noms = spec.get('names') or {}
        return ", ".join(f"{i} = « {noms.get(i, i)} »" for i in spec['ids'])
    if spec['kind'] == 'enum':
        labels = spec.get('labels') or {}
        return ", ".join(
            f"« {v} »" + (f" ({labels[v]})" if labels.get(v) and labels[v] != v else "")
            for v in spec['values'])
    return f"nombre de {spec['min']:g} à {spec['max']:g}"


def _type_texte(info):
    if info.get('choices'):
        return "liste fermée : " + ", ".join(f"« {c} »" for c in info['choices'])
    if info.get('numeric'):
        return f"numérique ({info.get('type') or '?'}), classé par seuils"
    return f"type {info.get('type') or '?'}"


def _consigne_reparation(erreurs):
    """Les messages du serveur, réinjectés tels quels : ils nomment la cible et
    la faute, ce qui est exactement ce qu'il faut pour corriger sans tout
    reprendre."""
    liste = "\n".join(f"- {e}" for e in erreurs[:10])
    return (
        "Le serveur refuse cette table. Écarts relevés :\n"
        f"{liste}\n\n"
        "Renvoie la MÊME table, corrigée sur ces seuls points. Retire une ligne plutôt que "
        "d'y mettre une valeur approchante."
    )


def _sans_appel(motif):
    return {
        'appel_effectue': False,
        'erreur': motif,
        'propose': None,
        'refuse': None,
        'retenues': [],
        'ecartees': [],
        'couverture': {},
        'commentaire': None,
        'erreurs': [],
        'avertissements': [],
        'appels': 0,
    }
