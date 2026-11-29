"""Qui reçoit quoi : le groupement du parc, et la valeur de chaque colonne sur
chaque ligne.

Module **pur** : il ne lit ni la base ni les modules, il reçoit les lignes
d'inputs d'un groupe et les résultats par bâtiment, et rend ce qu'il faut
écrire. C'est ici que vivent les règles d'échelle de la demande, et c'est pour
cela que ce module est pur — une reprise qui se trompe de bâtiment ou une somme
qui compte deux fois ne se voit pas sur une base de production, elle se voit sur
cinq lignes construites à la main.

**Une ligne est toujours une section.** Elle vaut aussi le bâtiment quand le
couple (Id Site, Id Batiment) n'a qu'une section, et aussi le site quand l'Id
Site n'a en plus qu'un Id Batiment. Il n'y a donc aucune échelle à détecter :
`grouper` groupe par les identifiants, comme le fait déjà
`thermal_balance.sites.list_buildings` — la différence est que celui-là lit la
base et écarte d'office les lignes sans clé et les potentielles, là où la
projection doit savoir qu'elles existent pour **vider** leurs colonnes.

**Quatre choses sont écrites sur une ligne**, et les quatre viennent du
catalogue :

1. les valeurs de son **bâtiment**, reprises à l'identique sur chacune de ses
   sections — le calcul thermique est fait à l'échelle du bâtiment, et aucune
   clé de répartition n'existe (ni surface, ni volume) qui permettrait d'en
   attribuer une part à une section sans inventer ;
2. les agrégats de son **site**, dans des colonnes de noms distincts
   (`… du site`), calculés **entre bâtiments** et jamais entre sections ;
3. les colonnes de **structure** — nombre de sections, ligne porteuse du
   bâtiment, ligne porteuse du site — qui rendent une somme correcte possible
   sur les lignes d'un groupe malgré la reprise ;
4. la **couverture**, qui dit sur combien de bâtiments l'agrégat porte.

**Un résultat périmé est projeté, mais ne compte pas** (décision du
2026-10-24) : ses valeurs restent visibles sur la ligne avec
« BT Résultat périmé = Oui », et « BT Bâtiments calculés » vaut 0 — donc toute
formule qui teste la couverture l'écarte d'elle-même, et un agrégat de site ne
l'inclut pas. Les trois colonnes de diagnostic font exception
(`Entree.sur_tout_le_perimetre`), sans quoi « Résultat périmé du site » ne
dirait jamais « Oui ».

**Une ligne potentielle reprend les valeurs du bâtiment réel** (décision du
2026-10-24) : même dictionnaire que son homologue, pour qu'une méthode puisse
chiffrer un gain depuis l'état actuel. Deux réserves, tenues ici : elle n'est
**jamais** ligne porteuse — sinon un filtre sur la porteuse compterait le
bâtiment deux fois —, et le fait que ces chiffres décrivent l'état **avant** le
scénario n'est dit que dans l'aide de chaque colonne, parce que rien dans la
ligne ne le porte.

**Toute ligne reçoit toutes les colonnes**, `None` comprise. C'est ce qui rend
la projection idempotente et auto-nettoyante : une étude supprimée, un bâtiment
renommé, une section détachée vident les colonnes au passage suivant au lieu
d'y laisser des fantômes que rien ne distingue d'une donnée fraîche.
"""

from dataclasses import dataclass, field

from ..Utils.identifiants import L_identifiants
from ..Utils.Text import simplify
from . import agregation as ag
from . import catalogue as cat

#: Suffixe des lignes de scénario. Miroir de
#: `thermal_balance.sites.POTENTIAL_SUFFIX`, sensible à la casse comme l'est le
#: `right(x, 4) = '_POT'` de ses requêtes.
POTENTIEL_SUFFIXE = '_POT'

#: Les colonnes que ce module calcule lui-même, à partir de la seule structure
#: du parc : elles n'ont pas de règle d'agrégation, et aucun module ne les
#: produit.
STRUCTURELLES_CONNUES = frozenset({
    'sections_batiment', 'ligne_porteuse_batiment', 'ligne_porteuse_site',
})

#: Les couvertures qui se comptent sur **tout** le périmètre, et non sur les
#: seuls bâtiments couverts : chaque bâtiment y vaut 0 ou 1, et ses zéros sont
#: l'information. Filtrée par elle-même, « BT Bâtiments calculés du site »
#: vaudrait vide — et non 0 — pour un site dont aucun bâtiment n'est calculé.
#: Les comptes de sondes et de compteurs n'en sont pas : ils viennent du module
#: et restent vides là où il n'a rien calculé.
COUVERTURES_SUR_TOUT_LE_PERIMETRE = frozenset({'batiments_calcules'})


