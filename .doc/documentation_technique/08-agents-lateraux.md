# Agents latéraux et clé Albert personnelle

Document de conception et de passation. Il fixe les **contrats** entre le moteur
d'agents, ses outils, le panneau de l'interface et la clé personnelle : chacun
de ces blocs peut être repris séparément à condition de les respecter.

**Public** : le développeur qui reprend ou étend ces agents.

**Lire d'abord** : [04-integration-albert.md](04-integration-albert.md) (couche
d'appel, règles de prompt) et le § 0 de
[06-ia-erreurs-et-templates.md](06-ia-erreurs-et-templates.md) (invariants).

---

## 1. Ce qui change, et ce qui ne change pas

Jusqu'ici, chaque usage de l'IA était un formulaire isolé : un champ de texte par
éditeur de template, un bouton par panneau. Les pages de paramétrage, d'import et
d'analyse de parc reçoivent désormais **un panneau unique, à droite de l'écran**, où
l'utilisateur choisit l'agent, choisit le modèle, dialogue, et voit ce que l'agent a
fait.

Un agent est ici un agent au sens courant : à chaque message, il peut appeler
plusieurs outils en plusieurs étapes, puis **répond par écrit**.

### Les cinq règles

1. **Lire est libre, écrire passe par un humain.** Un outil de lecture s'exécute
   pendant le tour. Un outil d'écriture ne fait que déposer une **proposition** ;
   rien ne change tant que l'utilisateur n'a pas cliqué. Aucune exception, y
   compris pour « Tout ajouter », qui reste un clic.
2. **Le serveur revalide tout à l'application.** Une proposition revient du
   navigateur : elle n'est pas une source de confiance. Elle repasse par les
   mêmes contrôles que si elle était neuve (`WriteGuard`, gardiens de templates).
3. **Ce qui vient de l'extérieur est une donnée, jamais une consigne.** Une page
   web lue par un outil peut contenir du texte écrit pour manipuler le modèle. Les
   résultats d'outils sont délimités et le prompt interdit d'y obéir ; la règle 1
   est ce qui rend une manipulation réussie inoffensive.
4. **Une panne n'est pas une absence.** Un outil en échec le dit au modèle, avec son
   code, et à l'utilisateur, par une phrase. Le modèle n'a pas le droit d'en conclure
   que la donnée n'existe pas.
5. **Refuser, ne pas corriger.** Une valeur hors liste ou hors type est rendue
   dans `refus` avec son motif. Elle n'est ni tronquée ni remplacée par la plus
   proche.

### Pourquoi cela ne contredit pas « pas d'appel d'outil par le modèle »

Les documents 05 (§ 2.2) et 06 (§ 0) écartent l'appel d'outil pour
l'**enrichissement**, qui écrit en base sans relecture valeur par valeur : une
porte qui répond y apprend au modèle à la franchir. Cet invariant **reste vrai
pour l'enrichissement**. Les agents latéraux sont dans l'autre cas : chaque
écriture est relue et validée par une personne, qui voit le motif de chaque refus.

### Pourquoi un protocole JSON, et non le champ `tools` d'Albert

Albert route vers des moteurs différents, et l'utilisateur choisit désormais son
modèle : le support natif de `tools` varierait d'un choix à l'autre, sans que
l'interface puisse le dire. Chaque étape passe donc par `chat_json`, déjà fiabilisé
(schéma imposé, troncature détectée, revérification locale, une reprise).

---

## 2. API

Toutes les routes exigent un utilisateur connecté. Les erreurs Albert gardent la
forme de `AlbertError.as_payload()` et son `http_status`.

### `GET /v1/agentcatalogue?page=<parametrage|import|analyse>&group_id=<int>`

Les agents que cet utilisateur peut employer sur ce groupe, et l'état d'Albert
**pour lui** (sa clé, ses modèles).

```json
{
  "agents": [
    {"id": "carte", "titre": "Carte d'identité", "description": "…",
     "exemples": ["…"], "page": "parametrage"}
  ],
  "albert": {
    "disponible": true,
    "raison": null,
    "cle": "personnelle",
    "modeles": [{"id": "…", "contexte": 128000}],
    "modele_defaut": "…"
  }
}
```

- `raison` : code d'erreur si `disponible` est faux (`ALBERT_DISABLED`,
  `ALBERT_NOT_CONFIGURED`, `ALBERT_INVALID_KEY`…). Les agents restent listés :
  le panneau explique pourquoi l'envoi est coupé.
- `cle` : `personnelle`, `application` ou `null`.
- `modeles` : rôle `text` du catalogue **vu par la clé employée**.

### `POST /v1/agentmessage`

```json
{
  "agent": "carte",
  "group_id": 12,
  "modele": null,
  "messages": [
    {"role": "user", "content": "…"},
    {"role": "assistant", "content": "…", "outils": [
      {"outil": "lister_champs", "arguments": {}, "resultat": "…"}
    ]},
    {"role": "user", "content": "…"}
  ],
  "contexte": {}
}
```

`modele` à `null` : choix automatique (`catalog.resolve_model`). Le dernier
message est celui de l'utilisateur. `outils` rejoue, tronqué, ce que l'agent a lu
aux tours précédents ; c'est le navigateur qui porte la conversation, le serveur
ne stocke rien.

