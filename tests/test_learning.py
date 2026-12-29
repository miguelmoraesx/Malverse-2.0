"""Critérios de aprendizado, comparação e simulação sem executar uma amostra."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from conftest import CORPUS_SRC
from test_hardening import EXEC_OK, FakeExecutor, allowed_sample  # noqa: F401

from malverse import db, environment, learning, model, replay, runs
from malverse.web.server import Api

ABSENT = CORPUS_SRC / "traces/ausente.json"
PRESENT = CORPUS_SRC / "traces/presente.json"
SUBJECT = "<env>/config.conf"
SID = "sim-config"


def fake(conn, cfg, sid, *lines):
    trace = EXEC_OK + "\n".join(lines) + "\n3.0 +++ exited with 0 +++\n"
    return runs.execute(conn, cfg, sid, executor=FakeExecutor({101: trace}))


def test_contradiction_and_confirmation_keep_both_sources(conn, cfg, allowed_sample):
    sid = allowed_sample.id
    path = cfg.env_dir / "config.conf"
    missing = f'1.1 access("{path}", F_OK) = -1 ENOENT (No such file or directory)'
    first = fake(conn, cfg, sid, missing)
    assert learning.metrics(conn, sid, first.label)["counts"]["unknown"] == 1
    environment.put(conn, cfg, "config.conf", b"ok")
    second = fake(conn, cfg, sid, missing)
    stats = learning.metrics(conn, sid, second.label)
    assert stats["version"] == 2 and stats["produced_version"] == 3
    assert stats["counts"]["contradicted"] == 1
    (conflict,) = stats["contradictions"]
    assert (conflict["before"], conflict["after"]) == ("presente", "ausente")
    assert conflict["evidence_id"] and conflict["env_change_id"]
    third = fake(conn, cfg, sid, missing)
    again = learning.metrics(conn, sid, third.label)
    assert again["counts"]["confirmed"] == 1 and not again["contradictions"]
    assert again["produced_version"] is None
    h = learning.history(conn, sid, SUBJECT, "existência", "sistema_arquivos")
    assert [f["version"] for f in h] == [1, 2, 3, 3]
    assert [f["transition"] for f in h] == ["new", "changed", "contradicted", "confirmed"]
    assert (h[1]["id"], h[2]["id"]) == (conflict["before_id"], conflict["after_id"])
    assert h[2]["lines"][0]["line_no"] == 2
    assert "ENOENT" in h[2]["lines"][0]["raw_line"]
    assert h[3]["run_label"] == third.label
    assert stats == learning.metrics(conn, sid, second.label)


def test_replay_is_offline_and_cannot_change_real_facts(conn, cfg, allowed_sample, monkeypatch):
    sid = allowed_sample.id
    fake(
        conn,
        cfg,
        sid,
        f'1.1 access("{cfg.env_dir}/config.conf", F_OK) = -1 ENOENT (No such file or directory)',
    )
    real = model.view(conn, sid)

    def never(*args, **kw):
        pytest.fail("importação tentou executar ou sincronizar o ambiente")

    with monkeypatch.context() as m:
        m.setattr(environment, "sync", never)
        m.setattr(subprocess, "Popen", never)
        for path in (ABSENT, PRESENT, PRESENT):
            r = replay.import_run(conn, cfg, path)
    assert r.sample_id == SID
    assert model.view(conn, sid) == real
    assert model.current_version(conn, SID) == 2
    assert model.view(conn, SID, real_only=True) == []
    assert model.diff(conn, SID, 2, real_only=True)["added"] == []
    assert all(f["simulated"] for f in model.view(conn, SID))
    assert not (cfg.runs_dir / SID).exists()
    assert not conn.execute("SELECT 1 FROM allowlist WHERE source LIKE 'scenario:%'").fetchone()
    with pytest.raises(ValueError, match="simulado"):
        runs.execute(conn, cfg, SID)
    environment.put(conn, cfg, "config.conf", b"x")
    assert model.current_version(conn, SID) == 2 and model.current_version(conn, sid) == 2
    second = learning.metrics(conn, SID, "RUN-002")
    assert second["counts"]["changed"] == 1 and second["counts"]["contradicted"] == 0
    assert learning.metrics(conn, SID, "RUN-003")["counts"]["confirmed"] == 4


def test_compare_uses_bytes_and_ignores_pid_and_timestamp(conn, cfg, tmp_path):
    replay.import_run(conn, cfg, PRESENT)
    data = json.loads(PRESENT.read_text())
    lines = data["traces"].pop("202")
    data["traces"]["380"] = [line.replace("2.", "5.", 1) for line in lines]
    src = tmp_path / "other.json"
    src.write_text(json.dumps(data))
    replay.import_run(conn, cfg, src)
    same = learning.compare(conn, SID, "RUN-001", "RUN-002")
    assert same["common"] == 4 and all(not r["only"] for r in same["runs"])
    assert same["environment_changed"] is None
    data["traces"]["380"][2] = '5.2 read(3</demo/env/config.conf>, "o", 4096) = 1'
    src.write_text(json.dumps(data))
    replay.import_run(conn, cfg, src)
    diff = learning.compare(conn, SID, "RUN-001", "RUN-003")
    assert diff["common"] == 3
    assert [r["only"][0]["detail"]["bytes_read"] for r in diff["runs"]] == [2, 1]
    assert diff["runs"][1]["only"][0]["lines"] == ["trace.380:3"]
    assert model.current_version(conn, SID) == 1
    with pytest.raises(ValueError):
        learning.compare(conn, SID, "run-001", "RUN-001")


@pytest.mark.parametrize(
    "update",
    [
        {"exit_code": 0},
        {"scenario": "../x"},
        {"traces": {}},
        {"traces": {"foo": []}},
        {"traces": {"42": ['1.0 execve("x", [], NULL) = 0']}},
        {"run_dir": "/demo/env/nested"},
        {"env_dir": "."},
    ],
)
def test_invalid_replay_has_no_side_effects(conn, cfg, tmp_path, update):
    data = json.loads(ABSENT.read_text()) | update
    p = tmp_path / "invalid.json"
    p.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        replay.import_run(conn, cfg, p)
    assert conn.execute("SELECT count(*) FROM samples").fetchone()[0] == 0


def test_import_rollback_includes_trace_and_sample(conn, cfg, monkeypatch):
    def fail(*args, **kw):
        raise RuntimeError("ingestão interrompida")

    monkeypatch.setattr(model, "ingest_run", fail)
    with pytest.raises(RuntimeError, match="interrompida"):
        replay.import_run(conn, cfg, ABSENT)
    for table in ["samples", "runs", "trace_lines", "facts", "model_versions"]:
        assert not conn.execute(f"SELECT 1 FROM {table}").fetchone()


def test_partial_and_failed_collection_are_not_convergence(conn, cfg, allowed_sample, monkeypatch):
    sid = allowed_sample.id
    incomplete = fake(conn, cfg, sid, '1.2 openat(AT_FDCWD, "/w/x", O_RDONLY <unfinished ...>')
    assert learning.metrics(conn, sid, incomplete.label)["coverage"] == "partial"
    unparsed = fake(conn, cfg, sid, "texto ignorado")
    assert learning.metrics(conn, sid, unparsed.label)["coverage"] == "partial"

    ingest = model.ingest_run

    def fail(*args, **kw):
        ingest(*args, **kw)
        raise RuntimeError("teste de coleta")

    monkeypatch.setattr(model, "ingest_run", fail)
    failed = fake(conn, cfg, sid, "1.2 getpid() = 101")
    stats = learning.metrics(conn, sid, failed.label)
    assert failed.status == "completed" and stats["counts"] is None
    assert stats["coverage"] == "unavailable"
    assert not conn.execute("SELECT 1 FROM evidence WHERE run_id=?", (failed.id,)).fetchone()
    with pytest.raises(ValueError, match="coleta"):
        learning.compare(conn, sid, incomplete.label, failed.label)


def test_native_run_reserves_workspace(conn, cfg, allowed_sample):
    sid = allowed_sample.id

    class Nested(FakeExecutor):
        def run(self, *args):
            other = db.connect(cfg)
            try:
                with pytest.raises(RuntimeError, match="em andamento"):
                    fake(other, cfg, sid)
            finally:
                other.close()
            return super().run(*args)

    result = runs.execute(
        conn, cfg, sid, executor=Nested({1: EXEC_OK + "2.0 +++ exited with 0 +++\n"})
    )
    assert result.status == "completed"
    assert len(runs.list_for_sample(conn, sid)) == 1


def test_api_totals_and_history_beyond_trace_page(conn, cfg, allowed_sample):
    sid = allowed_sample.id
    r = fake(
        conn,
        cfg,
        sid,
        *(["1.1 getpid() = 101"] * 5000),
        '1.2 access("/demo/x", F_OK) = -1 ENOENT (No such file or directory)',
    )
    detail = Api(cfg, CORPUS_SRC).run_detail(conn, sid, r.label)
    assert detail["truncated"] and not any(row["errno"] for row in detail["lines"])
    assert detail["summary"]["errors"] == 1
    (entry,) = learning.history(conn, sid, "/demo/x", "existência")
    assert entry["lines"][0]["line_no"] == 5002


def test_cli_scenarios(tmp_path):
    def cli(*args):
        return subprocess.check_output(
            [sys.executable, "-m", "malverse.cli", "--workspace", str(tmp_path), *args], text=True
        )

    assert "SIMULADO" in cli("import-run", str(ABSENT))
    cli("import-run", str(PRESENT))
    assert "SIMULADO" in cli("show", SID, "RUN-002")
    assert "trace.202:3" in cli("history", SID, SUBJECT, "--attribute", "acesso")
    assert json.loads(cli("metrics", SID, "--json"))[1]["counts"]["new"] == 3
    assert json.loads(cli("compare", SID, "RUN-001", "RUN-002", "--json"))["simulated"]
