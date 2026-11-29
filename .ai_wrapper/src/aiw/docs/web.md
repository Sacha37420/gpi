# Récupération d'une URL — validée, mémorisable par hôte

`web_policy`, `web_fetch`.

La seconde porte vers le web, et elle est volontairement étroite : **`GET`
seul**, ni corps de requête, ni en-tête de ta part, ni authentification. La
raison n'est pas la simplicité — une passerelle capable de poster un contenu
arbitraire vers une URL arbitraire serait un canal de sortie pour tout ce
qu'elle a le droit de lire, et la fenêtre de validation n'y montrerait qu'une
URL d'apparence anodine.

Choisis entre les deux portes : `web_fetch` pour une page de documentation, un
fichier brut, une réponse d'API publique ; `browser_navigate` dès qu'il faut
cliquer, se connecter, ou que la page se construit en JavaScript. `web_fetch` ne
rend que ce que le serveur a envoyé, sans rendu ni exécution.

**L'autorisation peut porter sur un hôte entier**, de 1 à 20 minutes, si
l'utilisateur le choisit dans la fenêtre. Tes appels suivants vers cet hôte
passent alors sans qu'aucune fenêtre ne s'ouvre — c'est ce qui rend lisible une
documentation de vingt pages. Cela t'oblige en retour : **continue d'annoncer ce
que tu vas lire**, puisque c'est devenu la seule chose qu'il en voit.

C'est aussi pourquoi **une redirection vers un autre hôte est refusée**, en
nommant la cible : sans ce refus, un simple `302` détournerait une autorisation
devenue muette. Relance alors sur l'URL finale, elle sera présentée pour cet
hôte-là.

**Une seule tentative.** Une erreur du service est rendue telle quelle avec son
code — ne la contourne pas en relançant. Un 500 masqué par trois essais devient
un contenu partiel, et un contenu partiel ne se voit pas.

Le texte revient tronqué à `web.max_text_chars`. Au-delà, le contenu complet est
écrit dans `.aiw-downloads/` et la réponse en donne le chemin :
`workspace_read_text` est paginé, il lira la suite sans nouvelle requête. Un
contenu non textuel n'est jamais rendu ici — il est enregistré, et c'est son
chemin qui revient.

Les adresses de lien local (`169.254.x`, `fe80::/10`) sont refusées : elles
portent les services de métadonnées des fournisseurs de cloud, jetons d'identité
compris. Un hôte du réseau local reste joignable, mais la fenêtre le signale
toujours. Après un refus, appelle `web_policy` plutôt que de tâtonner.
