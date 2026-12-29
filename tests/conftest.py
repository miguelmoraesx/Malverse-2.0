from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from malverse import corpus, db
from malverse.config import load_config

REPO = Path(__file__).resolve().parent.parent
CORPUS_SRC = REPO / "corpus"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _isolation_available() -> bool:
    if not (shutil.which("strace") and shutil.which("unshare") and shutil.which("cc")):
        return False
    return subprocess.run(["unshare", "-Un", "true"], capture_output=True).returncode == 0


requires_isolation = pytest.mark.skipif(
    not _isolation_available(), reason="strace, unshare -Un ou cc indisponível"
)


@pytest.fixture
def cfg(tmp_path):
    return load_config(tmp_path / "ws")


@pytest.fixture
def conn(cfg):
    c = db.connect(cfg)
    yield c
    c.close()


@pytest.fixture
def built_corpus(conn, cfg):
    """Corpus compilado pela ferramenta e registrado na lista permitida."""
    return corpus.build(conn, cfg, CORPUS_SRC)


@pytest.fixture
def canary(tmp_path):
    """Compila o canário FORA do corpus. Devolve (binário, arquivo que ele cria se rodar)."""
    marker = tmp_path / "canary-ran"
    out = tmp_path / "canary"
    subprocess.run(
        ["cc", f'-DCANARY_PATH="{marker}"', "-o", str(out), str(FIXTURES / "canary.c")],
        check=True,
    )
    return out, marker
