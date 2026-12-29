"""Configuração do workspace local (banco, amostras, runs, corpus e ambiente)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_TIMEOUT_S = 30.0


@dataclass(frozen=True)
class Config:
    workspace: Path
    timeout_s: float = DEFAULT_TIMEOUT_S

    @property
    def db_path(self) -> Path:
        return self.workspace / "malverse.db"

    @property
    def samples_dir(self) -> Path:
        return self.workspace / "samples"

    @property
    def runs_dir(self) -> Path:
        return self.workspace / "runs"

    @property
    def corpus_build_dir(self) -> Path:
        return self.workspace / "corpus"

    @property
    def env_dir(self) -> Path:
        """Raiz estável do ambiente simulado. Sobrevive entre runs, ao contrário do run_dir."""
        return self.workspace / "env"


def load_config(workspace: Path | str | None = None) -> Config:
    """Usa o workspace passado, ou a variável MALVERSE_HOME, ou ./data."""
    if workspace is None:
        workspace = os.environ.get("MALVERSE_HOME", "data")
    return Config(workspace=Path(workspace).resolve())
