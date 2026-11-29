# Noms réservés : réutiliser le Bilan thermique et les Performances réelles

Fiche **générée depuis le catalogue** (`backend/pyabcd/api/v1/transversalite/catalogue.py`) par `backend/pyabcd/scripts/generer_fiche_noms_reserves.py`. Ne pas la modifier à la main.

Ces noms désignent des valeurs **produites** par les modules Bilan thermique et Performances réelles, et recopiées automatiquement dans le parc. Dans une méthode de calcul Excel :

- on peut les **lire** : déclarez-les comme données d'entrée, avec leur nom exact (unité comprise) — le type et l'aide sont imposés par le catalogue ;
- on ne peut **jamais** les produire, ni comme indicateur ni comme valeur par défaut : l'import du classeur le refuse ;
- tout nom commençant par « BT » ou « PR » doit être l'un de ceux-ci : sinon c'est une faute de frappe, et l'import la refuse avec les noms les plus proches ;
- ils ne se saisissent pas : formulaires, imports de parc et enrichissements les refusent ou les ignorent.

Une valeur « du bâtiment » est recopiée à l'identique sur chacune de ses sections ; une valeur « du site » est l'agrégat de ses bâtiments, recopié sur chacune de ses lignes.

## Trois pièges

**Vide ne veut pas dire zéro.** Un bâtiment sans calcul laisse ces champs vides, et une somme Excel lit un champ vide comme 0 : sans précaution, il paraîtrait parfait. Testez la colonne de couverture indiquée avant d'utiliser une valeur, par exemple SI(« BT Bâtiments calculés » > 0 ; … ; "").

**Une somme sur les sections compte le bâtiment plusieurs fois.** Une ligne du parc est une section : un bâtiment de trois sections porte sa valeur trois fois. Pour compter chaque bâtiment une fois, filtrez sur « BT Ligne porteuse du bâtiment (oui/non) » = Oui, ou sur la ligne porteuse du site pour les colonnes « du site ».

**Un résultat périmé reste affiché mais ne compte pas.** Si l'étude a changé depuis son calcul, ses valeurs restent visibles avec « BT Résultat périmé (oui/non) » = Oui, mais « BT Bâtiments calculés » vaut 0 : une formule qui teste la couverture l'écarte d'elle-même.

## Bilan thermique — 81 noms