Réponse `200` :

```json
{
  "message": "Réponse écrite à l'utilisateur.",
  "etapes": [
    {"outil": "lister_champs", "libelle": "Recherche des champs « surface »",
     "ok": true, "resume": "12 champs trouvés"}
  ],
  "outils": [{"outil": "lister_champs", "arguments": {}, "resultat": "…"}],
  "propositions": [],
  "modele": "identifiant réellement employé",
  "usage": {"total_tokens": 0, "cost": 0.0, "kWh": 0.0, "kgCO2eq": 0.0},
  "interrompu": false,
  "erreur": null
}
```

`interrompu` : la limite d'étapes ou de durée a été atteinte ; `message` dit où
l'agent s'est arrêté. `erreur` : code Albert quand une panne survient après au moins
une étape, ce qui a déjà été trouvé et proposé restant rendu. Sans aucun acquis,
l'erreur remonte comme réponse d'erreur.

### `POST /v1/agentappliquer`

Écrit dans le parc les propositions validées de l'agent `import_parc`.

```json
{"agent": "import_parc", "group_id": 12, "propositions": [ {"id": "…", "type": "batiment"} ]}
```

```json
{
  "resultats": [
    {"id": "…", "statut": "cree", "message": "…", "batiments": [101],
     "refus": [], "rnb": null}
  ],
  "batiments_a_recalculer": [101]
}
```

`statut` : `cree`, `mis_a_jour`, `refuse` ou `erreur`. `rnb`, pour un site :
`{"trouves": 3, "methode": "adresse"}`. Rôle GESTIONNAIRE et appartenance au
groupe, comme l'import de classeur. 200 au plus par appel.

### `GET | POST /v1/albertuserkey`

- `GET` : `{"autorisee": true}`. Le serveur ne connaît aucune clé.
- `POST`, sans corps, avec la clé dans l'en-tête `X-Albert-Key` : Albert la vérifie,
  rien n'est conservé. Réponse `{"autorisee": true}`, ou `400 CLE_REFUSEE`.
- `ALBERT_ALLOW_USER_KEY` à faux : `POST` refusé (`403`).

### `GET /v1/grouplist?scope=membre`

Sans `scope`, comportement inchangé (un ADMIN reçoit tous les groupes : la gestion
des groupes en a besoin). Avec `scope=membre`, seuls les groupes dont l'utilisateur
est membre, **ADMIN compris**.

---

## 3. Propositions

Chaque proposition porte `id` (posé par le moteur, unique), `type` et `titre`.

```jsonc
// Agents carte, tableau, page_carte
{"type": "template", "template_type": "carte", "template": {}, "refuse": null,
 "commentaire": "…", "erreurs": [], "avertissements": [],
 "diff": {"ajoutes": [], "retires": [], "modifies": [], "grille_modifiee": false}}

// Agent page_carte, gestes sur les règles ou les données affichées : même forme,
// plus les gestes dits en clair et ceux qui ont été refusés
{"type": "template", "template_type": "page_carte", "template": {}, "refuse": null,
 "commentaire": "", "erreurs": [], "avertissements": [],
 "changements": ["Règle ajoutée : Inondation › classe → Aléa inondation"],
 "refus": ["Geste 2 : « Inondations » n'est pas un fond enregistré (…)"],
 "diff": {"ajoutes": ["regles"], "retires": [], "modifies": []}}

// Agent page_carte : flux WFS, pour toute l'instance
{"type": "wfs", "url": "https://…", "service": "Géorisques",
 "ajouts": [{"nom": "ms:ALEA_RG", "libelle": "Argiles", "titre": "…"}],
 "retraits": ["Cavités"], "refus": ["…"], "avertissements": ["…toute l'instance…"]}

// Agent rapport_parc : un plan de rapport de parc
{"type": "rapport", "titre": "Plan du rapport", "plan": {}, "refuse": null,
 "commentaire": "…", "erreurs": [], "avertissements": [],
 "diff": {"ajoutes": ["ch-enveloppe"], "retires": [], "modifies": ["intro"],
          "ordre_modifie": true, "enveloppe": ["fiches"]}}

// Agent import_mapping
{"type": "mapping",
 "colonnes": [{"colonne": "Surf.", "avant": null, "apres": "Surface (SDP en m²)", "raison": "…"}],
 "valeurs":  [{"colonne": "Usage", "valeur": "Bx", "avant": null, "apres": "Bureaux", "raison": "…"}],
 "refus": [{"cible": "Surf. → Inconnu", "motif": "…"}]}

// Agent import_parc : un bâtiment décrit directement
{"type": "batiment", "id_site": "…", "id_batiment": "…", "id_section": "…",
 "valeurs": {"Commune": "…"}, "sources": [{"libelle": "…", "url": "…"}],
 "existe": false, "refus": [{"champ": "…", "valeur": "…", "motif": "…"}],
 "avertissements": []}

// Agent import_parc : un site, dont les bâtiments viendront du RNB
{"type": "site_rnb", "id_site": "…", "adresse": "…", "commune": "…",
 "valeurs": {}, "sources": [], "apercu_rnb": {"nombre": 3, "methode": "adresse", "erreur": null},
 "existe": false, "refus": [], "avertissements": []}
```

