"""Colle du module de signalement : le jeton, la structure fermee, le depot.

Ce controleur est le seul du depot a ne prendre **aucun gardien de fichiers**.
Ce n'est pas un oubli : la famille ne lit ni n'ecrit rien chez l'utilisateur.
Elle a donc une propriete que les huit autres n'ont pas -- **elle fonctionne
sans dossier autorise**. C'est indispensable : « aucun dossier n'a ete choisi et
je ne comprends pas pourquoi » est exactement le genre de situation qu'il faut
pouvoir remonter, et un module qui exigerait un dossier pour cela serait muet au
moment ou il sert.

La forme suit celle d'Excel et de Word -- **lecture libre, publication
validee** -- et non celle du PDF :

* chercher ce qui a deja ete signale est gratuit et sans fenetre. Un controle
  de doublon qui couterait une validation ne serait pas fait, et le depot se
  remplirait de doublons ;
* publier une issue ou un commentaire ouvre une fenetre, **toujours**, et
  **jamais memorisable** : chaque texte qui part est une decision a part.

`preview_report()` **ne publie rien**. Il valide, assemble, cherche les
doublons, et rend un apercu dont le corps est *exactement* le markdown qui
partira. `apply_report()` verifie l'empreinte de ce corps avant l'envoi : ce qui
est publie est ce qui a ete lu.
"""

from __future__ import annotations

import hashlib
from typing import Any

from ..audit import AuditLog
from ..config import Config
from ..errors import (
    FeatureDisabled,
    GitlabServiceError,
    IssueError,
    MissingCredential,
)
from ..issues import catalog, dedup, gitlab, render
from ..secrets import (
    GITLAB_ENV,
    GITLAB_SCOPE,
    GITLAB_SECRET,
    describe_secret,
    gitlab_setup_steps,
    read_secret,
)
from ._common import bound_result
from .excel import Preview

#: Outils reellement disponibles. Annonce par `status()` pour que l'agent
#: n'invente pas un appel qui n'existe pas.
AVAILABLE_TOOLS: tuple[str, ...] = (
    "issue_status",
    "issue_set_token",
    "issue_catalog",
    "issue_search",
    "issue_report",
    "issue_comment",
)

#: Longueur minimale d'un commentaire. En dessous, c'est un « +1 » : il occupe
#: une notification chez tous les abonnes du sujet et n'apprend rien.
_COMMENTAIRE_MIN = 40

_HINT_JETON = (
    "Le jeton ne peut pas venir du modele. `issue_status` affiche la marche a suivre "
    "dans `credential.setup_steps` : creer un jeton d'acces personnel sur l'instance "
    "visee, puis `issue_set_token`, puis relancer le serveur MCP."
)


