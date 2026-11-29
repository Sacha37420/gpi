# Transcription de PDF — le document sort de la machine

`pdf_status`, `pdf_transcribe`, `pdf_describe`, `pdf_read`,
`pdf_transcription_write`, `pdf_scratch_list`, `pdf_scratch_purge`.

Cette famille tient des deux mondes : elle **calcule dans un temporaire à elle**
comme l'analyse, et elle **sort vers un service tiers** comme le navigateur.
D'où deux gestes validés là où l'analyse n'en a qu'un.

> **`pdf_transcribe` est le seul outil de la passerelle qui fasse quitter la
> machine à un document de l'utilisateur.** Annonce-le avant d'appeler, et dis
> pourquoi. La fenêtre montre le fichier, sa taille, son empreinte, le service
> visé et le fait que la facturation est à la page. Elle n'est jamais
> mémorisable : chaque document qui sort est une décision à part.

**Commence par `pdf_status`.** Il répond même désactivé et même sans clé — et
c'est justement quand la clé manque qu'il sert : il dit alors exactement ce que
l'utilisateur doit faire. **La clé ne peut pas venir de toi.** Aucun outil
`pdf_*` n'a de paramètre par lequel elle pourrait entrer, et ce n'est pas une
consigne : `guarded()` recopie les paramètres de chaque appel dans le journal
d'audit, une clé passée par là y resterait en clair. Elle vient de
`MISTRAL_API_KEY`, de la fenêtre de saisie qu'ouvre `pdf_set_key`, ou de
`aiw set-mistral-key` — tous trois hors de ta portée.

**`pdf_set_key` est la seule chose que tu peux faire pour débloquer la
situation**, et elle ne te donne rien : l'outil n'a aucun paramètre, il ouvre une
fenêtre sur la machine de l'utilisateur, celui-ci y colle sa clé, et la réponse
ne contient ni la valeur, ni un fragment. Ne demande jamais sa clé à
l'utilisateur dans la conversation : elle y resterait, et le journal d'audit
avec.

Quand elle manque, `pdf_status` affiche la marche à suivre dans
`credential.setup_steps` — quatre lignes, à montrer telles quelles.

**Cette famille ne lit pas le PDF localement**, elle le transmet — **aucune
bibliothèque PDF n'est importée dans `aiw/pdf/`**, et un test échoue si l'une y
apparaît. La nuance compte depuis qu'existe la famille `pdfdoc_*`, qui en
installe une : ce qui reste vrai, c'est que **ce paquet-ci** n'en importe
aucune, pas que la machine en soit dépourvue. Trois conséquences à dire plutôt
qu'à laisser découvrir :

- le **nombre de pages n'est pas connu avant l'appel**, et la facturation est à
  la page ;
- un document qui **porte déjà sa couche texte** est transcrit — et facturé —
  comme un scan. S'il sort d'un traitement de texte, signale-le : l'utilisateur
  n'a peut-être pas besoin de cet outil ;
- au-delà de `pdf.max_source_bytes`, c'est un refus : la route par la Files API
  du service n'est pas implémentée. Transcris une partie des pages, ou
  signale-le.

**Cite toujours la confiance avec le texte.** Chaque page revient avec un score
moyen et un score minimal. C'est le **minimum** qui compte : une moyenne de 0,97
avec un minimum de 0,41 décrit un document dont une page est à relire, et la
moyenne seule ne le montrerait pas. Un OCR qui décroche ne produit pas du
charabia — il produit du texte fluide, crédible et faux, que rien dans le texte
lui-même ne signale. Si aucun score n'accompagne la transcription, dis-le : elle
reste lisible, mais rien ne dit ce qu'elle vaut, et elle ne se présente alors pas
comme vérifiée.

**Le cache n'est pas purgé après l'export**, contrairement à celui de l'analyse :
la transcription a coûté de l'argent, la relire ne doit pas la repayer.
`pdf_read` la relit gratuitement, autant de fois qu'il le faut. Un document déjà
transcrit est **refusé en te donnant son `run_id`** plutôt que refacturé — ne
passe `force=True` que si l'utilisateur le demande explicitement. Ne purge pas
davantage pour faire de la place sans qu'il l'ait demandé : la retention s'en
charge seule.

`pdf_read` est **paginé par le nombre de caractères**, pas par les pages : une
page de tableau et une page de titre ne pèsent pas la même chose. Quand
`next_page` n'est pas `null`, il reste du document. Les index de page commencent
à **0**, côté service comme côté passerelle.