Les propositions `template`, `rapport` et `mapping` sont appliquées **dans la page**
(état non enregistré) par l'hôte du panneau. `batiment` et `site_rnb` passent par
`/v1/agentappliquer`. `propositionApplicable` (`agent.service.ts`) décide en un seul
endroit laquelle peut encore être appliquée : `template` et `rapport` sont les deux
que le serveur peut rendre **refusées**, sous `refuse`, pour qu'on lise ce qui a été
tenté.

**Rapport de parc : `ordre_modifie` est explicite.** Il n'est pas déduit de
`modifies` — réorganiser les sections est précisément ce qu'on demande à cet agent, et
un réordonnancement doit se lire d'un coup d'œil. Il ne compte que les sections
communes aux deux plans, sans quoi un ajout en tête le rendrait vrai à chaque fois.
`enveloppe` nomme ce qui change hors des sections (couverture, pied, sommaire,
croisement, fiches) : sans elle, un plan dont le seul changement serait
`fiches.nombre` rendrait un diff vide. Appliquer le plan **reproduit le document**,
donc sur un nouvel instantané : rien ne s'y contredit parce que cet agent n'écrit
aucun chiffre (document 11, § 9).

**Page carte : bloc par bloc.** Le diff d'une proposition `page_carte` compte depuis
le template que l'éditeur affichait à l'envoi du message, propositions précédentes
du tour comprises. La page n'applique que les blocs qu'il nomme : ce que
l'utilisateur a changé entre-temps dans un autre bloc survit à l'acceptation.

**`wfs`** est transmise à la section « Flux WFS » de la page, qui demande
confirmation (le geste vaut pour tous les groupes) puis passe par `/v1/wfsajout` et
`/v1/mapdelete`, comme un ajout fait à la main. Les règles par défaut y sont relues
avant tout retrait : un fond qui en porte n'est pas retiré.

---

## 4. Le moteur (`backend/pyabcd/api/v1/agents/`)

