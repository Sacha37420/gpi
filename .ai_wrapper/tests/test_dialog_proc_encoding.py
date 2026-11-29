"""`dialog_proc.main()` doit forcer l'UTF-8 sur stdin/stdout, quelle que soit
la locale du processus.

Le parent (`gate.py`) lit toujours la sortie du sous-processus en UTF-8 strict
(`subprocess.run(..., encoding="utf-8", errors="replace")`). Sans un
`reconfigure()` explicite ici, ce processus ecrirait avec l'encodage par
defaut de la locale -- cp1252 sur un Windows francais -- et un chemin de
dossier accentue reviendrait corrompu cote parent (issue #5 : `workspace_select`
refuse tout dossier dont le nom contient un accent).

Ces tests simulent une locale non UTF-8 en construisant des flux `TextIOWrapper`
explicitement encodes en cp1252 autour de `sys.stdin`/`sys.stdout`, sans lancer
de vrai sous-processus ni de fenetre.
"""

from __future__ import annotations

import io
import json
from typing import Any

from aiw.approval import dialog_proc


def test_stdout_est_ecrit_en_utf8_malgre_une_locale_non_utf8(monkeypatch) -> None:
    monkeypatch.setattr(dialog_proc, "run", lambda payload: {"ok": True, "path": "Dossier Accentué"})

    stdin_wrapper = io.TextIOWrapper(io.BytesIO(b"{}"), encoding="cp1252")
    stdout_buffer = io.BytesIO()
    stdout_wrapper = io.TextIOWrapper(stdout_buffer, encoding="cp1252")

    monkeypatch.setattr(dialog_proc.sys, "stdin", stdin_wrapper)
    monkeypatch.setattr(dialog_proc.sys, "stdout", stdout_wrapper)

    dialog_proc.main()

    # Decode strictement en UTF-8, comme le fait `run_dialog_process` (gate.py) :
    # un octet cp1252 pour "é" romprait ce decodage ou produirait un caractere de
    # remplacement, jamais le bon accent.
    result = json.loads(stdout_buffer.getvalue().decode("utf-8"))
    assert result["path"] == "Dossier Accentué"


def test_stdin_est_lu_en_utf8_malgre_une_locale_non_utf8(monkeypatch) -> None:
    payload = {"kind": "folder", "initial": "Étude Accentuée"}
    recu: dict[str, Any] = {}

    def fake_run(p: dict[str, Any]) -> dict[str, Any]:
        recu["initial"] = p.get("initial")
        return {"ok": True, "path": "peu importe"}

    monkeypatch.setattr(dialog_proc, "run", fake_run)

    # Le parent encode toujours son payload en UTF-8 (`input=json.dumps(...)`,
    # `encoding="utf-8"` sur `subprocess.run`) : le flux d'entree porte donc de
    # vrais octets UTF-8, quelle que soit la locale de CE processus-ci.
    stdin_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    stdin_wrapper = io.TextIOWrapper(io.BytesIO(stdin_bytes), encoding="cp1252")
    stdout_wrapper = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")

    monkeypatch.setattr(dialog_proc.sys, "stdin", stdin_wrapper)
    monkeypatch.setattr(dialog_proc.sys, "stdout", stdout_wrapper)

    dialog_proc.main()

    assert recu["initial"] == "Étude Accentuée"
