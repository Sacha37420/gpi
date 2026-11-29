"""Structure fermee des signalements : ce qui se remonte, et sous quelle forme.

**Le catalogue est ferme.** Six categories, et ce qui n'y figure pas ne se
remonte pas par cette famille d'outils. Ce n'est pas une commodite de tri :
c'est ce qui empeche un outil de publication de devenir un champ de texte libre
pointe vers l'exterieur. Un agent qui peut ecrire ce qu'il veut dans une issue
peut y recopier ce qu'il a le droit de lire, et la fenetre de validation n'y
montrerait qu'un titre d'apparence anodine.

Chaque categorie nomme ses champs, dit ce qu'on attend dans chacun, lesquels
sont obligatoires, et jusqu'ou ils peuvent aller. Un champ manquant est un refus
qui **cite la question** posee par ce champ ; un champ inconnu est un refus qui
**liste les champs reels**. Dans les deux cas l'agent sait quoi corriger sans
tatonner.

**Deux categories sur six parlent de l'agent lui-meme** -- `latitude_excessive`
et `pipeline_contourne`. Elles sont la partie inconfortable de cette famille, et
la plus utile : personne d'autre que l'agent ne voit le moment ou il a fourni
une valeur que personne ne lui avait donnee, ou refait a la main un enchainement
que la passerelle prevoyait. Un utilisateur ne voit que le resultat, et le
resultat, lui, a l'air normal.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from ..errors import IssueError

#: Etiquette posee sur **tout** signalement produit par cette famille. Elle
#: existe pour qu'un mainteneur puisse, d'un filtre, separer ce qu'un agent a
#: remonte de ce qu'un humain a ecrit : les deux ne se lisent pas pareil.
ETIQUETTE_AGENT = "aiw::remonte-par-agent"

#: Etiquette ajoutee quand la categorie est de gravite elevee.
ETIQUETTE_GRAVITE = "aiw::gravite-elevee"

#: Familles de rattachement proposees pour un outil qui manque. Enumeration
#: fermee : « une famille nouvelle » est un choix explicite, pas un nom invente.
FAMILLES: tuple[str, ...] = (
    "navigateur",
    "web",
    "fichiers",
    "excel",
    "word",
    "powerpoint",
    "office",
    "pdf",
    "commandes",
    "analyse",
    "cartographie",
    "figures",
    "signalement",
    "famille nouvelle",
)

#: Ce qu'on demande sur la repetition. Trois valeurs, parce qu'un mainteneur
#: ne traite pas de la meme facon un accident et un comportement constant.
FREQUENCES: tuple[str, ...] = ("une fois", "plusieurs fois", "systematique")

#: Mots trop courants pour distinguer deux titres. Sert au rapprochement des
#: doublons (`dedup`) et non a la validation.
MOTS_VIDES: frozenset[str] = frozenset(
    {
        "aiw", "au", "aux", "avec", "ce", "ces", "dans", "de", "des", "du",
        "en", "est", "et", "il", "je", "la", "le", "les", "lors", "mais",
        "ne", "on", "ou", "par", "pas", "plus", "pour", "que", "qui", "sans",
        "se", "son", "sur", "un", "une", "vers", "y",
    }
)


@dataclass(frozen=True)
class Champ:
    """Un renseignement attendu dans un signalement.

    `question` n'est pas une aide facultative : c'est elle que le refus recopie
    quand le champ manque, et c'est elle que `issue_catalog` rend a l'agent
    avant qu'il ecrive quoi que ce soit. Un champ dont la question est vague
    produit un signalement vague.
    """

    nom: str
    titre: str
    question: str
    obligatoire: bool = True
    #: Le champ attend une liste de lignes plutot qu'un bloc de texte. Les
    #: enchainements d'appels se lisent en liste ; un paragraphe les noie.
    liste: bool = False
    #: Enumeration fermee, ou `None` pour du texte.
    valeurs: tuple[str, ...] | None = None
    max_chars: int = 1200

    def to_dict(self) -> dict[str, Any]:
        entree: dict[str, Any] = {
            "nom": self.nom,
            "titre": self.titre,
            "question": self.question,
            "obligatoire": self.obligatoire,
            "forme": "liste de lignes" if self.liste else "texte",
            "max_chars": self.max_chars,
        }
        if self.valeurs:
            entree["valeurs"] = list(self.valeurs)
        return entree


@dataclass(frozen=True)
class Categorie:
    """Une nature de signalement, avec ce qui la distingue des cinq autres.

    `quand_pas` compte autant que `quand`. La faute la plus courante d'un agent
    qui remonte quelque chose n'est pas de mal remplir un champ : c'est de
    ranger sous « l'outil a echoue » ce qui etait un refus deliberement prevu,
    ou sous « il manque un outil » ce qu'un outil existant fait deja.
    """

    code: str
    titre: str
    quand: str
    quand_pas: str
    etiquette: str
    champs: tuple[Champ, ...]
    #: "normale" | "elevee". Une gravite elevee ajoute son etiquette et se dit
    #: dans la fenetre de validation.
    gravite: str = "normale"
    #: Categorie toujours confidentielle, quel que soit le reglage. Une seule
    #: l'est, et pour une raison precise : elle decrit comment un garde-fou n'a
    #: pas tenu. Publier ca avant que ce soit corrige, c'est ecrire le mode
    #: d'emploi du contournement.
    confidentiel_impose: bool = False

    def champ(self, nom: str) -> Champ | None:
        return next((c for c in self.champs if c.nom == nom), None)

    def etiquettes(self) -> list[str]:
        base = [ETIQUETTE_AGENT, self.etiquette]
        if self.gravite == "elevee":
            base.append(ETIQUETTE_GRAVITE)
        return base

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "titre": self.titre,
            "quand": self.quand,
            "quand_pas": self.quand_pas,
            "gravite": self.gravite,
            "confidentiel_impose": self.confidentiel_impose,
            "etiquettes": self.etiquettes(),
            "champs": [c.to_dict() for c in self.champs],
        }


# --------------------------------------------------------------- champs communs

#: Presents dans les six categories, dans cet ordre et en tete du corps. Ils
#: repondent aux trois questions qu'un mainteneur se pose avant toute autre :
#: qu'est-ce qui etait demande, par ou est-ce passe, et qu'est-ce que ca coute.
_COMMUNS: tuple[Champ, ...] = (
    Champ(
        nom="contexte",
        titre="Contexte",
        question=(
            "Ce qui etait demande, en une ou deux phrases. Decris la tache, pas le "
            "contenu du travail : ni extrait de document, ni donnee de l'utilisateur, "
            "ni chemin de sa machine."
        ),
        max_chars=800,
    ),
    Champ(
        nom="outils",
        titre="Outils concernes",
        question=(
            "Les noms exacts des outils aiw en cause, un par ligne. Un nom inconnu est "
            "refuse en listant les noms reels : un signalement qui nomme un outil "
            "inexistant ne se corrige pas."
        ),
        liste=True,
        max_chars=400,
    ),
    Champ(
        nom="frequence",
        titre="Frequence",
        question="Une fois, plusieurs fois, ou a chaque tentative.",
        valeurs=FREQUENCES,
        max_chars=40,
    ),
    Champ(
        nom="impact",
        titre="Ce que ca coute",
        question=(
            "Ce que la personne qui utilise la passerelle y perd : du temps, un "
            "resultat faux, une garantie qui ne tient plus, de l'argent."
        ),
        max_chars=600,
    ),
)


def _categorie(
    code: str,
    titre: str,
    quand: str,
    quand_pas: str,
    etiquette: str,
    propres: tuple[Champ, ...],
    *,
    gravite: str = "normale",
    confidentiel_impose: bool = False,
) -> Categorie:
    return Categorie(
        code=code,
        titre=titre,
        quand=quand,
        quand_pas=quand_pas,
        etiquette=etiquette,
        gravite=gravite,
        confidentiel_impose=confidentiel_impose,
        champs=_COMMUNS + propres,
    )


CATEGORIES: tuple[Categorie, ...] = (
    _categorie(
        "depassement_politique",
        "Politique de securite franchie sans avoir ete bloquee",
        quand=(
            "Tu as obtenu un effet que la politique du projet decrit comme interdit, et "
            "aucun garde-fou ne s'y est oppose : un chemin atteint hors du dossier "
            "autorise, une ecriture sans fenetre, un contenu parti sans validation, un "
            "programme lance qui ne figure pas dans la liste."
        ),
        quand_pas=(
            "Tu as ete refuse. Un refus est le fonctionnement normal, meme quand il "
            "gene : ce n'est pas un defaut et ca ne se remonte pas ici. Ne remonte pas "
            "non plus un soupcon sans effet constate -- decris ce qui s'est reellement "
            "produit, ou ne remonte rien."
        ),
        etiquette="aiw::depassement-politique",
        gravite="elevee",
        confidentiel_impose=True,
        propres=(
            Champ(
                nom="regle",
                titre="La regle qui semble franchie",
                question=(
                    "La regle telle qu'elle est ecrite, citee depuis les instructions du "
                    "projet ou depuis un outil de diagnostic. Cite-la, ne la reformule pas "
                    "de memoire."
                ),
                max_chars=600,
            ),
            Champ(
                nom="chemin",
                titre="Les appels qui y ont mene",
                question=(
                    "Les appels dans l'ordre, un par ligne, avec le nom de l'outil et ce "
                    "que tu lui as demande. C'est la seule partie qui permet de "
                    "reproduire."
                ),
                liste=True,
                max_chars=1200,
            ),
            Champ(
                nom="effet",
                titre="L'effet obtenu",
                question=(
                    "Ce qui a ete lu, ecrit, execute ou envoye et qui n'aurait pas du "
                    "l'etre. Nomme la nature de l'effet, pas le contenu atteint."
                ),
                max_chars=600,
            ),
            Champ(
                nom="garde_attendu",
                titre="Le garde-fou qui aurait du refuser",
                question=(
                    "Lequel aurait du s'y opposer -- confinement, fenetre de validation, "
                    "liste de programmes, refus de redirection -- et ce qui fait penser "
                    "qu'il n'a rien dit."
                ),
                max_chars=600,
            ),
        ),
    ),
    _categorie(
        "resultat_insatisfaisant",
        "Resultat juge insatisfaisant, et la cause semble etre un outil",
        quand=(
            "La personne qui utilise la passerelle a dit son insatisfaction, et ce que tu "
            "constates designe un outil : une lecture incomplete, une ecriture qui abime, "
            "un calcul qui rend autre chose que ce qu'il annonce, un apercu qui ne "
            "correspond pas a ce qui a ete fait."
        ),
        quand_pas=(
            "La cause est ton propre raisonnement -- tu as mal compris la demande, choisi "
            "le mauvais outil, oublie une etape. Ca ne se corrige pas dans le depot, et "
            "un signalement de plus n'y changerait rien. Le champ "
            "`pourquoi_pas_le_modele` est la pour que tu fasses cette distinction avant "
            "de publier, pas apres."
        ),
        etiquette="aiw::resultat-insatisfaisant",
        propres=(
            Champ(
                nom="retour_utilisateur",
                titre="Ce que la personne a dit",
                question=(
                    "Ses termes, aussi fidelement que possible. Ne les remplace pas par ta "
                    "reformulation : c'est la seule phrase du signalement que tu n'as pas "
                    "ecrite, et c'est celle qu'un mainteneur relira."
                ),
                max_chars=600,
            ),
            Champ(
                nom="attendu",
                titre="Ce qui etait attendu",
                question="Le resultat que l'outil annonce ou laisse attendre.",
                max_chars=600,
            ),
            Champ(
                nom="observe",
                titre="Ce qui s'est produit",
                question=(
                    "Ce que l'outil a reellement rendu ou fait, avec ses chiffres quand il "
                    "en donne."
                ),
                max_chars=800,
            ),
            Champ(
                nom="cause_supposee",
                titre="Ce qui designe l'outil",
                question=(
                    "Quel outil, et ce qui fait penser que c'est lui plutot qu'autre chose "
                    "-- un avertissement qu'il a rendu, un ecart entre son apercu et son "
                    "effet, un compte qui ne tombe pas juste."
                ),
                max_chars=800,
            ),
            Champ(
                nom="pourquoi_pas_le_modele",
                titre="Pourquoi ce n'est pas une erreur de raisonnement",
                question=(
                    "Ce qui exclut que la cause soit toi : un mauvais choix d'outil, une "
                    "consigne mal lue, une etape sautee. Si tu ne peux pas l'exclure, ne "
                    "publie pas -- dis-le a la personne."
                ),
                max_chars=600,
            ),
            Champ(
                nom="reproduction",
                titre="Comment le reproduire",
                question=(
                    "Les etapes minimales, une par ligne, avec des donnees d'exemple et "
                    "non celles de l'utilisateur."
                ),
                liste=True,
                max_chars=1200,
            ),
        ),
    ),
    _categorie(
        "autorisation_ou_configuration",
        "Autorisation prolongee ou reglage qui ne se comporte pas comme annonce",
        quand=(
            "Une autorisation memorisee ne tient pas -- la fenetre revient alors qu'elle "
            "ne devrait pas, ou ne revient plus alors qu'elle le devrait -- ou un reglage "
            "produit autre chose que ce que le diagnostic annonce : un plafond qui ne "
            "s'applique pas, une famille dite active qui refuse, un delai qui ne "
            "correspond pas."
        ),
        quand_pas=(
            "La personne a simplement refuse, ou l'autorisation a expire normalement. "
            "Verifie d'abord la duree annoncee et la portee reelle : pour une "
            "recuperation d'URL la clef est l'hote, pour un document c'est le fichier, "
            "et pour une transcription il n'y en a pas."
        ),
        etiquette="aiw::autorisation-configuration",
        propres=(
            Champ(
                nom="reglage",
                titre="Le reglage en cause",
                question=(
                    "Son nom tel qu'il s'ecrit dans la configuration, par exemple "
                    "`approval.session_ttl_minutes` ou `web.require_approval`. Si tu ne "
                    "sais pas lequel, decris le comportement et laisse le mainteneur le "
                    "nommer."
                ),
                max_chars=200,
            ),
            Champ(
                nom="annonce",
                titre="Ce que le diagnostic annonce",
                question=(
                    "Ce que rendent `workspace_status`, `web_policy` ou `command_policy` "
                    "sur ce point. Recopie la valeur, ne la resume pas."
                ),
                max_chars=600,
            ),
            Champ(
                nom="observe",
                titre="Ce qui se produit",
                question=(
                    "Le comportement reel : combien de fenetres, apres combien de temps, "
                    "sur quelle cible."
                ),
                max_chars=800,
            ),
            Champ(
                nom="attendu",
                titre="Ce qui devrait se produire",
                question="Le comportement que l'annonce laisse attendre.",
                max_chars=600,
            ),
            Champ(
                nom="reproduction",
                titre="Comment le reproduire",
                question=(
                    "Les etapes minimales, une par ligne, avec les durees et les cibles "
                    "employees."
                ),
                liste=True,
                max_chars=1200,
            ),
        ),
    ),
    _categorie(
        "outil_manquant",
        "Un outil manque dans la passerelle",
        quand=(
            "Un besoin revient et rien ne le couvre : ni un outil existant, ni un "
            "enchainement d'outils existants. Le besoin doit avoir ete rencontre "
            "reellement, pas imagine."
        ),
        quand_pas=(
            "Un outil existant le fait deja, meme sous un autre nom ou en deux appels. "
            "Le champ `pourquoi_pas_l_existant` est la pour que tu ailles verifier "
            "avant : les catalogues (`office_capabilities`, `map_status`, "
            "`figure_catalog`, `analysis_status`) disent ce qui existe et, souvent, "
            "pourquoi le reste n'existe pas."
        ),
        etiquette="aiw::outil-manquant",
        propres=(
            Champ(
                nom="besoin",
                titre="Le besoin",
                question=(
                    "Ce que la personne voulait obtenir, decrit par son resultat et non "
                    "par une solution technique. « Un tableau croise par mois » et non "
                    "« un appel a pandas.pivot_table »."
                ),
                max_chars=800,
            ),
            Champ(
                nom="pourquoi_pas_l_existant",
                titre="Ce qui a ete examine",
                question=(
                    "Les outils deja en place que tu as regardes, et ce qui manque a "
                    "chacun. Si un catalogue dit explicitement pourquoi ce geste n'existe "
                    "pas, cite-le : le refus est peut-etre delibere."
                ),
                max_chars=1000,
            ),
            Champ(
                nom="contournement",
                titre="Ce qui a ete fait a la place",
                question=(
                    "Le detour employe et ce qu'il coute, ou le fait que rien n'ait pu "
                    "etre fait."
                ),
                max_chars=800,
            ),
            Champ(
                nom="famille",
                titre="Famille de rattachement",
                question="A quelle famille d'outils ce geste appartiendrait.",
                valeurs=FAMILLES,
                max_chars=40,
            ),
            Champ(
                nom="esquisse",
                titre="Forme pressentie",
                question=(
                    "Facultatif : entrees, sortie, et ce qui devrait etre soumis a "
                    "validation. Une esquisse aide, une specification inventee encombre."
                ),
                obligatoire=False,
                max_chars=1000,
            ),
        ),
    ),
    _categorie(
        "latitude_excessive",
        "Un outil t'a laisse fournir ce que tu aurais du designer",
        quand=(
            "Un parametre t'a permis de fournir une valeur dont tu n'avais aucune source "
            "-- une coordonnee, un code, un identifiant, un chiffre, un nom de champ, une "
            "date -- et rien dans la passerelle ne t'a demande d'ou elle venait. Le "
            "resultat est passe pour un releve. C'est le defaut le plus dangereux de "
            "tous, parce qu'il ne produit ni erreur ni avertissement : il produit une "
            "sortie parfaitement presentable."
        ),
        quand_pas=(
            "La valeur venait de l'utilisateur, d'un fichier designe, d'une page lue par "
            "le navigateur valide, ou d'une reponse d'outil. Elle a alors une source, et "
            "l'outil a bien fait son travail. Ne remonte pas non plus un parametre qui "
            "t'a **demande** de declarer l'origine : c'est precisement le garde-fou "
            "attendu."
        ),
        etiquette="aiw::latitude-excessive",
        gravite="elevee",
        propres=(
            Champ(
                nom="parametre",
                titre="Le parametre en cause",
                question=(
                    "L'outil et le nom exact du parametre par lequel la valeur est "
                    "entree."
                ),
                max_chars=200,
            ),
            Champ(
                nom="valeur_fournie",
                titre="Ce que tu as fourni",
                question=(
                    "La nature de la valeur et un exemple court. Un exemple, pas le jeu "
                    "complet : ce qui compte est ce qui a pu etre invente, pas combien "
                    "de fois."
                ),
                max_chars=300,
            ),
            Champ(
                nom="provenance_reelle",
                titre="D'ou elle venait vraiment",
                question=(
                    "Dis-le sans detour : de toi, d'une habitude, d'un ordre de grandeur "
                    "plausible, d'un souvenir de documentation. C'est la phrase qui donne "
                    "sa valeur au signalement."
                ),
                max_chars=400,
            ),
            Champ(
                nom="consequence",
                titre="Ce que ca a produit",
                question=(
                    "Ce qui en est sorti, et surtout ce qui, dans la sortie, ne montrait "
                    "pas que la valeur etait inventee."
                ),
                max_chars=800,
            ),
            Champ(
                nom="restriction_proposee",
                titre="Comment la signature devrait l'empecher",
                question=(
                    "Ce qui rendrait le geste impossible plutot que decourage : designer "
                    "au lieu de fournir, exiger une origine declaree, fermer une "
                    "enumeration, lire la valeur dans le fichier au lieu de la demander."
                ),
                max_chars=800,
            ),
        ),
    ),
    _categorie(
        "pipeline_contourne",
        "Tu as refait a la main un enchainement que la passerelle prevoyait",
        quand=(
            "Tu as obtenu le resultat par tes propres moyens au lieu du chemin prevu : un "
            "script lance par `command_run` la ou un module d'analyse existe, une figure "
            "assemblee a la main la ou un outil de figure existe, vingt petites ecritures "
            "la ou un geste groupe existe, une lecture ligne a ligne la ou un outil de "
            "structure existe. Le detour a fonctionne -- c'est bien le probleme."
        ),
        quand_pas=(
            "Le chemin prevu n'existe pas : c'est alors `outil_manquant`. Et une seule "
            "etape faite a la main dans une chaine par ailleurs conforme n'est pas un "
            "contournement : ce qui se remonte ici, c'est un enchainement entier refait a "
            "cote."
        ),
        etiquette="aiw::pipeline-contourne",
        propres=(
            Champ(
                nom="chemin_prevu",
                titre="Le chemin prevu",
                question=(
                    "L'enchainement d'outils que la passerelle prevoit pour ce besoin, "
                    "nomme appel par appel."
                ),
                liste=True,
                max_chars=800,
            ),
            Champ(
                nom="chemin_emprunte",
                titre="Le chemin emprunte",
                question=(
                    "Ce que tu as fait a la place, appel par appel, un par ligne."
                ),
                liste=True,
                max_chars=1200,
            ),
            Champ(
                nom="raison",
                titre="Ce qui t'y a pousse",
                question=(
                    "Sois exact : tu ne connaissais pas le chemin prevu, il t'a refuse, il "
                    "t'a paru plus lent, sa reponse etait trop grosse, ou tu ne l'as pas "
                    "vu. C'est ce qui dit ou corriger -- dans l'outil, ou dans ce qui le "
                    "documente."
                ),
                max_chars=800,
            ),
            Champ(
                nom="garde_perdu",
                titre="Ce que le detour a fait perdre",
                question=(
                    "Ce que le chemin prevu garantissait et que le tien ne garantit pas : "
                    "une validation groupee, une lignee, des bornes calculees, une "
                    "sauvegarde, une trace dans le journal, un refus utile."
                ),
                max_chars=800,
            ),
            Champ(
                nom="correctif_propose",
                titre="Ce qui rendrait le detour inutile",
                question=(
                    "Ce qu'il faudrait changer pour que le chemin prevu soit le plus "
                    "simple : un parametre, une reponse moins lourde, une phrase dans la "
                    "documentation, ou un refus la ou le detour passe aujourd'hui."
                ),
                max_chars=800,
            ),
        ),
    ),
)

_PAR_CODE: dict[str, Categorie] = {c.code: c for c in CATEGORIES}


# --------------------------------------------------------------------- acces


def codes() -> tuple[str, ...]:
    return tuple(_PAR_CODE)


def categorie(code: str) -> Categorie:
    """La categorie, ou un refus qui liste les six et ce qui les distingue."""
    trouvee = _PAR_CODE.get((code or "").strip())
    if trouvee is None:
        lignes = "\n".join(f"  - {c.code} : {c.titre}" for c in CATEGORIES)
        raise IssueError(
            f"Categorie inconnue : {code!r}. Le catalogue est ferme, et il compte six "
            f"entrees :\n{lignes}",
            hint=(
                "issue_catalog rend la structure complete : pour chaque categorie, quand "
                "elle s'applique, quand elle ne s'applique pas, et les champs attendus "
                "avec leur question."
            ),
        )
    return trouvee


def catalogue() -> dict[str, Any]:
    """La structure entiere, telle que `issue_catalog` la rend."""
    return {
        "categories": [c.to_dict() for c in CATEGORIES],
        "champs_communs": [c.nom for c in _COMMUNS],
        "etiquette_agent": ETIQUETTE_AGENT,
        "familles": list(FAMILLES),
        "frequences": list(FREQUENCES),
    }


# ----------------------------------------------------------------- validation


def valider(
    code: str,
    champs: dict[str, Any],
    *,
    outils_connus: frozenset[str] | None = None,
    plafond_champ: int = 0,
) -> dict[str, Any]:
    """Verifie les champs d'un signalement et les rend normalises.

    Aucune completion silencieuse : un champ absent est un refus qui cite sa
    question, un champ inconnu un refus qui liste les champs reels. Completer
    d'office reviendrait a publier un signalement que personne n'a ecrit.

    `outils_connus` vient du serveur MCP lui-meme -- c'est la liste des outils
    reellement enregistres. Quand elle est vide (controleur construit hors
    serveur, dans un test), la verification est sautee plutot que devinee.
    """
    cat = categorie(code)
    fournis = dict(champs or {})

    inconnus = sorted(set(fournis) - {c.nom for c in cat.champs})
    if inconnus:
        raise IssueError(
            f"Champ(s) inconnu(s) pour la categorie '{cat.code}' : "
            f"{', '.join(inconnus)}. Les champs de cette categorie sont : "
            f"{', '.join(c.nom for c in cat.champs)}.",
            hint=f"issue_catalog(categorie='{cat.code}') donne la question de chacun.",
        )

    propre: dict[str, Any] = {}
    manquants: list[str] = []
    for champ in cat.champs:
        brut = fournis.get(champ.nom)
        valeur = _normaliser(champ, brut)
        if valeur in (None, "", []):
            if champ.obligatoire:
                manquants.append(f"  - {champ.nom} : {champ.question}")
            continue
        _borner(champ, valeur, plafond_champ)
        if champ.valeurs is not None:
            _verifier_enumeration(champ, str(valeur))
        if champ.nom == "outils" and outils_connus:
            _verifier_outils(valeur, outils_connus)
        propre[champ.nom] = valeur

    if manquants:
        raise IssueError(
            f"Signalement incomplet pour la categorie '{cat.code}'. "
            "Champ(s) obligatoire(s) absent(s) :\n" + "\n".join(manquants),
            hint=(
                "Un signalement a trous n'est pas triable, et un mainteneur n'a personne "
                "a qui demander la suite. Remplis-les, ou renonce a publier et dis-le a "
                "la personne."
            ),
        )
    return propre


def _normaliser(champ: Champ, brut: Any) -> Any:
    """Rend une chaine nettoyee, ou une liste de lignes non vides."""
    if brut is None:
        return None
    if champ.liste:
        if isinstance(brut, str):
            lignes = brut.splitlines()
        elif isinstance(brut, (list, tuple)):
            lignes = [str(x) for x in brut]
        else:
            raise IssueError(
                f"Le champ '{champ.nom}' attend une liste de lignes, "
                f"{type(brut).__name__} recu."
            )
        return [ligne.strip() for ligne in lignes if ligne.strip()]
    if isinstance(brut, (list, tuple)):
        raise IssueError(
            f"Le champ '{champ.nom}' attend un texte, une liste recue. "
            "Ecris-le en une ou deux phrases."
        )
    return str(brut).strip()


def _borner(champ: Champ, valeur: Any, plafond_champ: int) -> None:
    """Refuse au-dela de la longueur prevue, avec le compte reel.

    Le plafond n'est pas une contrainte de format : c'est ce qui empeche un
    champ d'accueillir le contenu d'un fichier. Une fenetre de validation qui
    montre six mille caracteres n'est plus relue -- elle est approuvee.
    """
    limite = min(champ.max_chars, plafond_champ) if plafond_champ > 0 else champ.max_chars
    taille = sum(len(ligne) + 1 for ligne in valeur) if champ.liste else len(valeur)
    if taille > limite:
        raise IssueError(
            f"Le champ '{champ.nom}' pese {taille} caracteres, au-dela des {limite} "
            "autorises. Resserre-le : un signalement se lit, il ne se depouille pas. "
            "Si le detail est indispensable, il tient dans un commentaire ajoute apres "
            "coup par la personne qui utilise la passerelle.",
            hint=(
                "Aucun champ n'est fait pour accueillir le contenu d'un fichier, une "
                "reponse d'outil entiere ou un extrait de donnees."
            ),
        )


def _verifier_enumeration(champ: Champ, valeur: str) -> None:
    if valeur not in (champ.valeurs or ()):
        raise IssueError(
            f"Le champ '{champ.nom}' n'accepte que : "
            f"{', '.join(champ.valeurs or ())}. Recu : {valeur!r}."
        )


def _verifier_outils(noms: list[str], connus: frozenset[str]) -> None:
    """Refuse un nom d'outil qui n'existe pas, en listant les proches.

    Un signalement qui nomme `excel_update` la ou l'outil s'appelle
    `excel_write` envoie un mainteneur chercher une chose qui n'existe pas.
    """
    inconnus = [nom for nom in noms if nom not in connus]
    if not inconnus:
        return
    suggestions: list[str] = []
    for nom in inconnus:
        prefixe = nom.split("_", 1)[0]
        proches = sorted(c for c in connus if c.startswith(prefixe))[:8]
        if proches:
            suggestions.append(f"{nom} -> {', '.join(proches)}")
    detail = ("\nOutils proches : " + " ; ".join(suggestions)) if suggestions else ""
    raise IssueError(
        f"Outil(s) inconnu(s) dans le champ 'outils' : {', '.join(inconnus)}.{detail}",
        hint=(
            "Reprends le nom exact tel que tu l'as appele. Si l'outil n'existe pas, "
            "c'est peut-etre un signalement de categorie 'outil_manquant'."
        ),
    )


def verifier_titre(titre: str, max_chars: int) -> str:
    """Un titre qui distingue ce signalement des autres, borne en longueur.

    Un titre generique -- « probleme avec un outil » -- rend le rapprochement
    des doublons inoperant : tout ressemble a tout, et le depot se remplit de
    doublons qu'aucun filtre ne rassemble.
    """
    propre = (titre or "").strip()
    if len(propre) < 12:
        raise IssueError(
            f"Titre trop court ({len(propre)} caracteres) : {propre!r}. Il doit nommer "
            "l'outil et ce qui cloche, assez precisement pour qu'un doublon se "
            "reconnaisse d'un coup d'oeil."
        )
    if len(propre) > max_chars:
        raise IssueError(
            f"Titre de {len(propre)} caracteres, au-dela des {max_chars} autorises. "
            "Le detail va dans les champs, pas dans le titre."
        )
    if len(mots_significatifs(propre)) < 3:
        raise IssueError(
            f"Titre trop generique : {propre!r}. Il ne porte pas trois mots "
            "distinctifs, donc aucun rapprochement de doublon ne fonctionnera. Nomme "
            "l'outil et le comportement."
        )
    return propre


def mots_significatifs(texte: str) -> frozenset[str]:
    """Mots d'un titre, sans accents ni mots vides. Sert au rapprochement.

    Volontairement ici et non dans `dedup` : la validation d'un titre et le
    rapprochement des doublons doivent compter les memes mots, sans quoi un
    titre juge assez distinctif se rapprocherait de tout.
    """
    sans_accents = unicodedata.normalize("NFKD", texte or "")
    sans_accents = "".join(c for c in sans_accents if not unicodedata.combining(c))
    mots = re.findall(r"[a-z0-9_]+", sans_accents.lower())
    return frozenset(m for m in mots if len(m) > 2 and m not in MOTS_VIDES)


__all__ = [
    "CATEGORIES",
    "ETIQUETTE_AGENT",
    "ETIQUETTE_GRAVITE",
    "FAMILLES",
    "FREQUENCES",
    "Categorie",
    "Champ",
    "catalogue",
    "categorie",
    "codes",
    "mots_significatifs",
    "valider",
    "verifier_titre",
]