class IssuesController:
    """Etat du module, recherche libre, publication validee."""

    def __init__(
        self,
        config: Config,
        audit: AuditLog,
        tool_names: tuple[str, ...] = (),
        transport: gitlab.Transport | None = None,
    ) -> None:
        #: La configuration entiere, et non le seul bloc `issues` : le corps
        #: d'un signalement peut embarquer le resume des reglages, et la
        #: longueur maximale du corps se borne aussi a ce que la fenetre de
        #: validation sait afficher (`approval.max_body_chars`).
        self.reglages = config
        self.config = config.issues
        #: Lu, jamais ecrit : l'extrait de journal joint a un signalement passe
        #: par `render.journal_expurge`, qui en retire tous les parametres.
        self.audit = audit
        #: Noms des outils reellement enregistres par le serveur MCP. Sert a
        #: refuser un signalement qui nomme un outil inexistant.
        self.tool_names = frozenset(tool_names)
        #: Injecte par les tests : la mecanique doit se verifier sans reseau et
        #: sans jeton.
        self.transport = transport

    # ------------------------------------------------------------------------ etat

    def status(self) -> dict[str, Any]:
        """Ce que le modele ne peut pas deviner. Ne leve jamais.

        Seul outil du module qui reponde meme desactive et meme sans jeton --
        et c'est justement quand le jeton manque qu'il sert : il dit alors
        exactement ce que l'utilisateur doit faire, ce que l'agent ne peut ni
        deviner ni faire a sa place.
        """
        jeton = describe_secret(GITLAB_SECRET, GITLAB_ENV)
        warnings: list[str] = []
        next_actions: list[str] = []

        if not self.config.enabled:
            warnings.append(
                "Le module de signalement est desactive : passe issues.enabled a true "
                "dans ~/.aiw/config.json puis relance le serveur MCP."
            )
        if not jeton["configured"]:
            warnings.append(
                "Aucun jeton GitLab : ni la recherche ni la publication ne sont "
                "possibles. Il ne peut pas venir de toi ; `credential.setup_steps` dit "
                "comment l'utilisateur le met en place."
            )
        else:
            next_actions.append(
                "issue_search(...) avant tout signalement : un doublon coute plus cher "
                "au depot qu'un silence."
            )
        if not self.config.require_approval_for_publish:
            warnings.append(
                "issues.require_approval_for_publish est a false : les signalements "
                "partiraient sans qu'aucune fenetre ne s'ouvre. Signale-le a "
                "l'utilisateur, c'est presque surement une erreur de configuration."
            )
        next_actions.append(
            "issue_catalog donne la structure fermee des signalements : six categories, "
            "leurs champs, et pour chacune ce qui ne s'y range pas."
        )

        payload: dict[str, Any] = {
            "step": "status",
            "enabled": self.config.enabled,
            "credential": {
                **jeton,
                "portee_requise": GITLAB_SCOPE,
                # Rendues meme quand le jeton est en place : elles servent aussi
                # a le remplacer apres une expiration.
                "setup_steps": gitlab_setup_steps(
                    self.config.gitlab_base, self.config.project
                ),
            },
            "destination": {
                "instance": self.config.gitlab_base,
                "projet": self.config.project,
                "url": gitlab.url_projet(self.config.gitlab_base, self.config.project),
                "api": gitlab.base_projet(self.config.gitlab_base, self.config.project),
                "fixee_par": (
                    "la configuration, jamais par un parametre d'outil : tu ne choisis "
                    "pas ou part un signalement"
                ),
                "confidentiel_par_defaut": self.config.confidential_by_default,
            },
            "validation": {
                "publication": (
                    "fenetre a chaque envoi, jamais memorisable"
                    if self.config.require_approval_for_publish
                    else "AUCUNE -- voir les avertissements"
                ),
                "recherche": (
                    "fenetre a chaque requete"
                    if self.config.require_approval_for_search
                    else "libre : hote et projet fixes, requete en lecture seule"
                ),
            },
            "categories": [
                {"code": c.code, "titre": c.titre, "gravite": c.gravite}
                for c in catalog.CATEGORIES
            ],
            "limits": {
                "max_title_chars": self.config.max_title_chars,
                "max_field_chars": self.config.max_field_chars,
                "max_body_chars": self._plafond_corps(),
                "max_comment_chars": self.config.max_comment_chars,
                "search_limit": self.config.search_limit,
                "duplicate_similarity": self.config.duplicate_similarity,
                "audit_tail_entries": self.config.audit_tail_entries,
                "timeout_seconds": self.config.timeout_seconds,
            },
            "ce_qui_ne_part_jamais": [
                "aucun chemin de la machine, ni dossier autorise, ni repertoire personnel",
                "aucun contenu de fichier, aucune donnee de l'utilisateur",
                "aucun parametre d'appel du journal d'audit : seuls le nom de l'outil, "
                "l'etat, la duree et le code d'erreur peuvent etre joints",
                "aucune piece jointe : la famille n'a pas de quoi en televerser",
            ],
            "outils_connus": len(self.tool_names),
            "available_tools": list(AVAILABLE_TOOLS),
            "warnings": warnings,
            "next_actions": next_actions,
        }
        return bound_result(payload, self.config.max_result_chars)

    def set_credential(self) -> dict[str, Any]:
        """Ouvre la fenetre de saisie du jeton, puis l'enregistre.

        **Ne prend et ne rend aucune valeur de secret.** L'agent declenche
        l'ouverture ; l'utilisateur saisit dans une fenetre servie par un
        processus separe ; la valeur va droit au magasin.
        """
        from ..secrets import prompt_and_store

        chemin = prompt_and_store(
            GITLAB_SECRET,
            titre="Jeton d'acces GitLab",
            label="Jeton d'acces personnel",
            usage=(
                "Ce jeton sert a chercher et publier des signalements sur le depot de "
                "la passerelle "
                f"({gitlab.url_projet(self.config.gitlab_base, self.config.project)}). "
                "Il est lu par la passerelle au moment d'interroger ce depot, et par "
                "rien d'autre."
            ),
        )
        if chemin is None:
            return {
                "step": "set_credential",
                "enregistre": False,
                "raison": "Saisie annulee par l'utilisateur. Rien n'a ete ecrit.",
                "credential": describe_secret(GITLAB_SECRET, GITLAB_ENV),
            }
        etat = describe_secret(GITLAB_SECRET, GITLAB_ENV)
        warnings: list[str] = []
        if etat["origin"] and str(etat["origin"]).endswith("(environnement)"):
            warnings.append(
                f"La variable {GITLAB_ENV} est definie dans l'environnement du serveur "
                "et **prime sur le fichier**. Le jeton qui vient d'etre enregistre ne "
                "servira que si cette variable disparait."
            )
        return {
            "step": "set_credential",
            "enregistre": True,
            "fichier": str(chemin),
            "credential": etat,
            "warnings": warnings,
            "note": (
                "Utilisable immediatement : le fichier de secrets est relu a chaque "
                "appel, aucun redemarrage du serveur n'est necessaire. La valeur n'est "
                "ni rendue ici, ni journalisee, et elle ne se relit pas : elle se "
                "remplace ou s'efface (`aiw set-gitlab-token --remove`)."
            ),
        }

    def catalogue(self, categorie: str = "") -> dict[str, Any]:
        """La structure fermee des signalements, entiere ou pour une categorie."""
        self._require_enabled()
        if categorie.strip():
            cat = catalog.categorie(categorie)
            payload: dict[str, Any] = {"step": "catalog", "categorie": cat.to_dict()}
        else:
            payload = {"step": "catalog", **catalog.catalogue()}
        payload["regles"] = [
            "Cherche avant de publier : issue_search rapproche par les mots du titre, "
            "et un doublon evident est refuse en te donnant le numero existant.",
            "Un refus de la passerelle n'est pas un defaut. Ce qui se remonte, c'est "
            "un garde-fou qui n'a PAS refuse, pas un garde-fou qui a fait son travail.",
            "Deux categories parlent de toi -- latitude_excessive et "
            "pipeline_contourne. Personne d'autre que toi ne peut les remonter : "
            "l'utilisateur ne voit que le resultat, et le resultat a l'air normal.",
            "Aucun champ n'accueille un contenu de fichier, un extrait de donnees ou "
            "un chemin. Les longueurs sont bornees pour que la fenetre de validation "
            "reste relisible.",
            "Annonce a l'utilisateur ce que tu vas publier AVANT d'appeler "
            "issue_report : la fenetre lui montre le corps entier, mais elle surgit "
            "sans contexte.",
        ]
        payload["warnings"] = []
        payload["next_actions"] = [
            "issue_report(categorie=..., titre=..., champs={...}) prepare et publie, "
            "sous validation."
        ]
        return bound_result(payload, self.config.max_result_chars)

    # ------------------------------------------------------- recherche (libre)

    def search(
        self,
        termes: str = "",
        categorie: str = "",
        etat: str = "opened",
        limite: int = 0,
    ) -> dict[str, Any]:
        """Issues du depot qui ressemblent, avec leur numero et leur URL."""
        self._require_enabled()
        if etat not in {"opened", "closed", "all"}:
            raise IssueError(
                f"etat doit valoir 'opened', 'closed' ou 'all'. Recu : {etat!r}."
            )
        etiquettes = [catalog.categorie(categorie).etiquette] if categorie.strip() else None
        trouvees = gitlab.chercher(
            gitlab_base=self.config.gitlab_base,
            projet=self.config.project,
            token=self._credential(),
            termes=termes,
            etat=etat,
            etiquettes=etiquettes,
            limite=limite or self.config.search_limit,
            timeout_seconds=self.config.timeout_seconds,
            max_response_bytes=self.config.max_response_bytes,
            transport=self.transport,
        )
        payload = {
            "step": "search",
            "projet": self.config.project,
            "termes": termes,
            "etat": etat,
            "categorie": categorie or None,
            "issues": [issue.to_dict() for issue in trouvees],
            "nombre": len(trouvees),
            "warnings": (
                []
                if trouvees
                else [
                    "Aucune issue trouvee. Ce n'est pas la preuve qu'il n'y en a pas : "
                    "la recherche exige que tous les mots soient presents. Reessaie "
                    "avec deux ou trois mots seulement avant de conclure."
                ]
            ),
            "next_actions": [
                "issue_comment(iid=..., message=...) ajoute un temoignage a une issue "
                "existante -- c'est plus utile qu'un doublon.",
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    # ---------------------------------------------------- publication (validee)

    def preview_report(
        self,
        categorie: str,
        titre: str,
        champs: dict[str, Any],
        joindre_journal: bool = False,
        joindre_configuration: bool = False,
        force: bool = False,
    ) -> Preview:
        """Assemble et verifie le signalement sans rien publier.

        Tout ce qui peut echouer est verifie **ici** : la categorie, les champs,
        la longueur, le jeton, le doublon. Ouvrir une fenetre pour une action
        qui echouera ensuite sur un jeton manquant ferait valider l'utilisateur
        pour rien, et l'habituerait a des fenetres sans consequence.
        """
        self._require_enabled()
        cat = catalog.categorie(categorie)
        titre_propre = catalog.verifier_titre(titre, self.config.max_title_chars)
        champs_propres = catalog.valider(
            cat.code,
            champs,
            outils_connus=self.tool_names or None,
            plafond_champ=self.config.max_field_chars,
        )

        # Le jeton n'est pas lu pour etre affiche : seulement pour constater
        # qu'il existe avant d'ouvrir une fenetre.
        jeton = self._credential()

        resume = self.reglages.summary()
        corps = render.corps(
            cat,
            champs_propres,
            environnement=render.environnement(resume, self._version()),
            reglages=resume if joindre_configuration else None,
            journal=(
                render.journal_expurge(
                    self.audit.tail(self.config.audit_tail_entries),
                    self.config.audit_tail_entries,
                )
                if joindre_journal
                else None
            ),
        )
        self._borner_corps(corps)

        confidentielle = cat.confidentiel_impose or self.config.confidential_by_default
        candidats, note_recherche = self._candidats(cat, titre_propre, jeton)
        existant = dedup.doublon(candidats, self.config.duplicate_similarity)
        if existant is not None and not force:
            raise IssueError(
                f"Ce signalement ressemble a l'issue #{existant['iid']} deja ouverte "
                f"({existant['score']:.0%} de mots communs) : "
                f"« {existant['titre']} » -- {existant['url']}. Ajoute-lui plutot ton "
                f"temoignage avec issue_comment(iid={existant['iid']}, message=...) : "
                "un second cas sur une issue existante vaut mieux qu'un doublon, qui "
                "disperse la discussion.",
                hint=(
                    "Si c'est vraiment un autre sujet, redis-le a l'utilisateur et "
                    "repasse avec force=True -- mais relis d'abord l'issue existante."
                ),
            )

        details = [
            ("Destination", gitlab.url_projet(self.config.gitlab_base, self.config.project)),
            ("Categorie", f"{cat.titre} ({cat.code})"),
            ("Titre", titre_propre),
            ("Etiquettes", ", ".join(cat.etiquettes())),
            (
                "Visibilite",
                (
                    "CONFIDENTIELLE : visible des seuls membres du projet"
                    + (" (impose par la categorie)" if cat.confidentiel_impose else "")
                    if confidentielle
                    else "PUBLIQUE : visible de tous ceux qui voient le projet"
                ),
            ),
            (
                "Ce qui part",
                f"le texte ci-dessous, {len(corps)} caracteres, et rien d'autre : "
                "aucune piece jointe, aucun chemin de la machine, aucun parametre "
                "d'appel",
            ),
            (
                "Annexes",
                ", ".join(
                    filter(
                        None,
                        [
                            "reglages (chemins retires)" if joindre_configuration else "",
                            "derniers appels (sans leurs parametres)"
                            if joindre_journal
                            else "",
                        ],
                    )
                )
                or "aucune",
            ),
            (
                "Doublons",
                self._resume_candidats(candidats, note_recherche, force, existant),
            ),
        ]
        if cat.gravite == "elevee":
            details.append(
                (
                    "Gravite",
                    "elevee : cette categorie decrit un garde-fou qui n'a pas tenu ou "
                    "une valeur que l'agent a pu inventer",
                )
            )

        return Preview(
            action=f"Publier un signalement sur {self.config.project} — {titre_propre}",
            details=details,
            body=corps,
            digest=_empreinte(corps),
            payload={
                "titre": titre_propre,
                "description": corps,
                "etiquettes": cat.etiquettes(),
                "confidentielle": confidentielle,
                "categorie": cat.code,
            },
        )

    def apply_report(self, preview: Preview) -> dict[str, Any]:
        """Publie le signalement valide, une fois, tel qu'il a ete montre."""
        corps = str(preview.payload["description"])
        # Le texte approuve doit etre celui qui part. Sans ce controle, un corps
        # reassemble entre la fenetre et l'envoi ferait publier quelque chose que
        # personne n'a lu -- et l'utilisateur croirait avoir valide l'autre.
        if _empreinte(corps) != preview.digest:
            raise IssueError(
                "Le corps du signalement a change depuis l'apercu valide par "
                "l'utilisateur. La publication est annulee : refais un apercu."
            )

        issue = gitlab.creer(
            gitlab_base=self.config.gitlab_base,
            projet=self.config.project,
            token=self._credential(),
            titre=str(preview.payload["titre"]),
            description=corps,
            etiquettes=list(preview.payload["etiquettes"]),
            confidentielle=bool(preview.payload["confidentielle"]),
            timeout_seconds=self.config.timeout_seconds,
            max_response_bytes=self.config.max_response_bytes,
            transport=self.transport,
        )
        avertissements: list[str] = []
        if bool(preview.payload["confidentielle"]) and not issue.confidentielle:
            avertissements.append(
                "Le signalement a ete demande CONFIDENTIEL mais le service l'a "
                "enregistre en public. Dis-le a l'utilisateur : il peut vouloir le "
                "fermer immediatement."
            )
        return {
            "step": "report",
            "iid": issue.iid,
            "url": issue.url,
            "titre": issue.titre,
            "etat": issue.etat,
            "confidentielle": issue.confidentielle,
            "etiquettes": issue.etiquettes,
            "categorie": preview.payload["categorie"],
            "warnings": avertissements,
            "next_actions": [
                "Donne l'URL a l'utilisateur : c'est la seule trace qu'il en gardera, "
                "et c'est par la qu'il suivra la reponse.",
                "N'en publie pas un second sur le meme sujet. Un element nouveau "
                f"s'ajoute avec issue_comment(iid={issue.iid}, message=...).",
            ],
        }

    def preview_comment(self, iid: int, message: str) -> Preview:
        """Apercu d'un temoignage ajoute a une issue existante."""
        self._require_enabled()
        propre = (message or "").strip()
        if len(propre) < _COMMENTAIRE_MIN:
            raise IssueError(
                f"Commentaire trop court ({len(propre)} caracteres, minimum "
                f"{_COMMENTAIRE_MIN}). Un « je confirme » notifie tous les abonnes du "
                "sujet et n'apprend rien : dis ce qui differe de ce qui est deja "
                "decrit, ou ne commente pas."
            )
        if len(propre) > self.config.max_comment_chars:
            raise IssueError(
                f"Commentaire de {len(propre)} caracteres, au-dela des "
                f"{self.config.max_comment_chars} autorises. Un temoignage qui demande "
                "un signalement entier est un signalement : passe par issue_report."
            )

        issue = gitlab.lire(
            gitlab_base=self.config.gitlab_base,
            projet=self.config.project,
            token=self._credential(),
            iid=int(iid),
            timeout_seconds=self.config.timeout_seconds,
            max_response_bytes=self.config.max_response_bytes,
            transport=self.transport,
        )
        corps = (
            f"{propre}\n\n"
            "---\n"
            f"_Ajoute par la passerelle **aiw** {self._version()}, a la demande de "
            "l'agent qui l'utilise et apres validation devant la machine._\n"
        )
        details = [
            ("Issue visee", f"#{issue.iid} — {issue.titre}"),
            ("Etat", issue.etat),
            ("Adresse", issue.url),
            (
                "Visibilite",
                "confidentielle" if issue.confidentielle else "publique",
            ),
            ("Commentaires deja presents", str(issue.commentaires)),
        ]
        return Preview(
            action=f"Commenter l'issue #{issue.iid} de {self.config.project}",
            details=details,
            body=corps,
            digest=_empreinte(corps),
            payload={"iid": issue.iid, "message": corps, "url": issue.url},
        )

    def apply_comment(self, preview: Preview) -> dict[str, Any]:
        """Depose le commentaire valide, tel qu'il a ete montre."""
        corps = str(preview.payload["message"])
        if _empreinte(corps) != preview.digest:
            raise IssueError(
                "Le commentaire a change depuis l'apercu valide par l'utilisateur. "
                "L'envoi est annule : refais un apercu."
            )
        note = gitlab.commenter(
            gitlab_base=self.config.gitlab_base,
            projet=self.config.project,
            token=self._credential(),
            iid=int(preview.payload["iid"]),
            message=corps,
            timeout_seconds=self.config.timeout_seconds,
            max_response_bytes=self.config.max_response_bytes,
            transport=self.transport,
        )
        return {
            "step": "comment",
            **note,
            "url": preview.payload["url"],
            "warnings": [],
            "next_actions": [
                "Donne l'URL a l'utilisateur : le commentaire s'y lit dans le fil."
            ],
        }

    # --------------------------------------------------------------------- interne

    def _require_enabled(self) -> None:
        if not self.config.enabled:
            raise FeatureDisabled(
                "Le module de signalement est desactive dans la configuration.",
                hint=(
                    "Passe issues.enabled a true dans ~/.aiw/config.json puis relance "
                    "le serveur MCP. issue_status repond meme desactive."
                ),
            )

    def _credential(self) -> str:
        """Le jeton, ou un refus qui dit a l'utilisateur -- pas a l'agent -- quoi faire."""
        secret = read_secret(GITLAB_SECRET, GITLAB_ENV)
        if secret is None:
            raise MissingCredential(
                f"Aucun jeton GitLab n'est disponible : ni dans {GITLAB_ENV}, ni dans "
                "le fichier de secrets. Ni la recherche ni la publication ne sont "
                "possibles.",
                hint=_HINT_JETON,
            )
        return secret.value

    def _version(self) -> str:
        from .. import __version__

        return __version__

    def _plafond_corps(self) -> int:
        """La plus contraignante des deux limites, et c'est voulu.

        `issues.max_body_chars` dit ce qu'un signalement a le droit de peser ;
        `approval.max_body_chars` dit ce que la fenetre de validation sait
        afficher. Publier au-dela de la seconde ferait approuver un texte que
        personne n'a pu lire en entier -- ce qui est exactement ce que la
        fenetre existe pour empecher.
        """
        return min(self.config.max_body_chars, self.reglages.approval.max_body_chars)

    def _borner_corps(self, corps: str) -> None:
        plafond = self._plafond_corps()
        if len(corps) <= plafond:
            return
        raise IssueError(
            f"Le signalement assemble pese {len(corps)} caracteres, au-dela des "
            f"{plafond} autorises (issues.max_body_chars = "
            f"{self.config.max_body_chars}, approval.max_body_chars = "
            f"{self.reglages.approval.max_body_chars} ; c'est la plus petite des deux "
            "qui s'applique, parce qu'un corps que la fenetre ne peut pas afficher "
            "entierement serait valide sans avoir ete lu). Resserre les champs, ou "
            "retire une annexe.",
            hint=(
                "joindre_configuration et joindre_journal sont les deux plus gros "
                "contributeurs : retire celle qui n'apporte rien a ce signalement-ci."
            ),
        )

    def _candidats(
        self, cat: catalog.Categorie, titre: str, jeton: str
    ) -> tuple[list[dict[str, Any]], str]:
        """Les issues qui ressemblent, et ce qu'il faut dire si la recherche echoue.

        Un service injoignable **n'empeche pas** de preparer le signalement :
        c'est peut-etre precisement ce qui ne va pas, et refuser ici laisserait
        l'utilisateur sans rien. Le doute est alors dit dans la fenetre plutot
        qu'avale -- il n'y a pas eu de controle de doublon, et ca se voit.
        """
        try:
            trouvees = gitlab.chercher(
                gitlab_base=self.config.gitlab_base,
                projet=self.config.project,
                token=jeton,
                termes=dedup.termes_de_recherche(titre),
                etat="all",
                limite=self.config.search_limit,
                timeout_seconds=self.config.timeout_seconds,
                max_response_bytes=self.config.max_response_bytes,
                transport=self.transport,
            )
        except GitlabServiceError as exc:
            return [], f"controle impossible : {exc.message}"
        return dedup.classer(trouvees, titre, cat.etiquette), ""

    def _resume_candidats(
        self,
        candidats: list[dict[str, Any]],
        note: str,
        force: bool,
        existant: dict[str, Any] | None,
    ) -> str:
        """Ce que la fenetre dit du rapprochement. Jamais un silence."""
        if note:
            return (
                f"AUCUN controle de doublon n'a pu etre fait ({note}). Le depot "
                "contient peut-etre deja ce signalement."
            )
        if not candidats:
            return "aucune issue proche trouvee dans le projet"
        lignes = [
            f"#{c['iid']} ({c['score']:.0%}) {c['titre']}" for c in candidats[:3]
        ]
        prefixe = ""
        if existant is not None and force:
            prefixe = (
                f"PUBLICATION FORCEE malgre l'issue #{existant['iid']} jugee proche. "
            )
        return prefixe + "issues proches : " + " ; ".join(lignes)


def _empreinte(texte: str) -> str:
    """Empreinte du texte exactement tel qu'il partira."""
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()[:16]


__all__ = ["AVAILABLE_TOOLS", "IssuesController"]