| Nom | Unité | Type | Échelle | Au site | À tester avant usage |
|-----|-------|------|---------|---------|----------------------|
| BT Besoin de chauffage (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Besoin de refroidissement (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Besoin de chauffage sans froid (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Surface de référence (m²) | m² | float | du bâtiment | — | BT Bâtiments calculés |
| BT Surface de référence estimée (oui/non) | — | Oui/Non | du bâtiment | — | BT Bâtiments calculés |
| BT Besoin de chauffage surfacique (kWh/m²) | kWh/m² | float | du bâtiment | — | BT Bâtiments calculés |
| BT Besoin de refroidissement surfacique (kWh/m²) | kWh/m² | float | du bâtiment | — | BT Bâtiments calculés |
| BT Température intérieure maximale (°C) | °C | float | du bâtiment | — | BT Bâtiments calculés |
| BT Température intérieure maximale sans froid (°C) | °C | float | du bâtiment | — | BT Bâtiments calculés |
| BT Degrés-heures au-dessus de 26 °C (°C·h) | °C·h | float | du bâtiment | — | BT Bâtiments calculés |
| BT Degrés-heures au-dessus de 28 °C (°C·h) | °C·h | float | du bâtiment | — | BT Bâtiments calculés |
| BT Surface d'enveloppe active (m²) | m² | float | du bâtiment | — | BT Bâtiments calculés |
| BT Déperdition hivernale (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Apport estival (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Déperdition hivernale surfacique moyenne (kWh/m²) | kWh/m² | float | du bâtiment | — | BT Bâtiments calculés |
| BT Apport estival surfacique moyen (kWh/m²) | kWh/m² | float | du bâtiment | — | BT Bâtiments calculés |
| BT Déperdition hivernale surfacique maximale (kWh/m²) | kWh/m² | float | du bâtiment | — | BT Bâtiments calculés |
| BT Apport estival surfacique maximal (kWh/m²) | kWh/m² | float | du bâtiment | — | BT Bâtiments calculés |
| BT Heures de la saison hivernale | h | int | du bâtiment | — | BT Bâtiments calculés |
| BT Heures de la saison estivale | h | int | du bâtiment | — | BT Bâtiments calculés |
| BT Déperdition hivernale des murs (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Déperdition hivernale des vitrages (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Déperdition hivernale de la toiture (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Déperdition hivernale du plancher bas (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Déperdition hivernale des autres parois (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Apport estival des murs (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Apport estival des vitrages (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Apport estival de la toiture (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Apport estival du plancher bas (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Apport estival des autres parois (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Bilan des parois (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Bilan du solaire transmis (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Bilan des cadres de fenêtre (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Bilan de la ventilation (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Bilan des apports internes (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Bilan du chauffage et du refroidissement (kWh) | kWh | float | du bâtiment | — | BT Bâtiments calculés |
| BT Bilan bouclé (oui/non) | — | Oui/Non | du bâtiment | — | BT Bâtiments calculés |
| BT Bâtiments calculés | — | int | du bâtiment | — | — |
| BT Bâtiments attendus | — | int | du bâtiment | — | — |
| BT Date du calcul | — | str | du bâtiment | — | — |
| BT Résultat périmé (oui/non) | — | Oui/Non | du bâtiment | — | — |
| BT Sections du bâtiment | — | int | du bâtiment | — | — |
| BT Ligne porteuse du bâtiment (oui/non) | — | Oui/Non | du bâtiment | — | — |
| BT Ligne porteuse du site (oui/non) | — | Oui/Non | du site (tous ses bâtiments) | posée par la projection | — |
| BT Besoin de chauffage du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Besoin de refroidissement du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Besoin de chauffage sans froid du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Surface de référence du site (m²) | m² | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Surface de référence estimée du site (oui/non) | — | Oui/Non | du site (tous ses bâtiments) | « Oui » dès qu'un bâtiment l'est | BT Bâtiments calculés du site |
| BT Température intérieure maximale du site (°C) | °C | float | du site (tous ses bâtiments) | le plus élevé des bâtiments | BT Bâtiments calculés du site |
| BT Température intérieure maximale sans froid du site (°C) | °C | float | du site (tous ses bâtiments) | le plus élevé des bâtiments | BT Bâtiments calculés du site |
| BT Degrés-heures au-dessus de 26 °C du site (°C·h) | °C·h | float | du site (tous ses bâtiments) | le plus élevé des bâtiments | BT Bâtiments calculés du site |
| BT Degrés-heures au-dessus de 28 °C du site (°C·h) | °C·h | float | du site (tous ses bâtiments) | le plus élevé des bâtiments | BT Bâtiments calculés du site |
| BT Surface d'enveloppe active du site (m²) | m² | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Déperdition hivernale du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Apport estival du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Déperdition hivernale surfacique maximale du site (kWh/m²) | kWh/m² | float | du site (tous ses bâtiments) | le plus élevé des bâtiments | BT Bâtiments calculés du site |
| BT Apport estival surfacique maximal du site (kWh/m²) | kWh/m² | float | du site (tous ses bâtiments) | le plus élevé des bâtiments | BT Bâtiments calculés du site |
| BT Heures de la saison hivernale du site | h | int | du site (tous ses bâtiments) | le plus élevé des bâtiments | BT Bâtiments calculés du site |
| BT Heures de la saison estivale du site | h | int | du site (tous ses bâtiments) | le plus élevé des bâtiments | BT Bâtiments calculés du site |
| BT Déperdition hivernale des murs du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Déperdition hivernale des vitrages du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Déperdition hivernale de la toiture du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Déperdition hivernale du plancher bas du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Déperdition hivernale des autres parois du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Apport estival des murs du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Apport estival des vitrages du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Apport estival de la toiture du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Apport estival du plancher bas du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Apport estival des autres parois du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Bilan des parois du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Bilan du solaire transmis du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Bilan des cadres de fenêtre du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Bilan de la ventilation du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Bilan des apports internes du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Bilan du chauffage et du refroidissement du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | BT Bâtiments calculés du site |
| BT Bilan bouclé du site (oui/non) | — | Oui/Non | du site (tous ses bâtiments) | « Oui » dès qu'un bâtiment l'est | BT Bâtiments calculés du site |
| BT Bâtiments calculés du site | — | int | du site (tous ses bâtiments) | somme des bâtiments | — |
| BT Bâtiments attendus du site | — | int | du site (tous ses bâtiments) | somme des bâtiments | — |
| BT Date du calcul du site | — | str | du site (tous ses bâtiments) | la plus ancienne | — |
| BT Résultat périmé du site (oui/non) | — | Oui/Non | du site (tous ses bâtiments) | « Oui » dès qu'un bâtiment l'est | — |

## Performances réelles — 45 noms

| Nom | Unité | Type | Échelle | Au site | À tester avant usage |
|-----|-------|------|---------|---------|----------------------|
| PR Degrés-heures de chauffage minimal (°C·h) | °C·h | float | du bâtiment | — | PR Sondes de température retenues chauffage |
| PR Degrés-heures de chauffage moyen (°C·h) | °C·h | float | du bâtiment | — | PR Sondes de température retenues chauffage |
| PR Degrés-heures de chauffage maximal (°C·h) | °C·h | float | du bâtiment | — | PR Sondes de température retenues chauffage |
| PR Degrés-heures de refroidissement minimal (°C·h) | °C·h | float | du bâtiment | — | PR Sondes de température retenues refroidissement |
| PR Degrés-heures de refroidissement moyen (°C·h) | °C·h | float | du bâtiment | — | PR Sondes de température retenues refroidissement |
| PR Degrés-heures de refroidissement maximal (°C·h) | °C·h | float | du bâtiment | — | PR Sondes de température retenues refroidissement |
| PR Sondes de température retenues chauffage | — | int | du bâtiment | — | — |
| PR Sondes de température écartées chauffage | — | int | du bâtiment | — | — |
| PR Sondes de température retenues refroidissement | — | int | du bâtiment | — | — |
| PR Sondes de température écartées refroidissement | — | int | du bâtiment | — | — |
| PR Sondes hors du bâtiment (oui/non) | — | Oui/Non | du site (tous ses bâtiments) | « Oui » dès qu'un bâtiment l'est | — |
| PR Température de référence chauffage (°C) | °C | float | du bâtiment | — | — |
| PR Température de référence refroidissement (°C) | °C | float | du bâtiment | — | — |
| PR Début de période chauffage | — | str | du bâtiment | — | — |
| PR Fin de période chauffage | — | str | du bâtiment | — | — |
| PR Début de période refroidissement | — | str | du bâtiment | — | — |
| PR Fin de période refroidissement | — | str | du bâtiment | — | — |
| PR Date du calcul | — | str | du bâtiment | — | — |
| PR Consommation mesurée (kWh) | kWh | float | du bâtiment | — | PR Compteurs d'énergie retenus |
| PR Consommation théorique (kWh) | kWh | float | du bâtiment | — | PR Compteurs d'énergie retenus |
| PR Gain (kWh) | kWh | float | du bâtiment | — | PR Compteurs d'énergie retenus |
| PR Compteurs d'énergie retenus | — | int | du bâtiment | — | — |
| PR Année de travail | — | int | du bâtiment | — | — |
| PR Degrés-heures de chauffage minimal du site (°C·h) | °C·h | float | du site (tous ses bâtiments) | le plus bas des bâtiments | PR Sondes de température retenues chauffage du site |
| PR Degrés-heures de chauffage moyen du site (°C·h) | °C·h | float | du site (tous ses bâtiments) | recalculée sur les mesures élémentaires (jamais la moyenne des moyennes) | PR Sondes de température retenues chauffage du site |
| PR Degrés-heures de chauffage maximal du site (°C·h) | °C·h | float | du site (tous ses bâtiments) | le plus élevé des bâtiments | PR Sondes de température retenues chauffage du site |
| PR Degrés-heures de refroidissement minimal du site (°C·h) | °C·h | float | du site (tous ses bâtiments) | le plus bas des bâtiments | PR Sondes de température retenues refroidissement du site |
| PR Degrés-heures de refroidissement moyen du site (°C·h) | °C·h | float | du site (tous ses bâtiments) | recalculée sur les mesures élémentaires (jamais la moyenne des moyennes) | PR Sondes de température retenues refroidissement du site |
| PR Degrés-heures de refroidissement maximal du site (°C·h) | °C·h | float | du site (tous ses bâtiments) | le plus élevé des bâtiments | PR Sondes de température retenues refroidissement du site |
| PR Sondes de température retenues chauffage du site | — | int | du site (tous ses bâtiments) | somme des bâtiments | — |
| PR Sondes de température écartées chauffage du site | — | int | du site (tous ses bâtiments) | somme des bâtiments | — |
| PR Sondes de température retenues refroidissement du site | — | int | du site (tous ses bâtiments) | somme des bâtiments | — |
| PR Sondes de température écartées refroidissement du site | — | int | du site (tous ses bâtiments) | somme des bâtiments | — |
| PR Température de référence chauffage du site (°C) | °C | float | du site (tous ses bâtiments) | identique sur tout le site, sinon vide | — |
| PR Température de référence refroidissement du site (°C) | °C | float | du site (tous ses bâtiments) | identique sur tout le site, sinon vide | — |
| PR Début de période chauffage du site | — | str | du site (tous ses bâtiments) | identique sur tout le site, sinon vide | — |
| PR Fin de période chauffage du site | — | str | du site (tous ses bâtiments) | identique sur tout le site, sinon vide | — |
| PR Début de période refroidissement du site | — | str | du site (tous ses bâtiments) | identique sur tout le site, sinon vide | — |
| PR Fin de période refroidissement du site | — | str | du site (tous ses bâtiments) | identique sur tout le site, sinon vide | — |
| PR Date du calcul du site | — | str | du site (tous ses bâtiments) | la plus ancienne | — |
| PR Consommation mesurée du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | PR Compteurs d'énergie retenus du site |
| PR Consommation théorique du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | PR Compteurs d'énergie retenus du site |
| PR Gain du site (kWh) | kWh | float | du site (tous ses bâtiments) | somme des bâtiments | PR Compteurs d'énergie retenus du site |
| PR Compteurs d'énergie retenus du site | — | int | du site (tous ses bâtiments) | somme des bâtiments | — |
| PR Année de travail du site | — | int | du site (tous ses bâtiments) | le plus élevé des bâtiments | — |