class ProjectionImpossible(ValueError):
    """Le catalogue demande un agrégat que `agregation` ne peut pas produire —
    faute de catalogue, jamais de donnée."""


def colonnes_du_triplet():
    """Les colonnes des trois identifiants, dans l'ordre de `L_identifiants`
    (section, bâtiment, site)."""
    return tuple(simplify(nom) for nom in L_identifiants)


def identifiant(valeur):
    """Identifiant normalisé : texte, sans espaces de bord, vide valant absence.

    Publique parce que `extraction` l'emploie : la normalisation doit être la
    même à la lecture de la base et dans `Ligne`, sans quoi un bâtiment lu ne
    serait pas celui qu'on retrouve.

    Même normalisation que `thermal_balance.sites._key`, et pour la même
    raison : le catalogue déclare ces champs en `str`, mais une table née d'un
    autre catalogue pourrait les porter en nombre, et un bâtiment proposé à
    l'écran doit toujours être celui qu'on retrouve ici.
    """
    if valeur is None:
        return None
    texte = str(valeur).strip()
    return texte or None


@dataclass(frozen=True)
class Ligne:
    """Une ligne de `{groupe}inputs`, réduite à ce qui situe sa section."""

    id: int
    site: str | None
    batiment: str | None
    section: str | None

    @property
    def potentielle(self) -> bool:
        """Les **trois** identifiants présents et terminés par `_POT`.

        Les trois, parce que c'est la condition qu'emploient
        `sites.read_rows` et `Groups.get_bats_id` pour écarter un scénario : un
        seul identifiant suffixé ne fait pas une ligne potentielle.
        """
        return all(
            valeur is not None and valeur.endswith(POTENTIEL_SUFFIXE)
            for valeur in (self.site, self.batiment, self.section)
        )

    @property
    def cle(self):
        """`(site, batiment)`, ou `None` si l'un des deux manque.

        Une ligne sans clé n'appartient à aucun bâtiment : aucune étude ne peut
        la couvrir, et c'est ce que compte `Groupement.sans_cle`.
        """
        if self.site is None or self.batiment is None:
            return None
        return (self.site, self.batiment)

    @property
    def cle_reelle(self):
        """La clé du bâtiment dont cette ligne décrit l'état — le bâtiment réel
        pour une ligne potentielle, elle-même sinon."""
        if not self.potentielle:
            return self.cle
        taille = len(POTENTIEL_SUFFIXE)
        return (self.site[:-taille], self.batiment[:-taille])


def ligne_depuis(brut, colonnes=None):
    """Une `Ligne` depuis une ligne de la table, dont les clés sont les colonnes
    simplifiées (`idsite`, `idbatiment`, `idsection`)."""
    section, batiment, site = colonnes or colonnes_du_triplet()
    return Ligne(
        id=brut['id'],
        site=identifiant(brut.get(site)),
        batiment=identifiant(brut.get(batiment)),
        section=identifiant(brut.get(section)),
    )


@dataclass(frozen=True)
class Resultat:
    """Ce qu'un module a produit pour un bâtiment (ou pour un site).

    `valeurs` : `{clé du catalogue: valeur}`, à l'échelle du bâtiment.
    `perime` : les chiffres ne décrivent peut-être plus le bâtiment
    (`ThermalResult.stale`). Ils sont projetés quand même, mais ne comptent pas.
    `bilan_thermique` : le résultat porte une étude thermique. Faux pour un
    bâtiment qui n'a que des mesures de performance réelle — il n'est alors pas
    « calculé » au sens de `BT Bâtiments calculés`.
    """

    valeurs: dict = field(default_factory=dict)
    perime: bool = False
    bilan_thermique: bool = True


@dataclass(frozen=True)
class Groupement:
    """Le parc d'un groupe, rangé par bâtiment et par site.

    `batiments` : `{(site, batiment): (Ligne, ...)}`, lignes réelles seulement,
    triées par id. `sites` : `{site: ((site, batiment), ...)}`.
    `potentielles` : `{clé du bâtiment réel: (Ligne, ...)}`. `sans_cle` : les
    lignes sans Id Site ou sans Id Batiment. `orphelines` : les potentielles
    dont le bâtiment réel n'existe pas.
    """

    batiments: dict
    sites: dict
    potentielles: dict
    sans_cle: tuple
    orphelines: tuple

    def lignes_du_site(self, site):
        """Toutes les lignes réelles d'un site, bâtiment par bâtiment."""
        return tuple(
            ligne for cle in self.sites.get(site, ())
            for ligne in self.batiments[cle]
        )


