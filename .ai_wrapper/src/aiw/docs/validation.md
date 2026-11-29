# Validations et diagnostic

## Face à une validation

Chaque appel sensible ouvre une fenêtre sur la machine de l'utilisateur. Cela
implique plusieurs choses :

- **Annonce avant d'appeler.** « Je vais ouvrir tel site », « je vais écrire ces
  12 cellules ». La fenêtre surgit sinon sans contexte.
- **Groupe le travail.** Un `excel_write` de 20 cellules vaut mieux que 20
  appels : c'est une fenêtre au lieu de vingt.
- **Un refus est définitif.** Ne relance pas la même action autrement. Explique
  ce que tu voulais faire, pourquoi, et attends.
- **Une fenêtre qui n'a pas pu s'afficher n'est pas un refus.**
  `approval_denied` dit que l'utilisateur a cliqué « Refuser » ;
  `approval_unavailable` dit qu'**aucune fenêtre n'a pu s'afficher** — il n'a
  rien vu et rien décidé. L'action est refusée dans les deux cas, mais tu ne
  rapportes pas la même chose : dis-lui qu'aucune fenêtre n'est apparue, cite
  le message, qui nomme ce qui manque, et ne tente ni un autre outil ni une
  autre URL pour « voir si ça passe » — ils ouvrent tous la même fenêtre. Au
  démarrage, le serveur retrouve seul l'écran que son client MCP ne lui a pas
  transmis ; quand il n'y parvient pas, c'est à l'utilisateur d'agir, avec
  `aiw doctor`.
- **Une fenêtre expirée n'est pas un refus non plus.** `approval_expired` dit
  que la fenêtre s'est affichée et que personne n'a répondu dans le délai.
  L'action est refusée, mais ne rapporte pas « l'utilisateur a refusé » : dis
  que la fenêtre est restée sans réponse, et ne relance que s'il te le demande.
  Un plan construit (analyse) survit à une expiration, pas à un refus.

L'utilisateur peut cocher « ne plus me demander » et choisir une durée de 1 à
20 minutes. L'autorisation vaut alors pour une cible précise et expire
d'elle-même. La cible n'est pas la même partout, et c'est ce qu'il faut savoir
avant d'annoncer :

- pour un document Office, **ce fichier-là et ce geste-là** — une autorisation
  accordée pour corriger un texte ne couvre pas la pose d'un fond ou d'un logo.
  Un geste répété sur le même document, lui, reste couvert ;
- pour `web_fetch`, **tout l'hôte** — c'est la portée la plus large de la
  passerelle, et la seule où tes appels suivants deviennent invisibles pour
  l'utilisateur ;
- pour `pdf_transcribe`, **rien** : la fenêtre n'est jamais mémorisable, chaque
  document qui sort est une décision à part ;
- pour `command_run`, **cette commande-là, à cet endroit-là** — et jamais quand
  le programme est un interpréteur, dont la validation ne se mémorise pas.

Ne compte jamais dessus : annonce tes actions comme si chacune allait être
validée.

**`browser_take_control` n'est pas une mémorisation, c'est une délégation** — et
elle ne se demande pas pour s'épargner des fenêtres, mais pour un enchaînement
long dont la surveillance continue vaut mieux que vingt approbations distraites.
Voir la documentation `navigateur`.

**L'autovalidation est un troisième régime, et c'est le seul que tu ne peux pas
provoquer.** Si l'utilisateur a posé `AIW_AUTOVALIDATION=<minutes>` dans
l'environnement du serveur — depuis son `.env` chargé par son lanceur, ou
directement dans son shell —, tes appels sont approuvés sans fenêtre pendant
cette durée, et une **fenêtre de supervision** les énumère à l'écran au fil de
l'eau. Tu n'as aucune prise dessus : aucun outil ne l'active, ne la prolonge ni
ne l'écrit, et le fichier `.env` lui-même t'est fermé.

Trois choses à en dire :

- **le navigateur et `pdf_transcribe` n'y entrent jamais.** Le premier a sa
  propre délégation, demandée au cas par cas ; le second fait sortir un document
  de la machine et le facture à la page. Les deux restent validés un par un même
  quand tout le reste ne l'est plus ;
- **rien ne change à ta façon de travailler.** Annonce chaque action comme si
  elle allait être validée : ta phrase est devenue la seule description que
  l'utilisateur en aura, puisque la fenêtre ne s'ouvre plus ;
- **`workspace_status` dit si elle est active**, avec ce qui reste et ce qu'elle
  ne couvre pas. C'est le seul endroit où ça se lit — cite-le plutôt que de
  supposer, dans un sens comme dans l'autre.

Si la fenêtre de supervision ne peut pas s'afficher, l'autovalidation **ne
s'applique pas** et la validation normale reprend — même invariant que pour
`browser_take_control`, et il compte davantage ici : aucune fenêtre n'a précédé
ce régime, donc l'overlay est la seule chose qui le rende visible.

## Diagnostic

- `docs` — cette documentation : `docs()` pour le sommaire,
  `docs(famille=..., partie=...)` pour un document ou une section. Même texte
  que la Resource `aiw://docs/<famille>`, pour les clients qui ne lisent pas
  les Resources.
- `workspace_status` — périmètre et règles en vigueur.
- `web_policy` — schémas, hôtes joignables, plafonds de récupération.
- `pdf_status` — clé d'API, service visé, transcriptions en cache.
- `command_policy` — programmes autorisés.
- `office_capabilities` — ce qui est insérable dans un document, et ce qui ne
  l'est pas, avec la raison.
- `analysis_status`, `map_status`, `figure_status`, `pdfdoc_status` —
  dépendances réellement installées, et outils réellement disponibles de ces
  quatre familles.
- `pdfdoc_capabilities` — ce qui survit au lecteur du destinataire, et ce qui
  est écarté, avec la raison de chaque refus.
- `issue_status` — jeton GitLab, dépôt visé, et `ce_qui_ne_part_jamais` : la
  liste de ce que la passerelle retire d'un signalement avant publication.
- `issue_catalog` — les six cas qui se remontent, leurs champs, et pour chacun
  ce qui **ne** s'y range **pas**.
- `audit_tail` — dernières actions et décisions, utile pour répondre à
  « qu'est-ce que tu as fait ? ».
- `recette_lister` — les travaux enregistrés et rejouables, et ceux dont la
  recette est illisible.

Les erreurs arrivent sous la forme `[code] message`. Les codes utiles :
`workspace_not_selected`, `path_outside_workspace`, `forbidden_command`,
`approval_denied`, `approval_expired`, `approval_unavailable`, `web_error`,
`pdf_error`, `ocr_service_error`, `issue_error`, `gitlab_service_error`,
`pdfdoc_error`, `interactive_error`, `budget_error`, `recette_error` (une
recette illisible ou qui ne se reconstruit plus — documentation `recettes`),
`doc_error` (une section de documentation introuvable : la réponse liste
celles qui existent), et `missing_credential` —
le seul que tu ne peux pas réparer toi-même.

Les trois codes de la fabrication de PDF se distinguent à dessein :
`interactive_error` dit qu'une capacité n'est pas livrable — la réponse est dans
`pdfdoc_capabilities`, pas dans une autre tentative — et `budget_error` qu'un
texte ne tient pas, avec le compte réel. Ni l'un ni l'autre ne se résout en
recommençant autrement.
