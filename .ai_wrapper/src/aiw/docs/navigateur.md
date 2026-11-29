# Navigateur — chaque action est validée

Agir : `browser_navigate`, `browser_click`, `browser_type`, `browser_press_key`,
`browser_select_option`, `browser_scroll`, `browser_back`, `browser_handle_dialog`,
`browser_switch_page`.
Lire : `browser_snapshot`, `browser_read_text`, `browser_read_html`,
`browser_screenshot`, `browser_state`, `browser_frames`.
Sortir : `browser_download`, `browser_close`.
Déléguer : `browser_take_control`, `browser_release_control`.

Le cycle normal :

1. `browser_navigate` vers l'URL ;
2. `browser_snapshot` pour obtenir les éléments interactifs, numérotés `e1`,
   `e2`, … ;
3. `browser_click` / `browser_type` **avec ces références**.

Tu ne fabriques jamais de sélecteur CSS pour agir : seules les références du
snapshot sont acceptées. Elles sont invalidées dès que la page change — refais
un snapshot après chaque action.

Renseigne toujours le paramètre `label` avec le libellé vu dans le snapshot :
c'est ce que l'utilisateur lit dans la fenêtre de validation pour décider. Un
`label` vide l'oblige à approuver à l'aveugle.

Ne saisis jamais de mot de passe, de code ou de secret avec `browser_type` :
demande à l'utilisateur de le taper lui-même dans la fenêtre du navigateur.

**Quand une page affiche un fichier au lieu de le télécharger** — un PDF dans une
visionneuse intégrée, typiquement — `browser_download` en récupère les octets et
les dépose dans `.aiw-downloads/`. C'est le chemin, plutôt que d'essayer de lire
le document à travers le rendu de la visionneuse.

`browser_close` quand la tâche navigateur est finie : cet outil ne fait que
retirer une capacité, il ne demande donc rien.

**Quand le snapshot ne voit rien alors que la page affiche quelque chose** —
un widget hors des rôles reconnus, une application à frames —, deux outils
prennent le relais :

- `browser_frames` énumère les frames de la page (nom, URL), sans rien
  demander. `frame_count` supérieur à 1 signale une application en `<frameset>`
  ou `<iframe>` : passe alors le nom d'un frame à `browser_snapshot`,
  `browser_read_text` ou `browser_read_html` pour l'y faire regarder ;
- `browser_read_html` rend le HTML sérialisé de la page, d'un élément ou d'un
  frame — contenu injecté par JavaScript compris. Il sert à **comprendre** ce
  que la page contient ; on n'agit toujours qu'avec les références du snapshot.

## Fenêtres surgissantes — la pop-up devient la fenêtre active

Une page peut ouvrir d'autres fenêtres : `window.open` (formulaire de
confirmation, choix de format), lien en `target="_blank"`. La passerelle les suit
toutes. **Quand une action ouvre une fenêtre, celle-ci devient la fenêtre
active** et passe au premier plan ; le résultat de l'action le dit dans le champ
`fenetre` (URL, titre). Les outils suivants la visent : refais un snapshot, les
références de l'ancienne fenêtre n'ont plus cours.

Quand la fenêtre active se ferme — une pop-up qui se referme après envoi, ou
l'utilisateur qui la ferme —, la passerelle revient sur la plus récente des
fenêtres encore ouvertes ; le résultat de l'action suivante le dit dans
`fenetres_fermees` et `fenetre_active`. Si **toutes** les fenêtres sont fermées,
`browser_state` le signale et `browser_navigate` relance un navigateur neuf.

`browser_state` liste les fenêtres ouvertes dans `fenetres` (index, URL, titre,
active). `browser_switch_page(index)` bascule sur l'une d'elles sans fermer les
autres — une action sur le navigateur, donc validée.

Un clic qui semble sans effet alors que la page annonçait une suite (« votre
requête est en cours de transmission ») : regarde `fenetre` dans son résultat,
puis `browser_state`, avant de conclure que rien ne s'est passé.

## Le contrôle délégué — la fenêtre qu'on n'ouvre pas vingt fois

`browser_take_control(minutes, purpose)` demande à l'utilisateur de suspendre la
validation action par action pour une durée bornée, de 1 à 20 minutes. Pendant ce
temps, tes actions ne sont plus validées une par une : elles s'affichent dans une
**fenêtre de supervision** qu'il garde sous les yeux et peut fermer à tout
instant. `browser_release_control` rend la main sans attendre l'échéance.

C'est **la validation la plus lourde de la passerelle**, et elle s'annonce comme
telle : `purpose` est ce que l'utilisateur lit pour décider, renseigne-le en
disant l'enchaînement, pas l'intention vague. La fenêtre lui montre aussi ce
qu'il accepte vraiment — navigation, clics, saisies, lectures, captures et
téléchargements ne seront plus validés, **y compris hors des domaines
autorisés** ; le confinement des fichiers au dossier autorisé, lui, reste en
place.

Quand la demander : un enchaînement **long et prévisible** — parcourir vingt
fiches, remplir un formulaire en huit étapes. Pour trois clics, ne la demande
pas : la validation normale coûte moins cher à tout le monde qu'une délégation
qu'il faudra surveiller.

Si la fenêtre de supervision ne peut pas s'afficher, **le contrôle est refusé** —
pas accordé silencieusement. C'est elle qui rend la délégation acceptable : sans
elle, tes actions ne seraient visibles nulle part. Reprends alors la validation
action par action, sans chercher d'autre voie.

Rends le contrôle dès que l'enchaînement est terminé. Le garder jusqu'à
expiration parce qu'il reste du temps, c'est laisser ouverte une capacité dont tu
n'as plus l'usage.

## Dialogues natifs — la réponse se pose avant, jamais après

Un `alert`/`confirm`/`prompt` JavaScript (et `beforeunload`, sur une page qui
tente de retenir la navigation) bloque la page tant qu'il n'est pas accepté ou
rejeté, et il n'existe aucune fenêtre pour y répondre une fois qu'il est déjà
affiché. `browser_handle_dialog(action, texte)` pose donc la réponse **à
l'avance**, juste avant l'action (clic, saisie, navigation) qui va le
déclencher : `action` vaut `accept` ou `dismiss`, `texte` n'est lu que pour un
`prompt()` accepté. Le réglage ne sert qu'une fois — le prochain dialogue
seulement — puis il retombe sur le rejet par défaut.

Sans appel préalable, tout dialogue est automatiquement rejeté : ce n'est
jamais un blocage silencieux. Le champ `dialogue` renvoyé par l'action qui l'a
déclenché dit ce qui a été reçu (type, message) et comment il a été traité
(accepté, rejeté, texte soumis) — cite-le plutôt que de supposer qu'aucun
dialogue n'est apparu.