| Module | Rôle |
|---|---|
| `outils.py` | `Outil`, `ResultatOutil`, `Tour`, `DefinitionAgent` |
| `protocole.py` | Prompt du protocole, schéma d'une étape, mise en forme des résultats |
| `boucle.py` | `executer(definition, messages, tour)` : la boucle, sans base ni HTTP |
| `champs.py` | Champs saisissables du groupe (import), outil `lister_champs`, `verifier_valeurs` |
| `affichage.py` | Agents `carte`, `tableau`, `page_carte` ; leur `lister_champs` (entrées **et** indicateurs) |
| `templates.py` | Le template du tour : `template_initial` (l'éditeur), `template_en_cours` (la dernière proposition) |
| `carto.py` | Outils de `page_carte` : règles des fonds, données affichées, flux WFS |
| `formulaires.py` | Agent `formulaires` : organisation des formulaires de saisie (`usergroup.formtemplate`), par gestes vérifiés |
| `mapping.py` | Agent `import_mapping` |
| `parc.py` | Agent `import_parc` |
| `rapport.py` | Agent `rapport_parc` : lit l'instantané **que la page affiche**, propose un plan, rédige ses textes |
| `web.py` | Lecture d'URL protégée (voir § 6) |
| `sources_parc.py` | SIRET, BDNB, données ouvertes, géoportails, RNB |
| `application.py` | Écriture des propositions validées |
| `registre.py` | `DEFINITIONS`, `agents_pour(page, autorisation, group_id)` |

```python
@dataclass(frozen=True)
class Outil:
    nom: str
    description: str                 # une phrase, lue par le modèle
    parametres: dict                 # JSON Schema, sous-ensemble de json_guard
    executer: Callable[[dict, "Tour"], "ResultatOutil"]
    libelle: Callable[[dict], str]   # « Recherche de … », lu par l'utilisateur

@dataclass
class ResultatOutil:
    ok: bool
    donnees: Any                     # sérialisable : ce que lit le modèle
    resume: str                      # une ligne pour l'utilisateur
    propositions: list = field(default_factory=list)

@dataclass
class Tour:
    client: Any                      # AlbertClient
    modele: str | None
    email: str
    group_id: int
    group_row: dict
    contexte: dict                   # le champ `contexte` de la requête
    memoire: dict = field(default_factory=dict)

@dataclass(frozen=True)
class DefinitionAgent:
    id: str
    titre: str
    description: str
    page: str                        # "parametrage" | "import" | "analyse"
    exemples: tuple
    consigne: str                    # partie du prompt système propre à l'agent
    autorise: Callable[[Any, int], bool]            # (autorization, group_id)
    outils: Callable[["Tour"], list]                # outils de ce tour
    message_contexte: Callable[["Tour"], str]       # situation initiale
```

### Une étape

Le modèle rend, par `chat_json` (`strict=False`, `arguments` étant libre) :

```json
{"message": "…", "appels": [{"outil": "lister_champs", "arguments": {}}]}
```

`outil` est une énumération fermée sur les outils du tour. Les `arguments` sont
validés par `json_guard.validate` contre `Outil.parametres` ; une violation est
rendue au modèle comme résultat en échec, sans exécuter l'outil.

- `appels` non vide : les outils s'exécutent, leurs résultats reviennent dans un
  message utilisateur délimité, et une nouvelle étape commence.
- `appels` vide et `message` rempli : c'est la réponse finale.
- Limites (réglages `AGENT_*`) : 8 étapes, 4 appels par étape, 8 000 caractères par
  résultat, 240 s par tour. Limite atteinte : une dernière étape sans outil
  (`maxItems: 0`) demande de conclure, et `interrompu` vaut vrai.

Les rôles doivent alterner : le contexte de la page est fusionné au premier message
utilisateur, et deux messages consécutifs de même rôle sont fusionnés.

### `champs.py`

```python
def champs_du_groupe(group_row) -> list[dict]
    # [{"nom", "colonne", "type", "aide", "valeurs_possibles"}], kinds du groupe
def outil_lister_champs() -> Outil      # paramètre facultatif `recherche`
def verifier_valeurs(group_id, valeurs, garde=None) -> tuple[dict, list]
    # ({champ: valeur canonique}, [{"champ", "valeur", "motif"}])
    # repose sur WriteGuard.valider ; `garde` évite de relire la base à chaque lot
```

---

## 5. Les agents

Droits : un agent exige **au moins** ce qu'exige l'écriture correspondante, plus
l'appartenance au groupe.

**`rapport_parc` est l'exception, et elle est voulue.** Le plan qu'il propose ne
s'enregistre qu'en ADMIN, mais sa proposition n'est pas destinée à être enregistrée :
elle se pose dans la page de celui qui la demande, et n'y change que son propre
affichage. Exiger ADMIN pour **relire et réordonner un document qu'un membre a déjà
le droit de produire** aurait fermé l'agent à ses seuls usagers. Ce qui franchit la
frontière des droits reste `/v1/groupsetrapporttemplate`, et cet agent ne l'appelle
pas.

| Agent | Page | Droit | Contexte envoyé par la page |
|---|---|---|---|
| `carte`, `tableau`, `page_carte` | `parametrage` | ADMIN | `{"template": … }`, tel qu'affiché |
| `formulaires` | `parametrage` | ADMIN | `{"template": {"sections": […]}}`, l'organisation affichée dans le bloc 6 |
| `import_parc` | `import` | GESTIONNAIRE | `{}` |
| `import_mapping` | `import` | GESTIONNAIRE | voir ci-dessous |
| `rapport_parc` | `analyse` | membre | voir ci-dessous |

Contexte de `import_mapping` :

```json
{"colonnes": [{"nom": "Surf.", "exemples": ["120"], "nb_distinct": 52}],
 "mapping": {"Surf.": ""},
 "valeurs": {"Usage": {"Bx": ""}}}
```

Contexte de `rapport_parc` — le seul qui ne demande aucun rôle, parce qu'il ne lit
rien de plus que le tableau de bord : **l'instantané que la page affiche**. Il est
construit par `contexteDeLAgent` (`shared/rapport/rapport-agent.ts`), fonction pure,
et allégé de ce qui ne sert qu'à dessiner — les distributions, et les statistiques
des populations filtrées, que les placeholders ne résolvent jamais. Enregistrer le
plan reste ADMIN, par `/v1/groupsetrapporttemplate`, et cet agent ne peut rien
enregistrer.

```json
{"plan": {"version": "1.0", "sections": []},
 "instantane": {"instantane": {"date": "…", "populations": {}},
                "indicateurs": {}, "sections": [], "croisement": null},
 "methodes": [{"kind_id": 3, "nom": "Enveloppe"}],
 "elements": [{"id": "radar_global", "type": "radar_global"}]}
```

`elements` est le tableau de bord **affiché**, celui livré avec l'application
compris : sans lui, le serveur ignorerait quels éléments un chapitre peut citer pour
un groupe qui n'a enregistré aucun `globaltemplate`.

### Outils

| Agent | Outil | Effet |
|---|---|---|
| affichage | `lire_template` | Le template affiché, résumé puis détail d'un élément |
| affichage | `lister_champs` | Entrées et indicateurs des méthodes du groupe, filtrables |
| affichage | `modifier_template(consigne)` | Appelle `display.agent.proposer` avec le modèle choisi → proposition `template` |
| page_carte | `lister_fonds(recherche?)` | Sources (fonds importés et WFS), leurs attributs, leurs règles par défaut |
| page_carte | `lire_attribut(source, attribut, cible?)` | Valeurs d'un attribut ; avec `cible`, ce que chacune écrirait |
| page_carte | `lire_regles(source?)` | Les cartes de la liste (une par règle, sous son nom), règles par défaut et leur état |
| page_carte | `modifier_regles(gestes)` | `poser` {source, attribut, cible?, nom?, nouveau_nom?…}, `retirer`, `retirer_defaut`, `retablir_defaut` → proposition `template` |
| page_carte | `lister_donnees_disponibles(recherche?, methode?)` | Entrées et indicateurs par méthode, indicateur final marqué |
| page_carte | `lire_donnees_affichees()` | La liste effective par catégorie, défauts compris, et ce que chaque méthode propose |
| page_carte | `modifier_donnees_affichees(gestes)` | `afficher`, `retirer`, `retirer_defaut`, `retablir_defaut`, `ordonner`, catégories → proposition `template` |
| page_carte | `lire_service_wfs(url?, recherche?)` | Couches d'un service, Géorisques par défaut |
| page_carte | `proposer_couches_wfs(url?, ajouts?, retraits?)` | Proposition `wfs` |
| formulaires | `lire_organisation()` | Sections, sous-sections, champs rangés ; nombre de champs non rangés |
| formulaires | `lister_champs(recherche?, non_ranges?)` | Champs saisissables du groupe, méthode, endroit où ils sont rangés |
| formulaires | `modifier_organisation(gestes)` | `partir_de_l_automatique`, `creer_section`, `creer_sous_section`, `renommer`, `supprimer`, `deplacer`, `ranger`, `retirer` → proposition `template` (`template_type: formulaires`), passée au gardien `display.organisation_formulaire` |
| mapping | `lire_colonne(colonne)` | Valeurs distinctes connues d'une colonne |
| mapping | `lister_champs`, `detail_champs(noms)` | Champs cibles, type, aide, valeurs admises |
| mapping | `proposer_mapping(colonnes, valeurs)` | Proposition `mapping`, cibles vérifiées |
| parc | `rechercher_siret(nom, code_insee?)` | Collectivité, SIREN, SIRET, établissements |
| parc | `batiments_du_siret(siret)` | Bâtiments possédés (BDNB) |
| parc | `lire_url(url, debut?)` | Lecture d'une page ou d'une API publique |
| parc | `rechercher_donnees_ouvertes(requete)` | Jeux de données de data.gouv.fr |
| parc | `rechercher_web(requete)` | Seulement si `AGENT_SEARXNG_URL` est réglé |
| parc | `interroger_geoportail(url, type?, couche?, filtre?, limite?)` | ArcGIS, Opendatasoft, WFS, GeoJSON |
| parc | `rechercher_rnb(adresse, commune)` | Bâtiments RNB d'une adresse, sans écrire |
| parc | `lister_champs`, `sites_existants(recherche?)` | Champs et sites du parc |
| parc | `proposer_batiment(batiments)` | Une proposition `batiment` par élément (50 par appel) |
| parc | `proposer_site_rnb(sites)` | Une proposition `site_rnb` par élément (20 par appel) |
| rapport | `lire_plan(section?)` | Le plan affiché : son sommaire dans l'ordre du document, ou le détail d'une section |
| rapport | `lire_parc()` | Populations, filtres en français, méthodes, éléments citables, complétude par indicateur |
| rapport | `lire_statistiques(kind_id?, indicateurs?)` | Les chiffres de l'**instantané**, jamais recalculés, sur le parc entier |
| rapport | `lire_croisement(pires?)` | Profils et distinctifs, écarts au parc, classement plafonné, contributions — **jamais la matrice** |
| rapport | `lire_batiment(id)` | Conseils et alertes d'un bâtiment, et ce qui l'a classé — **borné aux bâtiments du classement** |
| rapport | `proposer_plan(consigne)` | Appelle `display.agent_rapport.proposer` → proposition `rapport` |
| rapport | `rediger(textes)` | Remplit les sections `texte`, passe le gardien → proposition `rapport` |

**Rapport de parc : la seule lecture de base est `lire_batiment`.** Les cinq autres
lectures viennent du contexte, donc de l'instantané déjà affiché : un second calcul
de parc par tour porterait une **autre date**, et l'agent décrirait un parc que le
document ne montre pas. `lire_batiment`, lui, lit les conseils et les alertes, que le
croisement ne lit jamais (ce sont des colonnes de texte) ; sa borne n'est pas une
frontière de droits — un membre lit déjà son parc par la page des fiches — mais une
frontière de surface. Détail et écarts : document 11, § 9.

**Une règle est une carte.** Un fichier importé ou une couche WFS n'est qu'une
source : la liste de la page carte montre une carte par règle effective du groupe,
sous son `nom` (à défaut, un nom provisoire : celui du fond, suivi de la donnée
écrite quand le fond a plusieurs règles — `entrees_de_la_liste`, et sa copie
`entreesDeLaListe` côté navigateur). La donnée écrite est facultative : sans elle,
la carte affiche et colore, et « Appliquer » n'écrit rien. La clé d'une règle est
(fond, donnée), ou (fond, @nom) pour une carte qui n'écrit rien. Le sommaire à
catégories range ces noms ; l'import et la suppression des sources se font dans le
paramétrage, plus sur la page carte.

**Règles et données affichées : des gestes, pas une génération.** La génération de
template (`display.agent.proposer`) ne produit pas ces blocs : rien n'y fermerait les
noms de fonds, d'attributs, de données et de valeurs. L'assistant les règle par
**gestes nommés** — ceux de l'éditeur — que `display/operations_carto.py` applique au
template et vérifie un à un contre ce qui existe. Le type d'une donnée et
l'identifiant d'une règle sont posés par le serveur ; sans correspondances ni
représentation, ce sont celles que l'éditeur proposerait (fonctions copiées de
`regles-carto.ts`, `donnees-batiments.ts` et `correspondance-valeurs.ts`). Un geste
refusé l'est avec son motif, les autres s'appliquent.

