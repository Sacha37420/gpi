# Export « valeurs (VBA) » — recalcul hors ligne, formules obfusquées

Ce dossier porte le 2ᵉ export Excel : un classeur `.xlsm` dont **la grille ne
contient que des valeurs** (jamais de formule visible), qui **recalcule hors
ligne** dans Excel, et dont **les formules sont chiffrées** dans le fichier.

> **Obfuscation, pas confidentialité.** Le recalcul étant hors ligne, la clé de
> déchiffrement est forcément dans le fichier (dans le VBA). Ce montage arrête le
> curieux (dézipper le `.xlsm` ne donne que du texte chiffré) et l'utilisateur
> moyen, **pas** un expert déterminé qui possède le fichier. C'est le plafond de
> toute protection offline.

## Comment ça marche

| Élément | Rôle |
|---|---|
| `sheet_Inputs` | Données d'entrée, **éditables** (une ligne par bâtiment). |
| `sheet_hidden`, `sheet_Defaults`, `sheet_indicators` | Sorties : **vides au repos**, remplies de **valeurs** après recalcul. |
| `sheet_vba_formulas` | Feuille **très masquée** : les formules **chiffrées** (RC4 + base64). |
| `mod_Recompute.bas` | Le moteur : déchiffre, injecte, laisse Excel calculer, fige en valeurs. |
| `obfuscation.py` | Chiffrement côté serveur (exporter). Même algo que le VBA. |

Recalcul (à l'ouverture si `Workbook_Open` est en place, ou via le bouton) :
le moteur déchiffre chaque formule, l'injecte, **calcule tout en une passe**
(Excel résout les dépendances entre colonnes), puis **fige en valeurs**. La
grille reste « valeurs seules » ; les formules ne réapparaissent jamais en clair.

**Ajout de bâtiments** : le recalcul lit la dernière ligne de `sheet_Inputs` et
recopie les formules jusqu'à elle (`AutoFill`). Ajouter des lignes puis relancer
Recalculer étend donc les sorties automatiquement (références par bâtiment
relatives, constantes du kind absolues). *Réserve* : la détection de la dernière
ligne se fait sur la **colonne A** de `sheet_Inputs` — elle doit être remplie
pour chaque bâtiment, sans ligne vide intercalée.

## Contrat du registre (`sheet_vba_formulas`)

En-tête en ligne 1, une ligne par colonne de sortie :

| Col | Contenu |
|-----|---------|
| A | feuille cible (`sheet_hidden`…) |
| B | lettre de colonne (`C`…) |
| C | formule **chiffrée** : base64( RC4( formule UTF-8 **sans le `=` initial** ) ) |

Rempli automatiquement par `Excel_writter_vba.py`. Le `=` est retiré à
l'export et remis par le moteur après déchiffrement.

## La clé (à synchroniser)

Le chiffrement/déchiffrement utilise **une clé partagée** qui doit être
**identique des deux côtés** :

- **Serveur** : `settings.EXCEL_VBA_OBF_KEY` ou la variable d'env
  `EXCEL_VBA_OBF_KEY` (repli : `DEFAULT_OBF_KEY` dans `Excel_writter_vba.py`).
- **VBA** : la constante `OBF_KEY` en tête de `mod_Recompute.bas`.

ASCII uniquement. **Change-la pour ton projet** et répercute la même valeur des
deux côtés (sinon le déchiffrement produit du charabia, sans erreur).

## Construire le modèle `template.xlsm` (une fois, dans Excel)

`openpyxl` **préserve** un projet VBA existant mais **ne sait pas en créer** :
il faut un modèle porteur du VBA.

1. Nouveau classeur → **Enregistrer sous** → `Classeur prenant en charge les
   macros (*.xlsm)`.
2. `Alt+F11` → **Fichier ▸ Importer un fichier** → `mod_Recompute.bas`.
3. **Auto-test** : dans l'éditeur, exécuter `VbaSelfTest` (F5) *avant* de changer
   la clé. Doit afficher `IF(sheet_Inputs!A2>0,1,0)`. Sinon, le portage
   base64/RC4/UTF-8 est en cause — corriger avant d'aller plus loin.
4. Changer `OBF_KEY` (et répercuter côté serveur), puis retirer/adapter le
   vecteur de `VbaSelfTest` (il n'est plus valide après changement de clé).
5. Module `ThisWorkbook`, coller (recalcul auto à l'ouverture, facultatif) :
   ```vba
   Private Sub Workbook_Open()
       mod_Recompute.Recompute
   End Sub
   ```
6. Ajouter un **bouton** (Développeur ▸ Insérer ▸ Bouton) affecté à `Recompute`,
   libellé « Recalculer ».
7. **Ne pas** créer les feuilles `sheet_Inputs`/`sheet_hidden`/… : l'exporter les
   ajoute. Garder au moins une feuille d'accueil.
8. **Empaquetage sécurité** (recommandé) :
   - VBE ▸ **Outils ▸ Propriétés de VBAProject ▸ Protection** → verrouiller +
     mot de passe (barrière faible mais dissuasive) ;
   - **signer** le projet VBA (certificat de signature de code) : authenticité +
     anti-altération, et aide à passer le blocage des macros ;
   - éventuellement passer le `.bas` dans un **obfuscateur VBA** avant import
     (noms/chaînes) pour rendre le code — et donc la clé — plus pénible à lire.
9. Enregistrer sous **`template.xlsm`** dans ce dossier (chemin lu par
   `Excel_writter_vba.py`).

Après toute modification du moteur, réimporter le `.bas` et réenregistrer.

## Ce que ça protège / ne protège pas

- ✅ Grille sans formule ; dézippage du `.xlsm` → texte chiffré illisible.
- ✅ Recalcul hors ligne, extension automatique aux nouveaux bâtiments.
- ⚠️ Macros à **autoriser** par le destinataire (bloquées par défaut).
- ❌ **Pas** de secret : clé + algo sont dans le VBA (extractible). Un expert
  déterminé récupère la logique. Pour une vraie confidentialité, il faudrait un
  calcul serveur — exclu ici (offline, pas de serveur).

## Non testé de bout en bout

Le portage crypto est validé côté Python (`test_obfuscation.py`, vecteurs RC4
standard) ; le côté VBA suit le même algorithme mais **n'a pas pu être exécuté**
ici (ni Excel, ni le round-trip `.xlsm` d'openpyxl). À valider sur un poste réel :
`VbaSelfTest`, puis un export complet, ouverture, ajout d'un bâtiment, Recalculer.