def grouper(lignes):
    """Range les lignes par bâtiment et par site. Rien n'est écarté : ce qui ne
    se range pas est compté à part."""
    batiments, potentielles, sans_cle = {}, {}, []
    for ligne in sorted(lignes, key=lambda item: item.id):
        if ligne.potentielle:
            cle = ligne.cle_reelle
            if cle is None:
                sans_cle.append(ligne)
            else:
                potentielles.setdefault(cle, []).append(ligne)
            continue
        cle = ligne.cle
        if cle is None:
            sans_cle.append(ligne)
            continue
        batiments.setdefault(cle, []).append(ligne)

    sites = {}
    for site, batiment in sorted(batiments):
        sites.setdefault(site, []).append((site, batiment))

    orphelines = tuple(
        ligne for cle, lignes_pot in sorted(potentielles.items())
        if cle not in batiments
        for ligne in lignes_pot
    )
    return Groupement(
        batiments={cle: tuple(valeur) for cle, valeur in batiments.items()},
        sites={site: tuple(cles) for site, cles in sites.items()},
        potentielles={cle: tuple(valeur) for cle, valeur in potentielles.items()},
        sans_cle=tuple(sans_cle),
        orphelines=orphelines,
    )


# ── Les valeurs à écrire ──────────────────────────────────────────────────────

def _entrees_par_portee(catalogue):
    """Les entrées du catalogue, rangées par ce qui les produit."""
    entrees = catalogue if catalogue is not None else cat.CATALOGUE
    du_module, de_site, structurelles = [], [], []
    for entree in entrees:
        if entree.regle is None:
            structurelles.append(entree)
        elif entree.cle.startswith('site__'):
            de_site.append(entree)
        elif entree.echelle == cat.ECHELLE_SITE:
            de_site.append(entree)  # fournie telle quelle par l'extraction
        else:
            du_module.append(entree)
    return tuple(du_module), tuple(de_site), tuple(structurelles)


def _valeurs_du_batiment(cle, resultat, groupement, entrees_module):
    """Les colonnes d'échelle « bâtiment » d'un bâtiment, couverture comprise."""
    valeurs = {entree.cle: None for entree in entrees_module}
    if resultat is not None:
        for entree in entrees_module:
            if entree.cle in resultat.valeurs:
                valeurs[entree.cle] = resultat.valeurs[entree.cle]

    # La couverture est la porte, et elle se ferme sur un résultat périmé.
    calcule = resultat is not None and resultat.bilan_thermique and not resultat.perime
    valeurs['batiments_calcules'] = 1 if calcule else 0
    valeurs['batiments_attendus'] = 1
    valeurs['sections_batiment'] = len(groupement.batiments.get(cle, ()))
    return valeurs


def _agreger_site(entree, valeurs_batiments):
    """Un agrégat de site, depuis les valeurs par bâtiment de son entrée source.

    `valeurs_batiments` : la liste des valeurs des bâtiments qui contribuent —
    le filtre sur la couverture est fait par l'appelant, parce que c'est lui
    qui sait si l'entrée est un diagnostic.
    """
    if entree.regle == ag.RATIO_DE_SOMMES:
        raise ProjectionImpossible(
            f"« {entree.nom} » : un ratio de sommes n'a pas de colonne de site, et ne peut "
            "pas s'agréger depuis des valeurs déjà divisées. Retirez son drapeau `site`."
        )
    if entree.regle == ag.MOYENNE:
        # La moyenne d'un site ne se déduit pas de celles de ses bâtiments : seul
        # le module, qui a les valeurs élémentaires, peut la fournir. Sans elle,
        # inconnue — jamais une moyenne de moyennes.
        return None
    return ag.agreger(entree.regle, valeurs_batiments)