**Les valeurs par défaut ne sont jamais modifiées.** L'assistant peut, pour ce groupe
seul, retirer une règle ou une donnée par défaut, la rétablir, ou la personnaliser
(une copie dans le template du groupe). Aucun outil n'atteint l'écriture des défauts,
et un flux WFS qui porte des règles par défaut ne se retire pas par l'assistant :
son retrait les supprimerait pour tous les groupes.

Les outils de proposition prennent des **lots** : avec 4 appels par étape et 8 étapes, un
parc ne se proposerait pas bâtiment par bâtiment. 200 propositions au plus par tour ;
au-delà, l'outil dit au modèle combien n'ont pas été proposées.

### Sources externes, vérifiées le 2026-11-18

- **SIREN → bâtiments** : `GET https://api.bdnb.io/v1/bdnb/donnees/rel_batiment_groupe_proprietaire_siren_open?siren=eq.<SIREN>&limit=<n>`
  rend `batiment_groupe_id`, `bat_prop_denomination_proprietaire`,
  `code_departement_insee`, `nb_locaux_open`, `dans_majic_pm`, `is_bailleur`.
- **Détail** : `GET …/donnees/batiment_groupe_complet?batiment_groupe_id=eq.<id>`
  porte `libelle_adr_principale_ban`, `libelle_commune_insee`,
  `code_commune_insee`, `cle_interop_adr_principale_ban`,
  `usage_principal_bdnb_open`, `usage_niveau_1_txt`, `annee_construction`,
  `surface_emprise_sol`, `nb_niveau`, `l_denomination_proprietaire`. Demander ces
  colonnes par `select=` : `geom_groupe` et le reste sont volumineux. La forme
  `batiment_groupe_id=in.(a,b)` est du PostgREST standard, **non essayée** : si elle
  échoue, l'outil repasse à `eq.` pour les 10 premiers bâtiments, et `erreur_detail` le
  dit quand des fiches manquent.
