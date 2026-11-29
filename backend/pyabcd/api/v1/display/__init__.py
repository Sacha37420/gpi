"""
Gardien des templates d'affichage, et agent qui les propose.

Trois templates sont stockés en JSON libre dans `usergroup` : `template`
(carte d'identité d'un bâtiment), `globaltemplate` (tableau de bord
statistique) et `maptemplate` (page carte géographique : sommaire des fonds,
bulles au clic et au survol, déplacement des points). Ils ne sont **pas** des
données métier : ce sont des descriptions d'interface que le frontend exécute.
Un template mal formé ne produit donc pas une valeur fausse, il casse une page.

Avant ce paquet, les deux endpoints d'écriture ne vérifiaient qu'une chose :
que la chaîne reçue *parse* en JSON — et même pas cela quand un objet était
envoyé directement, ce cas étant re-sérialisé sans contrôle. `"42"` était donc
un template acceptable, et un `position` absent suffisait à faire planter la
fiche de tous les bâtiments du groupe.

Ce paquet existe pour trois raisons, dans cet ordre d'importance :

1. **Un template invalide est enregistrable aujourd'hui**, et personne ne le
   découvre avant que la page ne s'ouvre blanche. C'est un défaut en soi,
   indépendant de toute IA.
2. **Les schémas servent deux fois** : à refuser une écriture non conforme, et
   à contraindre la génération quand [l'agent](agent.py) propose un template
   (`chat_json(..., schema=schema_generation_carte())`, dont les énumérations
   de champs sont fermées à l'appel par `schemas.fermer_les_champs`). Un seul
   endroit décrit la forme attendue — et l'agent, qui n'enregistre jamais
   rien, est refusé par le même gardien que l'écriture.
3. **Le contenu HTML d'un élément part dans `bypassSecurityTrustHtml`.** Tant
   qu'un humain administrateur l'écrivait, le risque se confondait avec son
   privilège. Dès qu'un modèle le rédige, il faut une barrière.

Voir [guard.py](guard.py) pour la frontière entre erreur et avertissement :
elle n'est pas de goût, elle est tirée de ce que les deux renderers font
réellement d'une valeur absente ou fausse.
"""
