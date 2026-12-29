"""A6 e A7: fluxo completo pela CLI e dados locais fora do Git."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest
from conftest import CORPUS_SRC, REPO, requires_isolation


def cli(ws, *args):
    env = {**os.environ, "MALVERSE_HOME": str(ws)}
    return subprocess.run(
        [sys.executable, "-m", "malverse.cli", *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.integration
@requires_isolation
def test_submit_run_show(tmp_path):
    ws = tmp_path / "ws"
    b = cli(ws, "corpus", "build", "--source", str(CORPUS_SRC))
    assert b.returncode == 0, b.stderr

    s = cli(ws, "submit", str(ws / "corpus" / "config_check"))
    assert s.returncode == 0, s.stderr
    sample_id = s.stdout.split()[0]
    assert len(sample_id) == 12

    r = cli(ws, "run", sample_id)
    assert r.returncode == 0, r.stderr
    assert "RUN-001" in r.stdout and "completed" in r.stdout

    show = cli(ws, "show", sample_id, "RUN-001")
    assert show.returncode == 0, show.stderr
    assert "exit code: 2" in show.stdout
    assert "syscalls:" in show.stdout
    assert "config_check.conf" in show.stdout  # listado entre os arquivos com ENOENT


def test_unknown_sample_fails_cleanly(tmp_path):
    r = cli(tmp_path / "ws", "run", "000000000000")
    assert r.returncode != 0
    assert "Traceback" not in r.stderr


@pytest.mark.skipif(shutil.which("git") is None, reason="git indisponível")
def test_local_data_is_git_ignored():
    r = subprocess.run(
        ["git", "check-ignore", "-q", "data/malverse.db"], cwd=REPO, capture_output=True
    )
    assert r.returncode == 0