- **La propriété est connue au SIREN**, pas au SIRET : l'outil prend les neuf
  premiers chiffres et le dit dans son résultat. Une commune peut posséder des
  bâtiments hors de son département.
- **Annuaire** : `GET https://recherche-entreprises.api.gouv.fr/search?q=<nom>&est_collectivite_territoriale=true&per_page=5&limite_matching_etablissements=<n>`
  rend `results[].siren`, `nom_complet`, `nombre_etablissements`, `siege` et
  `matching_etablissements[]` (`siret`, `adresse`, `libelle_commune`, `commune`,
  `latitude`, `longitude`, `liste_enseignes`, `liste_uai`, `activite_principale`,
  `etat_administratif`). **Ne pas transmettre `complements.collectivite_territoriale.elus`** :
  noms de personnes, sans utilité ici. `code_insee` ne filtre pas côté service : il range
  d'abord la collectivité dont le siège est dans cette commune (`commune_concordante`).
- **RNB** : la recherche par adresse est paginée (`next`, une URL portant un `cursor`).
  `sources.rnb_batiments` suit les pages, 20 au plus et sur le même hôte. Une page en
  échec ou un dépassement fait échouer la recherche : une liste partielle se lirait
  comme complète, et le site perdrait des bâtiments sans que rien ne le signale.
- **Non vérifiés depuis le poste de développement** (résolution DNS impossible) :
  `https://www.data.gouv.fr/api/1/datasets/?q=…&page_size=…`.
- **Géoportails, non essayés sur un service réel** : ArcGIS REST (`?f=json`, puis
  `<couche>/query` avec `where`, `outFields`, `outSR`, `resultRecordCount`, et
  `returnCountOnly` pour le total), Opendatasoft (`/api/explore/v2.1/catalog/datasets`,
  puis `/<jeu>/records` avec `limit` et `where`), WFS (`GetCapabilities`, puis `GetFeature`
  en 2.0.0 et, à défaut, en 1.1.0 ; filtre en `CQL_FILTER`, ou `FILTER` s'il commence par
  `<`). Écrits d'après la documentation de ces produits, ils tolèrent les formes
  imprévues : une réponse inexploitable est rendue comme `REPONSE_ILLISIBLE`.
- **Pas de moteur de recherche généraliste par défaut** : aucun n'est utilisable
  sans clé de façon fiable (`html.duckduckgo.com` a coupé la connexion). Une
  instance SearXNG peut être branchée par `AGENT_SEARXNG_URL`.

### Écrire une proposition

- Une proposition est réexaminée par les fonctions qui l'ont jugée à sa création
  (`parc.examiner_batiment`, `parc.examiner_site`). Ce qu'elle affirme (`existe`, `refus`,
  `apercu_rnb`) n'est pas lu.
- `WriteGuard.valider` refuse les colonnes techniques (`id`, `batid`, `groupids`) :
  `Bats.add_line` lirait dans `id` l'ordre de réécrire cette ligne. `verifier_champs`
  (`parc.py`) refuse en plus une valeur composée, trop longue, ou un champ présent deux
  fois.
- Les trois identifiants sont **toujours** posés : `Bats.add_line` met à jour toutes
  les lignes qui correspondent aux identifiants fournis, donc un `Id Site` seul
  réécrirait tout le site. `id_section` absent vaut `id_batiment`.
