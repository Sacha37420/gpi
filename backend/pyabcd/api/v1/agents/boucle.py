"""
La boucle d'un agent : demander au modèle, exécuter ses outils, recommencer.

Ce module ne connaît ni la base ni HTTP : tout ce qu'il manipule lui est donné par
la définition de l'agent et par le `Tour`. Il ne fait qu'une promesse, celle de
rendre quelque chose d'exploitable : une panne en cours de route conserve ce qui a
déjà été trouvé et proposé, plutôt que de le perdre avec le tour.
"""

import json
import logging
import time
import uuid
from dataclasses import dataclass

from django.conf import settings

from ..albert.completions import chat_json
from ..albert.errors import AlbertError
from ..albert.json_guard import validate
from . import protocole
from .outils import ResultatOutil

logger = logging.getLogger("pyabcd.agents")

#: Une étape peut porter une longue liste de changements : la borne doit le permettre.
MAX_TOKENS_ETAPE = 8000

MESSAGE_VIDE = (
    "Le modèle n'a pas rendu de réponse exploitable. Reformulez la demande ou "
    "choisissez un autre modèle."
)


@dataclass(frozen=True)
class Limites:
    max_etapes: int = 8
    max_appels: int = 4
    max_resultat: int = 8000
    delai_max: float = 240

    @classmethod
    def depuis_reglages(cls):
        return cls(
            max_etapes=getattr(settings, "AGENT_MAX_ETAPES", cls.max_etapes),
            max_appels=getattr(settings, "AGENT_MAX_APPELS", cls.max_appels),
            max_resultat=getattr(settings, "AGENT_MAX_RESULTAT", cls.max_resultat),
            delai_max=getattr(settings, "AGENT_DELAI_MAX_S", cls.delai_max),
        )


def executer(definition, messages, tour, *, limites=None, horloge=time.monotonic):
    """Traite un message. Rend `message`, `etapes`, `outils`, `propositions`, `interrompu`."""
    limites = limites or Limites.depuis_reglages()
    execution = _Execution(definition, messages, tour, limites, horloge)
    return execution.lancer()


