"""
Dépôt d'un document en plusieurs fragments — mécanique réutilisable.

Contourne la limite de taille de requête d'une passerelle en amont du backend
(ingress, devbox), que ce dépôt ne maîtrise pas : le front découpe le fichier
en fragments de quelques centaines de kilo-octets, les envoie un par un, et
demande l'assemblage à la fin.

Reprend la conduite de `endpoints/mistral/mistral_chunked_upload.py`, en la
dégageant des endpoints : la session et les fragments vivent sur disque, et un
`namespace` sépare deux usages concurrents. Le module ne sait rien de ce qu'on
fera du fichier assemblé — c'est l'endpoint qui le décide.

**La session n'est pas dans le cache Django** : sans `CACHES` configuré, il est
propre à chaque processus, alors que gunicorn en lance deux. L'assemblage
relancé en tâche de fond arrive par une nouvelle connexion, donc possiblement
sur l'autre processus, qui ne connaîtrait pas la session.

**Le fichier Mistral n'a volontairement pas été réécrit pour passer par ici.**
C'est le chemin actuellement en service ; il sera retiré quand Albert l'aura
remplacé en recette, et le dupliquer un temps coûte moins qu'un défaut
introduit dans une plomberie en production. La logique d'appariement, elle, a
bien été factorisée (`matching`) : là, deux implémentations qui divergent
rattacheraient un même document à deux bâtiments différents, ce qui n'est pas
du même ordre.
"""

import json
import logging
import os
import re
import tempfile
import time
import uuid

logger = logging.getLogger(__name__)

SESSION_TTL = 3600  # 1h : durée de vie d'une session d'upload sans nouveau fragment
MAX_TOTAL_CHUNKS = 2000  # borne de sécurité, très au-dessus d'un découpage raisonnable

#: Forme de `uuid4().hex`. L'identifiant vient du client et compose un chemin :
#: tout le reste est refusé avant d'approcher le système de fichiers.
_SESSION_ID = re.compile(r"[0-9a-f]{32}")


class ChunkedUpload:
    """Sessions d'upload fragmenté pour un usage donné."""

    def __init__(self, namespace, max_bytes, *, session_ttl=SESSION_TTL, max_chunks=MAX_TOTAL_CHUNKS):
        self.namespace = namespace
        self.max_bytes = max_bytes
        self.session_ttl = session_ttl
        self.max_chunks = max_chunks
        self.chunk_dir = os.path.join(tempfile.gettempdir(), f"pyabcd_{namespace}_chunks")

    # ------------------------------------------------------------------

    def _session_path(self, session_id):
        return os.path.join(self.chunk_dir, f"{session_id}.session.json")

    def _chunk_path(self, session_id, chunk_index):
        return os.path.join(self.chunk_dir, f"{session_id}_{chunk_index}.part")

    def _save_session(self, session_id, session):
        """Écrit la session d'un seul geste : un lecteur ne voit jamais un JSON partiel."""
        chemin = self._session_path(session_id)
        provisoire = f"{chemin}.{uuid.uuid4().hex}.tmp"
        with open(provisoire, "w", encoding="utf-8") as f:
            json.dump(session, f)
        os.replace(provisoire, chemin)

    def _delete_session(self, session_id):
        try:
            os.remove(self._session_path(session_id))
        except FileNotFoundError:
            pass

    def _cleanup_stale(self):
        """Supprime les fragments orphelins — session jamais complétée, ou expirée."""
        try:
            cutoff = time.time() - (self.session_ttl * 2)
            for name in os.listdir(self.chunk_dir):
                path = os.path.join(self.chunk_dir, name)
                if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                    os.remove(path)
        except FileNotFoundError:
            pass
        except Exception as e:
            logger.warning("Échec du nettoyage des fragments d'upload %s : %s", self.namespace, e)

    def _delete_chunks(self, session_id, total_chunks):
        for i in range(total_chunks):
            try:
                os.remove(self._chunk_path(session_id, i))
            except FileNotFoundError:
                pass

    # ------------------------------------------------------------------

    def get(self, session_id):
        if not isinstance(session_id, str) or not _SESSION_ID.fullmatch(session_id):
            return None
        chemin = self._session_path(session_id)
        try:
            if time.time() - os.path.getmtime(chemin) > self.session_ttl:
                return None
            with open(chemin, encoding="utf-8") as f:
                return json.load(f)
        except (FileNotFoundError, ValueError):
            return None

    def open_session(self, total_chunks, payload):
        """Ouvre une session. Rend `(session_id, erreur)`.

        `payload` est mémorisé tel quel et rendu à l'assemblage : c'est là que
        l'endpoint range ce dont il aura besoin plus tard — le groupe, l'email
        de l'appelant — pour ne pas refaire confiance au client à la fin.
        """
        if total_chunks <= 0 or total_chunks > self.max_chunks:
            return None, "INVALID_TOTAL_CHUNKS"

        os.makedirs(self.chunk_dir, exist_ok=True)
        self._cleanup_stale()

        session_id = uuid.uuid4().hex
        session = dict(payload or {})
        session.update({"total_chunks": total_chunks, "received": [], "total_bytes": 0})
        self._save_session(session_id, session)
        return session_id, None

    def store_chunk(self, session_id, chunk_index, chunk):
        """Enregistre un fragment. Rend `(info, erreur)`.

        Le compteur d'octets n'est incrémenté qu'au premier dépôt d'un index
        donné : un fragment réémis après un échec réseau ne doit pas faire
        franchir le plafond de taille par une double comptabilisation.
        """
        session = self.get(session_id)
        if not session:
            return None, "INVALID_OR_EXPIRED_SESSION"
        if chunk_index < 0 or chunk_index >= session["total_chunks"]:
            return None, "CHUNK_INDEX_OUT_OF_RANGE"
        if chunk.size > self.max_bytes:
            return None, "CHUNK_TOO_LARGE"

        deja_recu = chunk_index in session["received"]
        if not deja_recu and session.get("total_bytes", 0) + chunk.size > self.max_bytes:
            return None, "FILE_TOO_LARGE"

        with open(self._chunk_path(session_id, chunk_index), "wb") as f:
            for piece in chunk.chunks():
                f.write(piece)

        if not deja_recu:
            session["received"].append(chunk_index)
            session["total_bytes"] = session.get("total_bytes", 0) + chunk.size
            self._save_session(session_id, session)

        return {"received": chunk_index, "total_received": len(session["received"])}, None

    def assemble(self, session_id):
        """Réassemble le fichier et clôt la session. Rend `(contenu, session, erreur)`.

        Les fragments sont supprimés et la session effacée dans tous les cas,
        y compris en erreur : une session à moitié assemblée laisserait des
        fichiers temporaires que seul le nettoyage horaire finirait par
        reprendre.
        """
        session = self.get(session_id)
        if not session:
            return None, None, "INVALID_OR_EXPIRED_SESSION"

        total_chunks = session["total_chunks"]
        manquants = [i for i in range(total_chunks) if i not in session["received"]]
        if manquants:
            return None, session, "MISSING_CHUNKS"

        try:
            contenu = bytearray()
            for i in range(total_chunks):
                with open(self._chunk_path(session_id, i), "rb") as f:
                    contenu.extend(f.read())
                if len(contenu) > self.max_bytes:
                    return None, session, "FILE_TOO_LARGE"
        except FileNotFoundError:
            return None, session, "MISSING_CHUNKS"
        finally:
            self._delete_chunks(session_id, total_chunks)
            self._delete_session(session_id)

        return bytes(contenu), session, None