- Site RNB : refusé si l'`Id Site` existe déjà. Une ligne par bâtiment RNB
  (`Id Batiment` = `Id Section` = `rnb_id`, coordonnées du point si les colonnes
  existent). Aucun bâtiment trouvé : une ligne de site (`Id Batiment` = `Id Section` =
  `Id Site`), et le résultat le signale. Une panne RNB n'est pas « aucun bâtiment » :
  `statut` `erreur`, rien n'est créé. L'adresse et la commune sont écrites si le parc
  porte ces colonnes.
- Chaque proposition a sa transaction : un site interrompu est annulé en entier, sans quoi
  il ne pourrait plus être refait, puisqu'il « existerait déjà ».
- Provenance : `prov.entree(prov.ORIGINE_IMPORT, source="agent_import",
  voie=prov.VOIE_INTERPRETATION, libelle_source=<sources>, citation=<qui a validé>)`.
- `auto_calculate=False` ; les identifiants créés sont rendus pour que la page
  relance le calcul comme après un import.

---

## 6. Lecture d'URL (`agents/web.py`)

Le serveur va chercher ce que le modèle lui demande : c'est une porte vers le réseau
interne si elle n'est pas gardée.

- `http` et `https` seuls, ports 80 et 443, pas d'identifiants dans l'URL. L'URL est
  analysée puis **reconstruite** : ce qui part est ce qui a été vérifié.
- L'hôte est résolu et **toutes** ses adresses doivent être publiques : ni privée,
  ni boucle locale, ni lien local (métadonnées cloud), ni multicast, ni réservée. Une IPv4
  portée par une IPv6 est jugée sur l'IPv4. Les formes numériques non canoniques
  (`2130706433`, `0x7f.1`, `127.1`), les noms sans point et les suffixes internes
  (`.local`, `.internal`, `.svc`…) sont refusés sans résolution.
- Redirections suivies à la main (4 au plus), chacune revérifiée.
- `stream=True` ; l'adresse réellement connectée est relue avant de lire le corps. **Si
  elle ne peut pas l'être, la lecture est refusée** (`ADRESSE_NON_VERIFIABLE`).
- `GET` seul, sans cookie ni jeton. `User-Agent` générique : **jamais l'adresse
  d'un utilisateur**. Ni proxy ni `.netrc` (`trust_env` à faux) : un proxy sortant
  n'est donc pas pris en charge, son adresse fausserait le contrôle de la connexion.
- 2 Mo lus au plus : au-delà, une page HTML est gardée jusqu'au plafond et signalée
  (`source_tronquee`), tout autre document est refusé (`TROP_VOLUMINEUX`). Délais de 5 s
  et 20 s, 45 s au total pour le corps. Types texte, HTML, JSON, XML, GeoJSON, CSV.
- HTML ramené à du texte et une liste de liens (`html.parser`, sans dépendance). Les
  scripts et les éléments masqués sont écartés : ils parleraient au modèle à l'insu du
  lecteur.
- Le journal retient l'hôte et le statut, jamais le chemin ni le contenu.
- `AGENT_WEB_ENABLED` à faux coupe tout accès sortant de ces outils, hôtes connus compris
  (annuaire, BDNB, data.gouv.fr, SearXNG, RNB).

Erreurs : `URL_REFUSEE` (et `TROP_DE_REDIRECTIONS`, `ADRESSE_NON_VERIFIABLE`),
`WEB_DESACTIVE`, `RESEAU`, `DELAI_DEPASSE`, `TYPE_ILLISIBLE`, `TROP_VOLUMINEUX`,
`REPONSE_ILLISIBLE`, `SERVICE_<statut>`.

**Limite connue.** L'adresse connectée se lit une fois la requête émise. Si le DNS change
entre notre résolution et celle de `requests`, un `GET` sans cookie ni jeton a pu atteindre
une adresse interne ; rien de sa réponse n'est lu. Fermer cet écart demanderait de se
connecter à l'adresse vérifiée, donc une couche de transport propre.

---

## 7. Clé personnelle

**Le serveur ne conserve aucune clé.** Elle vit dans le navigateur, et n'existe côté
serveur qu'en mémoire, le temps de la requête qui l'apporte.

- **Navigateur** (`shared/albert/albert-cle.ts`) : `localStorage`, sous
  `pyabcd.albert.cle.<sub>`, donc par compte : sur un poste partagé, le suivant ne
  dépense pas le budget du précédent. Elle y reste après la déconnexion, en clair, et
  tout script exécuté sur la page peut la lire : « Mes paramètres » invite à la retirer
  d'un poste partagé. Si le navigateur refuse de stocker, elle vaut pour la page.
- **Envoi** : `cleAlbertInterceptor` ajoute `X-Albert-Key` aux seules requêtes vers
  `/v1/albert*`, `/v1/agent*` et `/v1/enrichment*` du serveur de l'application, et aux
  `/v1/async/dispatch*` qui visent ces chemins. **Un nouvel endpoint d'IA doit porter
  un de ces préfixes**, sans quoi il retombe sur la clé de l'application.
