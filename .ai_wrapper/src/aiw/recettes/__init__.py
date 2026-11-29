"""Recettes : un travail valide, enregistre pour etre rejoue sans agent.

Un plan d'analyse, un chantier cartographique ou un plan PowerPoint est une
**declaration** en JSON pur, construite par l'agent et validee par
l'utilisateur. Tant qu'elle ne vivait qu'en memoire du serveur, la refaire
demandait de repasser par un agent. Une recette est cette declaration, ecrite
dans le dossier autorise au moment ou l'utilisateur valide l'ecriture.

Rejouer une recette, c'est **reconstruire** le plan a partir de la
declaration, puis repasser par la meme fenetre de validation et la meme
ecriture que l'outil MCP : aucun raccourci ne contourne le portail.

Ce paquet n'importe rien au chargement : `runtime` y prend son registre, et
les services importent `runtime` -- un import en tete ferait un cycle.
"""
