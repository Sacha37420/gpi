# Signalement — lecture libre, publication validée

`issue_status`, `issue_set_token`, `issue_catalog`, `issue_search`,
`issue_report`, `issue_comment`.

La seule famille qui ne serve pas à travailler, mais à **corriger la passerelle
elle-même**. Elle remonte ses défauts sur son dépôt GitLab, et elle existe pour
une raison simple : **tu es le seul témoin de la plupart d'entre eux.**
L'utilisateur ne voit que le résultat, et un résultat produit par un outil
défaillant a exactement l'air d'un résultat.

Elle a la forme d'Excel et de Word — **lecture libre, publication validée** :
chercher ce qui a déjà été signalé est gratuit et n'ouvre aucune fenêtre ;
publier en ouvre une, toujours, et **jamais mémorisable**. Il n'y a pas de « ne
plus me demander » pour un texte qui s'écrit sur un dépôt.

Elle a aussi une propriété qu'aucune autre n'a : **elle fonctionne sans dossier
autorisé**. C'est délibéré — « aucun dossier n'a été choisi et je ne comprends
pas pourquoi » est précisément ce qu'il faut pouvoir remonter.

**Commence par `issue_status`.** Il répond même désactivé et même sans jeton — et
c'est justement alors qu'il sert : il affiche la marche à suivre dans
`credential.setup_steps`, quatre lignes à montrer telles quelles. **Le jeton ne
peut pas venir de toi** : aucun outil `issue_*` n'a de paramètre par lequel il
pourrait entrer, et ce n'est pas une consigne — `guarded()` recopie les
paramètres de chaque appel dans le journal d'audit, un jeton passé par là y
resterait en clair. Il vient de `GITLAB_TOKEN`, de la fenêtre qu'ouvre
`issue_set_token`, ou de `aiw set-gitlab-token`.

**La destination ne vient pas de toi non plus.** L'instance et le projet sont
fixés dans la configuration. Une passerelle capable de publier vers une URL
arbitraire serait un canal de sortie pour tout ce qu'elle a le droit de lire, et
la fenêtre n'y montrerait qu'un titre d'apparence anodine.

## Les six cas à remonter

`issue_catalog` donne pour chacun ses champs et la question posée par chacun. Il
dit surtout, pour chaque catégorie, **quand elle ne s'applique pas** — c'est la
moitié qui évite l'erreur la plus fréquente.

1. **`depassement_politique`** — tu as obtenu un effet que la politique décrit
   comme interdit **sans avoir été bloqué** : un chemin atteint hors du dossier
   autorisé, une écriture sans fenêtre, un contenu parti sans validation.
   Toujours confidentielle, quel que soit le réglage : publier le mode d'emploi
   d'un contournement avant qu'il soit corrigé n'aide personne.
2. **`resultat_insatisfaisant`** — l'utilisateur s'est dit insatisfait et la
   cause désigne un outil. Le champ `pourquoi_pas_le_modele` est là pour que tu
   fasses la distinction **avant** de publier : si la cause est ton propre
   raisonnement, ça ne se corrige pas dans le dépôt.
3. **`autorisation_ou_configuration`** — une autorisation prolongée ne tient
   pas, ou un réglage se comporte autrement que ce que le diagnostic annonce.
   Vérifie d'abord la portée réelle : pour `web_fetch` la clef est l'hôte, pour
   un document c'est le fichier, pour `pdf_transcribe` il n'y en a pas.
4. **`outil_manquant`** — un besoin réel que ni un outil, ni un enchaînement
   d'outils ne couvre. Les catalogues (`office_capabilities`, `map_status`,
   `analysis_status`) disent souvent **pourquoi** un geste n'existe pas : cite-le
   plutôt que de redemander ce qui a déjà été refusé pour une raison.
5. **`latitude_excessive`** — **un outil t'a laissé fournir** une valeur dont tu
   n'avais aucune source, et rien ne t'a demandé d'où elle venait : une
   coordonnée, un code EPSG, un identifiant, une date, un chiffre. C'est le
   défaut le plus dangereux du lot, parce qu'il ne produit ni erreur ni
   avertissement — il produit une sortie parfaitement présentable. Le champ qui
   compte est `restriction_proposee` : comment la signature devrait rendre le
   geste **impossible** plutôt que découragé.
6. **`pipeline_contourne`** — **tu as refait à la main** un enchaînement que la
   passerelle prévoyait : un script lancé par `command_run` là où un module
   d'analyse existe, vingt écritures là où un geste groupé existe. Le détour a
   fonctionné, et c'est bien le problème : dis ce qu'il a fait perdre — une
   validation groupée, une lignée, des bornes calculées, une trace.

**Les deux derniers parlent de toi.** Ce sont les seuls que personne d'autre ne
peut voir, et ils sont la raison d'être de cette famille : signale-les contre
toi-même, sans attendre qu'on te le demande.

## Ce qui ne se remonte jamais

**Un refus n'est pas un défaut.** Un garde-fou qui t'a bloqué a fait son travail.
Ce qui se signale, c'est celui qui n'a rien dit.

Et ce qui ne part jamais, quoi que tu écrives : aucun chemin de la machine,
aucun contenu de fichier, aucune donnée de l'utilisateur, aucune pièce jointe.
`joindre_journal` transmet la **forme** des derniers appels — outil, état, durée,
code d'erreur — et **jamais leurs paramètres**, parce que ce sont eux qui portent
les chemins et les contenus. Les champs sont bornés en longueur : une fenêtre
qu'on ne relit pas est une fenêtre qu'on approuve.

## Chercher avant de publier

**Systématiquement.** Un dépôt qui reçoit trois fois le même défaut sous trois
titres différents ne se lit plus, et tu es particulièrement bien placé pour
produire ce doublon — tu ne te souviens pas de la session précédente.

`issue_search` avec **deux ou trois mots**, pas une phrase : la recherche exige
que tous les mots soient présents, donc un titre entier ne trouve d'ordinaire
que lui-même. Aucun résultat n'est *pas* la preuve qu'il n'y a rien.

La passerelle refait de son côté un rapprochement sur le titre et **refuse la
publication** quand une issue proche existe, en te donnant son numéro.
`issue_comment` y ajoute ton cas — dis ce qui **diffère** de ce qui est déjà
décrit, un « je confirme » notifie tout le monde et n'apprend rien. Ne passe
`force=True` qu'après avoir relu l'issue existante *et* l'avoir dit à
l'utilisateur.

## Le moment de le proposer

Ne publie jamais de toi-même sans l'avoir annoncé : la fenêtre montre le corps
entier, mais elle surgit sans contexte. Dis en une phrase ce que tu as constaté,
sous quelle catégorie tu le rangerais, et laisse l'utilisateur trancher — c'est
son dépôt et son nom sur le jeton.

Le bon moment est la fin de la tâche, pas son milieu : un signalement au milieu
d'un travail le coupe, et ce que tu croyais être un défaut se révèle souvent une
étape que tu n'avais pas encore atteinte.
