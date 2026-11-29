from __future__ import annotations

import os
from pathlib import Path

import pytest

# Doit etre positionne avant tout import de `aiw` : `AutoApproveGate` refuse de
# s'instancier hors contexte de test, et c'est voulu.
os.environ["AIW_TESTING"] = "1"

from aiw.approval import AutoApproveGate  # noqa: E402
from aiw.config import Config  # noqa: E402
from aiw.runtime import Runtime  # noqa: E402
from aiw.security import CommandGuard, WorkspaceGuard  # noqa: E402


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "atelier"
    root.mkdir()
    (root / "sous-dossier").mkdir()
    (root / "notes.txt").write_text("bonjour", encoding="utf-8")
    return root


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    other = tmp_path / "ailleurs"
    other.mkdir()
    (other / "secret.txt").write_text("interdit", encoding="utf-8")
    return other


@pytest.fixture
def guard(workspace: Path) -> WorkspaceGuard:
    return WorkspaceGuard(workspace)


@pytest.fixture
def config(tmp_path: Path, workspace: Path) -> Config:
    cfg = Config()
    cfg.workspace_root = str(workspace)
    cfg.audit.path = str(tmp_path / "audit.jsonl")
    return cfg


@pytest.fixture
def command_guard(config: Config, guard: WorkspaceGuard) -> CommandGuard:
    return CommandGuard(config.commands, guard)


@pytest.fixture
def runtime(config: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Runtime:
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "aiw-home"))
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "aiw-home" / "config.json"))
    return Runtime(config=config, gate=AutoApproveGate())