class _Execution:
    def __init__(self, definition, messages, tour, limites, horloge):
        self.tour = tour
        self.limites = limites
        self.horloge = horloge
        self.outils = {outil.nom: outil for outil in definition.outils(tour)}
        systeme = protocole.prompt_systeme(
            definition, list(self.outils.values()), max_appels=limites.max_appels
        )
        self.conversation = protocole.construire_conversation(
            systeme, definition.message_contexte(tour), messages
        )
        self.etapes = []
        self.rappels = []
        self.propositions = []
        #: Un même appel répété ne repart ni sur le réseau ni en double proposition.
        self.deja_faits = {}

    # ── Déroulé ──────────────────────────────────────────────────────────────

    def lancer(self):
        debut = self.horloge()
        relance_faite = False

        for _ in range(self.limites.max_etapes):
            if self.horloge() - debut > self.limites.delai_max:
                break
            try:
                etape = self._demander(self.limites.max_appels)
            except AlbertError as exc:
                return self._apres_panne(exc)

            appels = etape.get("appels") or []
            message = (etape.get("message") or "").strip()

            if appels:
                self._executer_appels(etape, appels)
                continue
            if message:
                return self._rendu(message)
            if relance_faite:
                return self._rendu(MESSAGE_VIDE, interrompu=True)
            relance_faite = True
            self._ajouter_echange(etape, "Ta réponse est vide. Rédige ta réponse dans « message ».")

        return self._conclure()

    def _conclure(self):
        """Limite atteinte : une dernière étape, sans outil, pour faire le point."""
        self.conversation.append({
            "role": "user",
            "content": (
                "La limite de travail de ce tour est atteinte. Sans appeler d'outil, dis "
                "à l'utilisateur ce qui est établi, ce qui est proposé et ce qui reste à faire."
            ),
        })
        try:
            etape = self._demander(0)
        except AlbertError as exc:
            return self._apres_panne(exc)
        message = (etape.get("message") or "").strip() or MESSAGE_VIDE
        return self._rendu(message, interrompu=True)

    def _apres_panne(self, exc):
        """Rien d'acquis : l'erreur remonte. Sinon, les acquis sont rendus avec elle."""
        if not self.etapes:
            raise exc
        logger.warning("agent : tour interrompu après %s étape(s) : %s", len(self.etapes), exc.code)
        # Le code part à part : c'est le panneau qui le traduit pour l'utilisateur.
        return self._rendu(
            "Le traitement s'est arrêté avant la fin. Ce qui a été trouvé et proposé "
            "jusque-là reste affiché.",
            interrompu=True,
            erreur=exc.code,
        )

    def _rendu(self, message, *, interrompu=False, erreur=None):
        return {
            "message": message,
            "etapes": self.etapes,
            "outils": self.rappels,
            "propositions": self.propositions,
            "interrompu": interrompu,
            "erreur": erreur,
        }

    # ── Modèle ───────────────────────────────────────────────────────────────

    def _demander(self, max_appels):
        schema = protocole.schema_etape(self.outils, max_appels=max_appels)
        etape, _usage, _meta = chat_json(
            self.conversation,
            schema=schema,
            schema_name="etape_agent",
            client=self.tour.client,
            model=self.tour.modele,
            max_tokens=MAX_TOKENS_ETAPE,
            strict=False,
        )
        return etape

    def _ajouter_echange(self, etape, contenu_utilisateur):
        self.conversation.append({
            "role": "assistant",
            "content": json.dumps(etape, ensure_ascii=False),
        })
        self.conversation.append({"role": "user", "content": contenu_utilisateur})

    # ── Outils ───────────────────────────────────────────────────────────────

    def _executer_appels(self, etape, appels):
        resultats = []
        for appel in appels[:self.limites.max_appels]:
            nom = appel["outil"]
            arguments = appel.get("arguments") or {}
            resultat = self._executer(nom, arguments)
            resultats.append((nom, resultat))
        self._ajouter_echange(
            etape,
            protocole.formater_resultats(resultats, max_caracteres=self.limites.max_resultat),
        )

    def _executer(self, nom, arguments):
        cle = json.dumps([nom, arguments], ensure_ascii=False, sort_keys=True, default=str)
        if cle in self.deja_faits:
            return self.deja_faits[cle]

        outil = self.outils[nom]
        violations = validate(arguments, outil.parametres)
        if violations:
            resultat = ResultatOutil(
                ok=False,
                donnees={"erreur": "arguments invalides", "details": violations[:8]},
                resume="Paramètres refusés",
            )
        else:
            resultat = self._appeler(outil, arguments)

        self.deja_faits[cle] = resultat
        self._consigner(outil, arguments, resultat)
        return resultat

    def _appeler(self, outil, arguments):
        try:
            return outil.executer(arguments, self.tour)
        except AlbertError:
            raise
        except Exception:
            # Le détail reste au journal : ni le modèle ni l'utilisateur n'ont à
            # lire une trace technique, et elle pourrait exposer un chemin ou une URL.
            logger.exception("agent : l'outil %s a échoué", outil.nom)
            return ResultatOutil(
                ok=False,
                donnees={"erreur": "panne interne de l'outil"},
                resume="L'outil a échoué",
            )

    def _consigner(self, outil, arguments, resultat):
        self.etapes.append({
            "outil": outil.nom,
            "libelle": self._libelle(outil, arguments),
            "ok": resultat.ok,
            "resume": resultat.resume,
        })
        self.rappels.append(protocole.rappel(outil.nom, arguments, resultat))
        for proposition in resultat.propositions:
            self.propositions.append({"id": uuid.uuid4().hex[:12], **proposition})

    @staticmethod
    def _libelle(outil, arguments):
        try:
            return outil.libelle(arguments)
        except Exception:
            return outil.nom
