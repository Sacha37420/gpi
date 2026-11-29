"""La matrice de portabilite : ce que les lecteurs courants rendent tous, ou non.

**C'est la regle fondatrice du lot, et elle vient de l'utilisateur** : le module
n'ecrit que ce que les lecteurs courants savent **tous** rendre. Ce qui n'est
porte que par certains est soit ecarte, soit livre avec sa degradation mesuree
et annoncee -- jamais presente comme acquis.

Trois moteurs couvrent l'essentiel du parc, et il faut raisonner par moteur et
non par lecteur : **PDFium** (Chrome, Edge et les derives Chromium), **PDF.js**
(Firefox) et le moteur proprietaire d'**Acrobat**. Une precision que le §3.1 du
lot presumait et que l'analyse a corrigee : il y a trois moteurs mais **quatre
applications**, parce qu'Edge partage PDFium avec Chrome sans partager sa
visionneuse. La moitie des lignes ci-dessous ne depend pas du moteur mais de
l'application qui l'embarque -- panneaux lateraux, bouton d'enregistrement,
interface de bascule.

**La colonne Acrobat est documentaire, sans exception.** Acrobat ne s'automatise
pas ici : ce qui le concerne est lu dans sa documentation, jamais constate. Un
verdict `socle` signifie donc « verifie a la source sur PDFium et PDF.js,
presume sur Acrobat », et le dire est un resultat -- affirmer qu'une
fonctionnalite marche dans Acrobat au seul motif qu'elle est dans la
specification serait exactement le defaut que cette matrice existe pour
empecher.

**`motif` est obligatoire sur toute capacite ecartee.** Un refus dont on ignore
la raison se represente trois mois plus tard, et quelqu'un le reouvre. C'est la
meme doctrine qu'`office_capabilities` : une reponse honnete comporte la liste
de ce qui n'est **pas** possible, avec sa raison.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Les trois verdicts, et il n'y en a pas d'autre.
#:
#: `socle` -- les trois moteurs la rendent, livrable sans reserve.
#: `degrade_annonce` -- rendue par certains, ignoree **sans dommage** par les
#:   autres. Livrable si et seulement si son absence ne casse rien : le document
#:   reste lisible et le module dit en clair ce qui sera perdu, et ou.
#: `ecartee` -- elle casse quelque part, ou n'a pas de comportement de repli.
VERDICTS = ("socle", "degrade_annonce", "ecartee")


@dataclass(frozen=True)
class Capacite:
    """Une ligne de la matrice, avec ce qui la rend verifiable."""

    identifiant: str
    famille: str
    intitule: str
    pdfium: str
    pdfjs: str
    #: Toujours documentaire : voir la docstring du module.
    acrobat: str
    verdict: str
    #: Obligatoire des que le verdict n'est pas `socle`. C'est ce qui empeche un
    #: refus de se representer trois mois plus tard sans sa raison.
    motif: str = ""
    #: Ce que le module doit **repeter a l'endroit ou la capacite est employee**,
    #: et non seulement dans la documentation generale.
    reserve: str = ""
    #: Ou la reponse a ete lue. Un fichier et une fonction, jamais « la
    #: specification » en general.
    source: str = ""
    #: Renseignements que l'analyse n'a pas pu etablir. Ils voyagent avec la
    #: capacite plutot que de disparaitre dans un rapport annexe.
    non_verifie: tuple[str, ...] = field(default_factory=tuple)


_NAVIGATION = (
    Capacite(
        identifiant="signets",
        famille="navigation",
        intitule="Signets hierarchiques (/Outlines)",
        pdfium="oui, panneau lateral dedie",
        pdfjs="oui, PDFOutlineViewer",
        acrobat="presume oui",
        verdict="socle",
        source="chrome/browser/resources/pdf/ (viewer_document_outline) ; pdf.js web/app.js",
    ),
    Capacite(
        identifiant="liens_internes",
        famille="navigation",
        intitule="Liens internes (/GoTo)",
        pdfium="oui, Form_DoGoToAction -> ScrollToPage",
        pdfjs="oui, LinkAnnotation + PDFLinkService",
        acrobat="presume oui",
        verdict="socle",
        source="pdfium_form_filler.cc ; pdf.js src/core/annotation.js",
    ),
    Capacite(
        identifiant="liens_externes",
        famille="navigation",
        intitule="Liens externes (/URI)",
        pdfium="oui, filtre par IsValidLink()",
        pdfjs="oui, externalLinkRel='noopener noreferrer nofollow'",
        acrobat="presume oui",
        verdict="socle",
        reserve=(
            "Toute URL ecrite dans le document apparait entiere dans la fenetre de "
            "validation, avec son hote. Un lien tronque a l'affichage est un lien "
            "approuve a l'aveugle."
        ),
        source="pdf_view_web_plugin.cc ; pdf.js web/app_options.js",
    ),
    Capacite(
        identifiant="ouverture_page",
        famille="navigation",
        intitule="Ouverture sur une page (/OpenAction vers une destination)",
        pdfium="oui, FORM_DoDocumentOpenAction",
        pdfjs="oui, openAction.dest -> initialBookmark",
        acrobat="presume oui",
        verdict="socle",
        reserve=(
            "Limitee a une destination de page : jamais une action. C'est l'interdit "
            "n°3, et il est tenu par la forme des outils."
        ),
        source="pdfium_engine.cc:1543 ; pdf.js web/app.js",
    ),
    Capacite(
        identifiant="page_mode",
        famille="navigation",
        intitule="Mode d'ouverture du panneau lateral (/PageMode)",
        pdfium="non : classe en « unsupported feature »",
        pdfjs="oui, apiPageModeToSidebarView",
        acrobat="presume oui",
        verdict="degrade_annonce",
        motif=(
            "Chrome lit /PageMode uniquement pour remonter une metrique "
            "DocumentHasUnsupportedFeature('Bookmarks') ; l'etat du panneau vient de "
            "localStorage. Son absence n'empeche rien : les signets restent "
            "atteignables par le panneau, que le lecteur ouvre lui-meme."
        ),
        reserve="Le panneau des signets ne s'ouvrira pas de lui-meme dans Chrome ni Edge.",
        source="pdfium_engine.cc:3606 ; pdf.js web/app.js",
    ),
    Capacite(
        identifiant="page_layout",
        famille="navigation",
        intitule="Disposition initiale des pages (/PageLayout)",
        pdfium="non : la vue deux pages est un reglage d'interface",
        pdfjs="oui, apiPageLayoutToViewerModes",
        acrobat="presume oui",
        verdict="degrade_annonce",
        motif=(
            "Aucune lecture de /PageLayout trouvee cote Chromium : la disposition y est "
            "un choix du lecteur, pas du document. L'ignorer ne casse rien."
        ),
        reserve="La disposition demandee ne s'appliquera pas dans Chrome ni Edge.",
        source="DocumentLayout::PageSpread ; pdf.js web/app.js",
    ),
    Capacite(
        identifiant="vignettes",
        famille="navigation",
        intitule="Vignettes de page embarquees (/Thumb)",
        pdfium="inutiles : Chrome rend ses propres vignettes",
        pdfjs="inutiles : PDFThumbnailViewer rend des canevas",
        acrobat="presume idem",
        verdict="ecartee",
        motif=(
            "Aucun des moteurs n'affiche les vignettes embarquees : tous les trois les "
            "rendent eux-memes. Les ecrire alourdirait le fichier sans que personne ne "
            "les voie jamais."
        ),
        source="viewer_thumbnail_bar ; pdf.js PDFThumbnailViewer",
    ),
)

_FORMULAIRES = (
    Capacite(
        identifiant="champ_texte",
        famille="formulaire",
        intitule="Champ texte et champ multiligne",
        pdfium="oui, apparence regeneree a chaque changement",
        pdfjs="oui, TextWidgetAnnotation",
        acrobat="presume oui",
        verdict="socle",
        source="cpdfsdk_interactiveform.cpp ; pdf.js annotation.js",
    ),
    Capacite(
        identifiant="case_a_cocher",
        famille="formulaire",
        intitule="Case a cocher et bouton radio",
        pdfium="oui, mais l'apparence n'est jamais regeneree",
        pdfjs="oui, ButtonWidgetAnnotation",
        acrobat="presume oui",
        verdict="socle",
        reserve=(
            "Les DEUX etats d'apparence sont ecrits -- l'etat coche et /Off -- et /AS "
            "designe l'un des deux. Avec un seul etat, PDFium ne peint pas le widget "
            "DU TOUT (cadre compris) et refuse d'en generer un de secours, parce qu'un "
            "/AP /N incomplet a l'air present."
        ),
        source="cpdf_annot.cpp GetAnnotAPInternal + ShouldGenerateAP",
    ),
    Capacite(
        identifiant="liste_deroulante",
        famille="formulaire",
        intitule="Liste deroulante et liste a choix multiples",
        pdfium="oui, AfterSelectionChange regenere l'apparence",
        pdfjs="oui, ChoiceWidgetAnnotation, ecrit /I",
        acrobat="presume oui",
        verdict="socle",
        reserve="/V et /I sont poses ensemble et coherents.",
        source="cpdfsdk_interactiveform.cpp ; pdf.js annotation.js",
    ),
    Capacite(
        identifiant="valeur_par_defaut",
        famille="formulaire",
        intitule="Valeur par defaut (/DV)",
        pdfium="/DV sert au ResetForm ; c'est /V qui s'affiche",
        pdfjs="retombe sur /DV quand /V est absent",
        acrobat="presume /V",
        verdict="degrade_annonce",
        motif=(
            "Les deux moteurs ne s'accordent pas sur ce qui s'affiche. Ecrire /V en "
            "plus de /DV rend la divergence sans consequence."
        ),
        reserve="/V est toujours ecrit en plus de /DV : sans lui, le champ est vide dans Chrome.",
        source="pdf.js annotation.js:1991-1994 (issue13823)",
    ),
    Capacite(
        identifiant="champ_obligatoire",
        famille="formulaire",
        intitule="Champ obligatoire (/Ff bit 2)",
        pdfium="decoratif : rien ne le verifie sans soumission",
        pdfjs="expose data.required a la couche d'annotations",
        acrobat="presume signale",
        verdict="degrade_annonce",
        motif=(
            "CheckRequiredFields n'est appele que depuis DoAction_SubmitForm. Comme "
            "l'interdit n°2 ferme toute soumission, rien ne verifiera jamais qu'un "
            "champ obligatoire a ete rempli."
        ),
        reserve=(
            "« Obligatoire » n'oblige personne ici : aucun lecteur ne bloquera un "
            "formulaire incomplet, puisque aucune soumission n'existe. La mention est "
            "une indication pour le lecteur humain."
        ),
        source="cpdf_interactiveform.cpp CheckRequiredFields",
    ),
    Capacite(
        identifiant="ordre_tabulation",
        famille="formulaire",
        intitule="Ordre de tabulation (/Tabs et ordre de /Annots)",
        pdfium="kStructure se contente de l'ordre du tableau /Annots",
        pdfjs="ordre du DOM de la couche d'annotations",
        acrobat="presume oui",
        verdict="degrade_annonce",
        motif=(
            "Le nom kStructure induit en erreur : sans /Tabs, PDFium tabule dans "
            "l'ordre de /Annots et non dans celui de la structure."
        ),
        reserve="/Tabs vaut S ET l'ordre de /Annots suit l'ordre declare : les deux, jamais l'un.",
        source="fpdfsdk/cpdfsdk_annotiterator.cpp GetTabOrder",
    ),
    Capacite(
        identifiant="enregistrement_rempli",
        famille="formulaire",
        intitule="Enregistrer un formulaire rempli",
        pdfium="oui, par le bouton « Telecharger »",
        pdfjs="oui, downloadOrSave()",
        acrobat="presume oui",
        verdict="socle",
        reserve=(
            "Le geste s'appelle « Telecharger », pas « Enregistrer ». Et Chrome "
            "N'AVERTIT PAS a la fermeture d'un onglet portant un formulaire rempli non "
            "telecharge : la saisie est perdue en silence. La consigne de renvoi est "
            "donc imprimee dans le document, en contenu de page."
        ),
        source="pdf_view_web_plugin.cc:2290-2337 ; pdf.js web/app.js downloadOrSave",
        non_verifie=(
            "Le mode de reecriture (incremental ou complet) n'a pas ete tranche : "
            "FPDF_SaveAsCopy est appele avec flags = 0.",
            "Edge partage PDFium mais pas la visionneuse de Chrome : son "
            "enregistrement d'un formulaire rempli n'est pas documente.",
        ),
    ),
    Capacite(
        identifiant="bouton_poussoir",
        famille="formulaire",
        intitule="Bouton poussoir",
        pdfium="rendu oui, utile non",
        pdfjs="idem",
        acrobat="idem",
        verdict="ecartee",
        motif=(
            "Un bouton n'a d'interet qu'avec une action, et toute action utile est "
            "interdite : script (n°1), soumission (n°2), lancement (n°2). Un bouton "
            "qui ne fait rien est un piege pour qui remplit le formulaire."
        ),
        source="interdits n°1 et n°2 du lot",
    ),
    Capacite(
        identifiant="champ_signature",
        famille="formulaire",
        intitule="Champ de signature (/Sig)",
        pdfium="non atteignable : exclu de la tabulation, aucune interface",
        pdfjs="editeur desactive hors build de test",
        acrobat="visualisation et validation seulement (Edge)",
        verdict="ecartee",
        motif=(
            "Chrome exclut les widgets de signature de son iterateur d'annotations, et "
            "PDF.js n'active son editeur qu'en build de test. Au-dela du rendu, un "
            "champ de signature n'a de sens qu'avec une infrastructure de certificats, "
            "que la passerelle n'a pas et ne doit pas avoir."
        ),
        source="fpdfsdk/cpdfsdk_annotiterator.cpp ; pdf.js web/app_options.js",
    ),
    Capacite(
        identifiant="formatage_valeur",
        famille="formulaire",
        intitule="Formatage automatique d'une valeur (date, monnaie)",
        pdfium="impossible sans script",
        pdfjs="idem",
        acrobat="idem",
        verdict="ecartee",
        motif=(
            "OnFormat exige une action /AA /F en JavaScript, ce que l'interdit n°1 "
            "ferme. Le format attendu se dit dans l'intitule du champ, pas dans du "
            "code execute chez le destinataire."
        ),
        source="interdit n°1 du lot",
    ),
    Capacite(
        identifiant="need_appearances",
        famille="formulaire",
        intitule="Deleguer les apparences au lecteur (NeedAppearances)",
        pdfium="regeneration seulement si /AP est absent",
        pdfjs="n'engendre rien a l'enregistrement quand le drapeau est vrai",
        acrobat="presume qu'il regenere",
        verdict="ecartee",
        motif=(
            "Les trois moteurs ne s'accordent ni sur l'obligation de regenerer, ni sur "
            "le moment. C'est le defaut le plus deroutant du format : un formulaire "
            "plein chez l'auteur et vide chez le destinataire. Le module genere donc "
            "les apparences, et la cle est bannie des octets produits."
        ),
        source="pdf.js annotation.js:2276-2291 ; cpdf_annotlist.cpp",
    ),
)

_STRUCTURE = (
    Capacite(
        identifiant="langue_document",
        famille="structure",
        intitule="Langue du document (/Lang)",
        pdfium="lue, GetDocumentLanguage",
        pdfjs="non verifie",
        acrobat="presume oui",
        verdict="socle",
        reserve="Toujours posee : elle coute une ligne et conditionne huit regles PDF/UA.",
        source="pdfium_engine.cc GetDocumentLanguage",
        non_verifie=("La lecture de /Lang par PDF.js n'a pas ete constatee a la source.",),
    ),
    Capacite(
        identifiant="intitule_accessible",
        famille="structure",
        intitule="Intitule accessible d'un champ (/TU)",
        pdfium="herite du /Parent sur 32 niveaux",
        pdfjs="NON herite : dict.get('TU') direct",
        acrobat="presume oui",
        verdict="degrade_annonce",
        motif=(
            "Les deux moteurs divergent sur l'heritage. PDF.js lit /TU directement sur "
            "l'annotation, alors que le meme constructeur emploie getInheritableProperty "
            "pour /V et /FT. Un groupe de boutons radio dont seul le parent porte /TU "
            "est donc MUET dans Firefox -- tout en etant conforme a la norme, qui "
            "accepte « /TU sur le champ OU /Alt sur les widgets »."
        ),
        reserve=(
            "/TU est pose sur CHAQUE widget, jamais sur le seul champ parent. C'est "
            "plus strict que la norme, et c'est ce qui rend le formulaire utilisable "
            "dans Firefox."
        ),
        source="cpdf_formfield.cpp GetFieldAttrRecursive ; pdf.js annotation.js:1996",
        non_verifie=(
            "Ce que la couche d'annotations de PDF.js met dans aria-label quand "
            "alternativeText est vide n'a pas ete lu.",
            "Le chemin depuis le moteur jusqu'a l'arbre d'accessibilite n'est etabli "
            "dans aucun des deux : le moteur expose, le lecteur d'ecran annonce.",
        ),
    ),
    Capacite(
        identifiant="arbre_de_structure",
        famille="structure",
        intitule="Arbre de structure et balisage (/StructTreeRoot, /MarkInfo)",
        pdfium="lu et expose",
        pdfjs="lu",
        acrobat="presume oui",
        verdict="degrade_annonce",
        motif=(
            "Les moteurs le lisent, mais ce lot ne le produit pas : le balisage "
            "accessible n'est pas un objectif, et la bibliotheque retenue n'offre que "
            "des emplacements vides. Ecrire un arbre incomplet serait pire que pas "
            "d'arbre -- il ferait croire a une conformite absente."
        ),
        reserve=(
            "Le document n'est PAS balise. Pour une diffusion soumise au RGAA, le "
            "critere 13.3 offre trois sorties equivalentes, dont une version HTML "
            "accessible du meme contenu -- que la passerelle sait composer."
        ),
        source="pdfium_engine.cc:1866-1880 ; decision d'arbitrage du lot",
    ),
    Capacite(
        identifiant="identifiant_pdf_ua",
        famille="structure",
        intitule="Declaration de conformite PDF/UA (pdfuaid:part)",
        pdfium="sans objet",
        pdfjs="sans objet",
        acrobat="sans objet",
        verdict="ecartee",
        motif=(
            "Les validateurs ne verifient que la PRESENCE et la SYNTAXE de cette "
            "declaration, jamais qu'elle est tenue : la machine controle que la "
            "promesse est bien formulee. La poser sans produire l'arbre serait une "
            "affirmation fausse que rien ne contredirait. Le module dit a la place ce "
            "qui manquerait pour la poser."
        ),
        source="profil PDF/UA-1 de veraPDF, regles 5.1 et 5.2",
    ),
)

_CONTENU = (
    Capacite(
        identifiant="pieces_jointes",
        famille="contenu",
        intitule="Pieces jointes (/EmbeddedFiles)",
        pdfium="oui, panneau dedie",
        pdfjs="oui, PDFAttachmentViewer",
        acrobat="presume oui",
        verdict="degrade_annonce",
        motif="Les deux moteurs lisibles offrent une interface d'extraction ; Edge n'est pas verifie.",
        reserve=(
            "Un lecteur au moins pourrait ne pas proposer d'extraire la piece jointe. "
            "Ce qui doit etre lu ne s'y met pas."
        ),
        source="viewer_attachment_bar ; pdf.js PDFAttachmentViewer",
        non_verifie=("L'existence d'un panneau de pieces jointes dans Edge.",),
    ),
    Capacite(
        identifiant="calques",
        famille="contenu",
        intitule="Calques / contenu optionnel (/OCProperties)",
        pdfium="rendus, mais AUCUNE interface pour les basculer",
        pdfjs="oui, PDFLayerViewer",
        acrobat="presume oui",
        verdict="ecartee",
        motif=(
            "Un calque que le lecteur majoritaire ne sait pas montrer est du contenu "
            "cache : le destinataire ne saura jamais qu'il existe, et ne pourra pas "
            "l'afficher. C'est l'inverse d'un document qui dit ce qu'il contient."
        ),
        source="chrome/browser/resources/pdf/BUILD.gn (aucun composant de calque)",
    ),
    Capacite(
        identifiant="permissions",
        famille="contenu",
        intitule="Permissions de document (/P : interdire l'impression, la copie)",
        pdfium="appliquees",
        pdfjs="IGNOREES par defaut (enablePermissions: false)",
        acrobat="presume appliquees",
        verdict="ecartee",
        motif=(
            "Firefox les ignore par defaut. Les presenter comme une protection serait "
            "un mensonge : elles n'empechent rien chez une part importante des "
            "lecteurs, et elles donnent a l'auteur un sentiment de controle qu'il n'a "
            "pas. Un document qui ne doit pas etre copie ne se diffuse pas en PDF."
        ),
        source="pdf.js web/app_options.js enablePermissions",
    ),
    Capacite(
        identifiant="transitions",
        famille="contenu",
        intitule="Transitions de page en mode diaporama (/Trans)",
        pdfium="aucune trace",
        pdfjs="aucune trace",
        acrobat="presume oui",
        verdict="ecartee",
        motif=(
            "Aucun des deux moteurs verifiables n'en porte de trace. Une capacite "
            "rendue par le seul Acrobat est une capacite qui a l'air de marcher chez "
            "celui qui l'a fabriquee et nulle part ailleurs."
        ),
        source="absence de trace cote Chromium et pdf.js",
    ),
    Capacite(
        identifiant="xfa",
        famille="contenu",
        intitule="Formulaire XFA",
        pdfium="desactive en dur (xfa_disabled = true)",
        pdfjs="prise en charge partielle",
        acrobat="oui",
        verdict="ecartee",
        motif=(
            "Chromium desactive XFA a la compilation et Microsoft ecrit que XFA « isn't "
            "supported in Microsoft Edge » : les lecteurs majoritaires affichent un "
            "bandeau d'erreur a la place du document. Le module n'ecrit que de "
            "l'AcroForm. Confirme par une source normative : PDF/UA interdit les "
            "formulaires XFA dynamiques."
        ),
        source="pdfium_form_filler.cc ; learn.microsoft.com/deployedge/microsoft-edge-pdf",
    ),
    Capacite(
        identifiant="javascript",
        famille="contenu",
        intitule="JavaScript de document ou de champ",
        pdfium="execute (V8 active)",
        pdfjs="execute dans un bac a sable",
        acrobat="execute",
        verdict="ecartee",
        motif=(
            "Trois comportements pour une meme cle, et surtout : c'est du code execute "
            "chez le destinataire, invisible dans une fenetre de validation. Il echoue "
            "aux deux regles du lot a la fois."
        ),
        source="InitializeSDK(enable_v8=true) ; pdf.js enableScripting",
    ),
    Capacite(
        identifiant="soumission",
        famille="contenu",
        intitule="Action de soumission (/SubmitForm, /Launch, /GoToR)",
        pdfium="un VRAI POST reseau",
        pdfjs="pris en charge",
        acrobat="pris en charge",
        verdict="ecartee",
        motif=(
            "Chromium implemente la soumission par une requete POST reelle : "
            "request.method = 'POST', request.body = data. Ce serait exactement le "
            "canal de sortie que web_fetch refuse d'etre en restant GET seul, deguise "
            "en document. Les reponses se recuperent par le fichier rempli que le "
            "destinataire renvoie -- c'est moins commode, et c'est le prix."
        ),
        source="pdf_view_web_plugin.cc:1394-1411 SubmitForm",
    ),
    Capacite(
        identifiant="richmedia",
        famille="contenu",
        intitule="RichMedia, 3D, U3D",
        pdfium="aucune trace",
        pdfjs="annotation instanciee au parsing, non rendue",
        acrobat="partiellement",
        verdict="ecartee",
        motif=(
            "Vestiges de l'ere Flash, rendus par aucun des moteurs verifiables. Une "
            "figure se pose en image ou en graphique natif, pas en objet multimedia."
        ),
        source="absence de trace cote Chromium",
    ),
)

#: La matrice complete, dans l'ordre ou elle se lit.
CAPACITES: tuple[Capacite, ...] = _NAVIGATION + _FORMULAIRES + _STRUCTURE + _CONTENU


def par_identifiant(identifiant: str) -> Capacite | None:
    """La capacite portant cet identifiant, ou None."""
    for capacite in CAPACITES:
        if capacite.identifiant == identifiant:
            return capacite
    return None


def reserve_pour(identifiant: str) -> str:
    """Reserve a repeter la ou la capacite est employee, vide s'il n'y en a pas.

    Le §3.5 du lot l'exige : une capacite « degrade annonce » se signale a
    l'endroit ou elle est employee, pas seulement dans la documentation
    generale. Poser une piece jointe doit rappeler, au moment ou on la pose,
    qu'un lecteur au moins ne propose pas de l'extraire.
    """
    capacite = par_identifiant(identifiant)
    return capacite.reserve if capacite else ""


def verdicts_par_famille() -> dict[str, dict[str, int]]:
    """Comptes par famille et par verdict, pour que le catalogue se resume."""
    comptes: dict[str, dict[str, int]] = {}
    for capacite in CAPACITES:
        famille = comptes.setdefault(capacite.famille, dict.fromkeys(VERDICTS, 0))
        famille[capacite.verdict] += 1
    return comptes


def ce_qui_n_est_pas_possible() -> list[dict[str, str]]:
    """Les capacites ecartees, chacune avec sa raison.

    `office_capabilities` est le modele : une reponse honnete comporte la liste
    de ce qui n'est **pas** possible, avec sa raison. Sans elle, un agent essaie,
    echoue, et conclut a une panne la ou il s'agit d'un refus delibere.
    """
    return [
        {
            "identifiant": c.identifiant,
            "intitule": c.intitule,
            "famille": c.famille,
            "motif": c.motif,
            "source": c.source,
        }
        for c in CAPACITES
        if c.verdict == "ecartee"
    ]


__all__ = [
    "CAPACITES",
    "VERDICTS",
    "Capacite",
    "ce_qui_n_est_pas_possible",
    "par_identifiant",
    "reserve_pour",
    "verdicts_par_famille",
]
