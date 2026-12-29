"""A2 e salvaguardas: nada fora da lista permitida roda, e falha do ambiente não vira resultado."""

from __future__ import annotations

import os
import stat

from conftest import requires_isolation

from malverse import runs, samples
from malverse.executor import LocalStraceExecutor
from malverse.schemas import RunStatus


@requires_isolation
def test_binary_outside_allowlist_is_refused_and_never_runs(conn, cfg, canary, built_corpus):
    binary, marker = canary
    s = samples.register(conn, cfg, binary)
    r = runs.execute(conn, cfg, s.id)
    assert r.status is RunStatus.REFUSED
    assert not marker.exists()
    assert not list((cfg.runs_dir).rglob("trace.*"))


@requires_isolation
def test_tampered_stored_copy_is_refused(conn, cfg, built_corpus):
    s = samples.register(conn, cfg, cfg.corpus_build_dir / "config_check")
    stored = s.stored_path
    os.chmod(stored, stat.S_IRUSR | stat.S_IWUSR)
    with open(stored, "ab") as f:
        f.write(b"\x00adulterado")
    r = runs.execute(conn, cfg, s.id)
    assert r.status is RunStatus.REFUSED
    assert "hash" in (r.error or "").lower()


@requires_isolation
def test_broken_isolation_is_executor_error_not_a_result(conn, cfg, built_corpus):
    s = samples.register(conn, cfg, cfg.corpus_build_dir / "config_check")
    broken = LocalStraceExecutor(unshare="/nonexistent/unshare")
    r = runs.execute(conn, cfg, s.id, executor=broken)
    assert r.status is RunStatus.EXECUTOR_ERROR
    assert r.exit_code is None
    assert not list((cfg.runs_dir).rglob("trace.*"))