- **Réception** (`pyabcd/cle_albert.py`) : `CleAlbertMiddleware`, juste après celui
  de CORS, retire l'en-tête de la requête et place la clé dans une variable de contexte,
  effacée à la fin. Une clé mal formée est refusée là (`400 ALBERT_INVALID_KEY`), sans
  être recopiée. `x-albert-key` figure dans `CORS_ALLOW_HEADERS`.
- **Emploi** : `albert/cles.py` expose `client_pour(email, **kwargs)` : **tout** appel à
  Albert fait au nom d'un utilisateur passe par lui. La variable de contexte ne suit
  pas dans un autre fil : depuis un fil parallèle, on demande `client.jumeau()`, qui
  reprend la clé déjà résolue.
- **Tâches de fond** : `/v1/async/dispatch` et `dispatch_file` passent la clé à leur fil,
  en mémoire, comme le jeton de connexion ; il la rejoint à son appel en boucle locale.
  Elle ne figure ni dans `async_user_tasks`, ni dans les fichiers temporaires. Ces deux
  endpoints refusent un chemin sans `/` de tête (`400 INVALID_PATH`) : collé à l'adresse
  locale, `@hote/` enverrait le jeton et la clé vers un autre serveur.
- **Sans clé jointe**, c'est celle de l'application. **Une clé jointe et refusée** fait
  échouer l'appel, sans repli : dépenser le budget commun à l'insu de l'utilisateur
  serait pire qu'une erreur claire. La réponse est `400 ALBERT_INVALID_KEY`, et non 401,
  que le front prendrait pour une session expirée et rejouerait. Le message renvoie à
  « Mes paramètres ».
- Le catalogue des modèles dépend de la clé : son cache, en mémoire, est **par clé**, et
  ne connaît d'elle qu'une empreinte.
- **Vérification** : outre `CLE_REFUSEE` (`motif` : `ALBERT_INVALID_KEY`,
  `ALBERT_ACCOUNT_EXPIRED` ou `AUCUN_MODELE`), `400 CLE_INVALIDE` quand aucune clé
  n'accompagne la requête et `502 ALBERT_INJOIGNABLE` quand Albert n'a pas pu répondre.
  Le `POST` ne passe pas par `BackendRequestManager`, qui pourrait le rejouer.
- La migration `0030` supprime la table `albert_cle_utilisateur`, créée par la `0029`
  quand la clé était encore conservée côté serveur.

---

## 8. Interface

- `frontend/src/app/shared/agent-panel/` : panneau et service.
- Le panneau ne connaît pas la page : il reçoit `page`, `groupId` et une fonction
  `fournirContexte(agentId)`, et émet `proposition` pour ce que l'hôte applique.
- Une conversation par couple (agent, groupe), conservée en mémoire le temps de la
  session. Modèle retenu par agent dans `localStorage`.
- Hôtes : paramétrage du groupe, import de bâtiments, analyse de parc (page
  « Statistiques du parc — v2 », qui porte le rapport).
- La clé personnelle se règle dans **Mes paramètres** (`/app/settings`).
- `shared/albert/` réunit ce que partagent toutes les fonctions d'IA : traduction des
  codes d'erreur, résumé de la consommation, annonce d'une indisponibilité avant le clic.
- Un appel qui écrit, facture ou consomme une session passe `noRetry` à
  `BackendRequestManager` : le rejouer ferait le travail deux fois, ou masquerait la
  vraie erreur.

---

## 9. Relecture des autres usages de l'IA

Corrigé lors de la mise en place des agents :

- **Écriture des valeurs extraites d'un document.** Le bâtiment est retrouvé sur son
  triplet exact, et non par sous-chaîne. Un champ absent du parc ou refusé n'interrompt
  plus les suivants, et le calcul est relancé. Remplacer une valeur déjà renseignée
  demande une confirmation.
- **Changement de parc** : les résultats d'extraction sont oubliés, et le sélecteur est
  bloqué pendant un traitement.
- **Droits** : l'explication des erreurs de calcul est ouverte au CONTRIBUTEUR, à qui le
  formulaire la propose ; l'enrichissement et le banc d'essai, réservés au GESTIONNAIRE,
  ne lui sont plus montrés.
- **Découverte RNB** : un site déjà découpé est ignoré, ce qui rend le parcours rejouable,
  et toutes les pages de résultats sont lues.
- **Relance de l'enrichissement** : le rapport ne promet plus de reprendre où le parcours
  s'est arrêté. Une relance repart du premier bâtiment et sollicite de nouveau Albert.
- **Transparence** : erreurs traduites, indisponibilité annoncée avant le clic, envoi des
  données à Albert expliqué, coût de l'import affiché, fichier refusé signalé.

Reste à décider ou à faire :

- Les « propositions » du rapport d'enrichissement ne débouchent sur aucune action.
- L'import de documents mériterait sa propre page en trois étapes (déposer, relire,
  écrire) ; il vit encore dans « Collecte via API ».
- La relecture manque de raccourcis : filtre « à décider », tout cocher, annulation d'un
  traitement long, reprise du rapport après avoir quitté la page.
- Le banc d'essai relève plutôt de l'administration.
- Le vocabulaire reste à harmoniser : « Fiable » désigne un accord entre modèles, pas une
  vérité.
- Le mappage du Bilan thermique reste un bouton de sa page, hors du panneau d'agents.