def valeurs_par_ligne(groupement, resultats, resultats_site=None, catalogue=None):
    """Ce qu'il faut écrire, ligne par ligne : `{id: {colonne: valeur}}`.

    `resultats` : `{(site, batiment): Resultat}`. `resultats_site` :
    `{site: Resultat}`, pour les colonnes qu'un module produit directement à
    l'échelle du site. **Une valeur fournie là prime sur l'agrégat des
    bâtiments**, y compris pour une clé `site__…` : c'est le cas des
    degrés-heures mesurés, dont le périmètre de site compte des sondes qu'aucun
    bâtiment ne porte et dont la moyenne se recalcule sonde par sonde.

    La couverture thermique (`BT Bâtiments calculés`) ne filtre que les agrégats
    du bilan thermique : un bâtiment sans étude a toujours ses mesures.

    **Toutes** les lignes du groupement figurent au résultat, et chaque
    dictionnaire porte **toutes** les colonnes du catalogue : une colonne dont
    la valeur est inconnue vaut `None`, qu'il faut écrire pour effacer ce qu'un
    passage antérieur y avait laissé.
    """
    entrees = catalogue if catalogue is not None else cat.CATALOGUE
    par_cle = cat.par_cle(entrees)
    entrees_module, entrees_site, structurelles = _entrees_par_portee(entrees)
    resultats_site = resultats_site or {}

    # Contrôle de catalogue, fait avant tout calcul : une colonne déclarée sans
    # règle d'agrégation doit être l'une des trois que ce module calcule, sinon
    # elle ne serait jamais écrite et personne ne le verrait.
    for entree in structurelles:
        if entree.cle not in STRUCTURELLES_CONNUES:
            raise ProjectionImpossible(
                f"« {entree.nom} » est déclarée structurelle (sans règle d'agrégation) mais "
                "rien ne la calcule ici."
            )

    # ── Par bâtiment : la reprise, et la couverture ──
    par_batiment = {
        cle: _valeurs_du_batiment(cle, resultats.get(cle), groupement, entrees_module)
        for cle in groupement.batiments
    }

    # ── Par site : les agrégats, entre bâtiments et jamais entre sections ──
    par_site = {}
    for site, cles in groupement.sites.items():
        valeurs = {}
        resultat = resultats_site.get(site)
        fournies = resultat.valeurs if resultat is not None else {}
        for entree in entrees_site:
            if entree.cle in fournies or not entree.cle.startswith('site__'):
                # Produite telle quelle par le module, sur le périmètre du site :
                # aucun agrégat à faire, et aucun à préférer.
                valeurs[entree.cle] = fournies.get(entree.cle)
                continue
            source = entree.cle.removeprefix('site__')
            contributeurs = [
                par_batiment[cle] for cle in cles
                if entree.sur_tout_le_perimetre or entree.source != cat.SOURCE_BT
                or source in COUVERTURES_SUR_TOUT_LE_PERIMETRE
                or par_batiment[cle]['batiments_calcules'] == 1
            ]
            valeurs[entree.cle] = _agreger_site(
                entree, [valeurs_bat.get(source) for valeurs_bat in contributeurs])
        par_site[site] = valeurs

    # ── Par ligne ──
    vide = {entree.colonne: None for entree in entrees}
    sortie = {}

    def ecrire(ligne, cles_valeurs, porteuse_batiment, porteuse_site):
        colonnes = dict(vide)
        for cle, valeur in cles_valeurs.items():
            colonnes[par_cle[cle].colonne] = valeur
        colonnes[par_cle['ligne_porteuse_batiment'].colonne] = porteuse_batiment
        colonnes[par_cle['ligne_porteuse_site'].colonne] = porteuse_site
        sortie[ligne.id] = colonnes

    for site, cles in groupement.sites.items():
        lignes_du_site = groupement.lignes_du_site(site)
        porteuse_du_site = min(ligne.id for ligne in lignes_du_site)
        for cle in cles:
            lignes = groupement.batiments[cle]
            porteuse_du_batiment = min(ligne.id for ligne in lignes)
            melange = {**par_batiment[cle], **par_site[site]}
            for ligne in lignes:
                ecrire(ligne, melange,
                       ag.OUI if ligne.id == porteuse_du_batiment else ag.NON,
                       ag.OUI if ligne.id == porteuse_du_site else ag.NON)
            # Les lignes de scénario reprennent le même dictionnaire, mais ne
            # sont jamais porteuses : un filtre sur la porteuse ne doit pas
            # compter le bâtiment deux fois.
            for ligne in groupement.potentielles.get(cle, ()):
                ecrire(ligne, melange, ag.NON, ag.NON)

    # Ce qui ne se range pas est vidé, et non laissé tel quel.
    for ligne in groupement.sans_cle + groupement.orphelines:
        sortie[ligne.id] = dict(vide)

    return sortie
