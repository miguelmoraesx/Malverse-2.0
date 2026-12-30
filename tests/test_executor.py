"""A3, A4 e proveniência: execução real do corpus com strace, sem rede, com timeout robusto."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest
from conftest import requires_isolation

from malverse import runs, samples
from malverse.schemas import RunStatus

pytestmark = [pytest.mark.integration, requires_isolation]


def _run(conn, cfg, name, timeout_s=None):
    s = samples.register(conn, cfg, cfg.corpus_build_dir / name)
    return runs.execute(conn, cfg, s.id, timeout_s=timeout_s)


def _pids(run):
    return sorted(int(p.name.split(".")[1]) for p in Path(run.run_dir, "evidence").glob("trace.*"))


def _gone(pid: int) -> bool:
    status = Path(f"/proc/{pid}/status")
    try:
        text = status.read_text()
    except FileNotFoundError:
        return True
    return re.search(r"^State:\s+Z", text, re.M) is not None


def test_no_network_and_trace_lines_stored(conn, cfg, built_corpus):
    r = _run(conn, cfg, "net_probe")
    assert r.status is RunStatus.COMPLETED
    assert r.exit_code == 0  # 0 = a conexão foi bloqueada
    row = conn.execute(
        "SELECT errno FROM trace_lines WHERE run_id=? AND name='connect'", (r.id,)
    ).fetchone()
    assert row is not None and row[0] == "ENETUNREACH"


def test_exit_code_comes_from_trace_and_stderr_is_captured(conn, cfg, built_corpus):
    r = _run(conn, cfg, "config_check")
    assert r.status is RunStatus.COMPLETED
    assert r.exit_code == 2
    stderr = Path(r.run_dir, "evidence", "stderr").read_text()
    assert "missing configuration" in stderr


def test_run_labels_are_sequential_per_sample(conn, cfg, built_corpus):
    a = _run(conn, cfg, "config_check")
    b = _run(conn, cfg, "config_check")
    assert (a.label, b.label) == ("RUN-001", "RUN-002")


def test_run_records_provenance(conn, cfg, built_corpus):
    r = _run(conn, cfg, "config_check")
    row = conn.execute(
        "SELECT argv_json, executed_sha256, strace_version, kernel, executor, env_json"
        " FROM runs WHERE id=?",
        (r.id,),
    ).fetchone()
    argv = json.loads(row[0])
    assert Path(argv[0]).name == "unshare" and argv[1] == "-Un"
    assert Path(argv[2]).name == "strace" and "--kill-on-exit" in argv
    assert row[1] == samples.get(conn, r.sample_id).sha256
    assert row[2] and row[3] and row[4]
    env = json.loads(row[5])
    assert "SSH_AUTH_SOCK" not in env and "HOME" not in env


@pytest.mark.parametrize("name", ["fork_sleep", "fork_setsid"])
def test_timeout_kills_whole_tree(conn, cfg, built_corpus, name):
    t0 = time.monotonic()
    r = _run(conn, cfg, name, timeout_s=1.0)
    assert time.monotonic() - t0 < 20
    assert r.status is RunStatus.TIMEOUT
    pids = _pids(r)
    assert len(pids) == 2  # pai e filho foram traçados
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not all(_gone(p) for p in pids):
        time.sleep(0.1)
    assert all(_gone(p) for p in pids), f"processos vivos após o timeout: {pids}"
