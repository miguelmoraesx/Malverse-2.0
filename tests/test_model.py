"""Modelo de ambiente: schema v2, só acréscimos, versões, ambiente, simulado e o aceite Q5."""

from __future__ import annotations

import json
import sqlite3

import pytest
from conftest import CORPUS_SRC, requires_isolation
from test_hardening import FakeExecutor, allowed_sample  # noqa: F401 (fixture)

from malverse import db, environment, learning, model, runs, samples
from malverse.config import load_config

SIMULADO = CORPUS_SRC / "simulado"
# Trace completo e determinístico: exec da amostra, leitura de um arquivo do sistema, saída 0.
TRACE_OK = (
    '1.0 execve("./sample", ["./sample"], 0x7ffd /* 2 vars */) = 0\n'
    '1.1 openat(AT_FDCWD</w>, "/etc/hostname", O_RDONLY) = 3</etc/hostname>\n'
    "1.2 +++ exited with 0 +++\n"
)


def _submit(conn, cfg, name):
    return samples.register(conn, cfg, cfg.corpus_build_dir / name).id


def _facts(conn, sid, **kw):
    return {(f["domain"], f["subject"], f["attribute"]): f for f in model.view(conn, sid, **kw)}


def _run(conn, cfg, sid, timeout=10):
    return runs.execute(conn, cfg, sid, timeout_s=timeout)


def _row(conn, run):
    return conn.execute("SELECT * FROM runs WHERE id = ?", (run.id,)).fetchone()


# ---------- schema ----------
def test_new_db_is_v2_with_model_tables(conn):
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"evidence", "evidence_lines", "facts", "model_versions", "env_changes"} <= tables
    cols = {r[1] for r in conn.execute("PRAGMA table_info(runs)")}
    assert {"model_version", "diagnosis", "env_before", "env_after"} <= cols


def test_v1_database_is_migrated_without_losing_data(tmp_path):
    from importlib import resources

    cfg = load_config(tmp_path / "old")
    cfg.workspace.mkdir(parents=True)
    old = sqlite3.connect(cfg.db_path)
    old.executescript(resources.files("malverse").joinpath("schema.sql").read_text())
    old.execute("PRAGMA user_version = 1")
    old.execute("INSERT INTO samples VALUES ('abc', 'abcd', 'x', 1, '/x', 't')")
    old.commit()
    old.close()
    conn = db.connect(cfg)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    assert conn.execute("SELECT original_name FROM samples").fetchone()[0] == "x"
    conn.close()


@pytest.mark.parametrize(
    "table", ["facts", "model_versions", "env_changes", "evidence", "evidence_lines"]
)
def test_append_only_triggers_exist(conn, table):
    sql = " ".join(
        r[0]
        for r in conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND tbl_name = ?", (table,)
        )
    ).upper()
    assert "BEFORE UPDATE" in sql and "BEFORE DELETE" in sql and "RAISE(ABORT" in sql


def test_triggers_abort_update_and_delete(conn, cfg):
    environment.put(conn, cfg, "x.conf", b"1")
    for sql in ("UPDATE env_changes SET size = 0", "DELETE FROM env_changes"):
        with pytest.raises(sqlite3.DatabaseError, match="acréscimo"):
            conn.execute(sql)


# ---------- versão ----------
def test_v0_is_empty(conn, cfg, allowed_sample):
    assert model.current_version(conn, allowed_sample.id) == 0
    assert model.view(conn, allowed_sample.id) == []
    (v0,) = model.versions(conn, allowed_sample.id)
    assert v0["version"] == 0


def test_same_facts_do_not_create_a_new_version(conn, cfg, allowed_sample):
    ex = FakeExecutor({101: TRACE_OK})
    r1 = runs.execute(conn, cfg, allowed_sample.id, executor=ex)
    v1 = model.current_version(conn, allowed_sample.id)
    r2 = runs.execute(conn, cfg, allowed_sample.id, executor=ex)
    assert v1 >= 1
    assert model.current_version(conn, allowed_sample.id) == v1
    assert _row(conn, r1)["model_version"] == 0
    assert _row(conn, r2)["model_version"] == v1


def test_failed_runs_produce_no_facts_but_a_diagnosis(conn, cfg, allowed_sample):
    r = runs.execute(conn, cfg, allowed_sample.id, executor=FakeExecutor({}, raises=OSError("x")))
    assert r.status.value == "executor_error"
    assert model.view(conn, allowed_sample.id) == []
    assert "ambiente de análise" in _row(conn, r)["diagnosis"]


# ---------- ambiente (Q9, A2, M3, M4, B3) ----------
class WritesEnv(FakeExecutor):
    """Executor falso que, como uma amostra faria, escreve em data/env/ durante a run."""

    def __init__(self, cfg):
        super().__init__({101: TRACE_OK})
        self.cfg = cfg

    def run(self, binary, work_dir, evidence_dir, timeout_s):
        self.cfg.env_dir.mkdir(parents=True, exist_ok=True)
        (self.cfg.env_dir / "marker").write_text("escrito pela amostra")
        return super().run(binary, work_dir, evidence_dir, timeout_s)


def test_sample_writes_to_env_are_never_assumed(conn, cfg, allowed_sample):
    r = runs.execute(conn, cfg, allowed_sample.id, executor=WritesEnv(cfg))
    change = conn.execute("SELECT * FROM env_changes WHERE name = 'marker'").fetchone()
    assert change["origin"] == "run" and change["run_id"] == r.id
    facts = _facts(conn, allowed_sample.id)
    marker = facts[("sistema_arquivos", "<env>/marker", "existência")]
    assert marker["provenance"] == "observado"
    assert "Autoria indeterminada" in marker["note"]
    assert marker["evidence_id"] is None
    assert not [f for f in facts.values() if f["provenance"] == "assumido"]
    row = _row(conn, r)
    assert row["env_before"] != row["env_after"]
    # a próxima run não "detecta" a escrita como preparação do analista
    runs.execute(conn, cfg, allowed_sample.id, executor=FakeExecutor({101: TRACE_OK}))
    origins = [
        c["origin"] for c in conn.execute("SELECT origin FROM env_changes WHERE name='marker'")
    ]
    assert origins == ["run"]


def test_first_sync_is_a_baseline_without_assumed_facts(conn, cfg, allowed_sample):
    cfg.env_dir.mkdir(parents=True, exist_ok=True)
    (cfg.env_dir / "pre.conf").write_text("antes de tudo")
    runs.execute(conn, cfg, allowed_sample.id, executor=FakeExecutor({101: TRACE_OK}))
    origins = {c["origin"] for c in conn.execute("SELECT origin FROM env_changes")}
    assert origins == {"baseline"}
    assert not [f for f in model.view(conn, allowed_sample.id) if f["provenance"] == "assumido"]


def test_env_put_records_interface_change(conn, cfg):
    environment.put(conn, cfg, "a.conf", b"1")
    environment.put(conn, cfg, "a.conf", b"2")
    environment.delete(conn, cfg, "a.conf")
    rows = conn.execute("SELECT action, origin FROM env_changes ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [
        ("created", "interface"),
        ("modified", "interface"),
        ("deleted", "interface"),
    ]
    with pytest.raises(ValueError):
        environment.put(conn, cfg, "../fora", b"x")


# ---------- aceite Q5 (integração real) ----------
@requires_isolation
def test_q5_acceptance(conn, cfg, built_corpus):
    sid = _submit(conn, cfg, "config_check")
    conf = ("sistema_arquivos", "<env>/config_check.conf", "existência")

    r1 = _run(conn, cfg, sid)
    assert r1.exit_code == 2 and _row(conn, r1)["model_version"] == 0
    assert model.current_version(conn, sid) == 1
    v1 = _facts(conn, sid)
    assert v1[conf]["provenance"] == "observado" and v1[conf]["value"] == "ausente"
    assert v1[conf]["run_label"] == "RUN-001" and v1[conf]["trace_line_ids"]
    line = conn.execute(
        "SELECT raw_line FROM trace_lines WHERE id = ?", (v1[conf]["trace_line_ids"][0],)
    ).fetchone()[0]
    assert "config_check.conf" in line and "ENOENT" in line
    unknown = ("sistema_arquivos", "<env>/config_check.conf", "conteúdo esperado")
    assert v1[unknown]["provenance"] == "desconhecido"
    assert "possível causa" in _row(conn, r1)["diagnosis"]

    environment.put(conn, cfg, "config_check.conf", b"modo=teste\n")
    assert model.current_version(conn, sid) == 2
    v2 = model.versions(conn, sid)[-1]
    assert v2["cause_kind"] == "env_change"
    f2 = _facts(conn, sid)
    assert f2[conf]["provenance"] == "assumido" and f2[conf]["value"] == "presente"
    assert ("sistema_arquivos", "<env>/config_check.conf", "conteúdo") in f2

    r2 = _run(conn, cfg, sid)
    assert r2.exit_code == 0 and _row(conn, r2)["model_version"] == 2
    assert model.current_version(conn, sid) == 3
    f3 = _facts(conn, sid)
    assert f3[conf]["provenance"] == "observado" and f3[conf]["value"] == "presente"
    assert f3[("sistema_arquivos", "<env>/config_check.conf", "acesso")]["value"] == "lido"
    assert f3[("sistema_arquivos", "<run>/work/output.txt", "acesso")]["value"] == "escrito"
    assert f3[unknown]["provenance"] == "desconhecido"  # ainda não sabemos o formato
    d3 = model.diff(conn, sid, 3)
    assert ("sistema_arquivos", "<run>/work/output.txt", "acesso") in {
        (f["domain"], f["subject"], f["attribute"]) for f in d3["added"]
    }

    r3 = _run(conn, cfg, sid)
    assert model.current_version(conn, sid) == 3
    assert _row(conn, r3)["model_version"] == 3

    # a v1 continua reconstruível
    old = _facts(conn, sid, version=1)
    assert old[conf]["value"] == "ausente" and old[conf]["provenance"] == "observado"


@requires_isolation
def test_shell_change_is_detected_before_the_next_run(conn, cfg, built_corpus):
    sid = _submit(conn, cfg, "config_check")
    _run(conn, cfg, sid)
    (cfg.env_dir / "config_check.conf").write_text("pelo shell")
    _run(conn, cfg, sid)
    origins = [
        r[0]
        for r in conn.execute("SELECT origin FROM env_changes WHERE name = 'config_check.conf'")
    ]
    assert origins == ["detectado"]
    causes = [v["cause_kind"] for v in model.versions(conn, sid)]
    assert causes == ["inicial", "run", "env_change", "run"]


@requires_isolation
@pytest.mark.parametrize("name", ["config_check", "net_probe", "fork_sleep", "fork_setsid"])
def test_repeated_runs_converge(conn, cfg, built_corpus, name):
    sid = _submit(conn, cfg, name)
    _run(conn, cfg, sid, timeout=1.5)
    v = model.current_version(conn, sid)
    assert v == 1  # a primeira run aprende; as seguintes, sem mudança no ambiente, não
    for _ in range(2):
        _run(conn, cfg, sid, timeout=1.5)
        latest = model.current_version(conn, sid)
        assert latest == v, model.diff(conn, sid, latest)


@requires_isolation
def test_net_probe_and_setsid_facts(conn, cfg, built_corpus):
    np_ = _submit(conn, cfg, "net_probe")
    _run(conn, cfg, np_)
    f = _facts(conn, np_)
    conn_fact = f[("servicos", "AF_INET 192.0.2.1:80", "conexão")]
    assert "ENETUNREACH" in conn_fact["value"] and conn_fact["provenance"] == "observado"

    fs = _submit(conn, cfg, "fork_setsid")
    _run(conn, cfg, fs, timeout=1.5)
    f = _facts(conn, fs)
    assert f[("processos", "árvore de processos", "processos filhos criados")]["value"] == "1"
    assert ("processos", "árvore de processos", "nova sessão (setsid)") in f


# ---------- simulado (Q10, A4) ----------
@requires_isolation
def test_simulated_facts_are_marked_and_separable(conn, cfg, built_corpus):
    sid = _submit(conn, cfg, "config_check")
    _run(conn, cfg, sid)
    v = model.current_version(conn, sid)
    assert model.load_simulated(conn, cfg, sid, SIMULADO) == v + 1
    sim = [f for f in model.view(conn, sid) if f["simulated"]]
    assert sim and all(f["provenance"] == "sugerido_simbolico" for f in sim)
    assert model.load_simulated(conn, cfg, sid, SIMULADO) is None  # mesmo JSON: sem versão
    assert not [f for f in model.view(conn, sid, real_only=True) if f["simulated"]]


def test_simulated_cannot_use_observed_vocabulary(conn, cfg, allowed_sample, tmp_path):
    conn.execute(
        "UPDATE allowlist SET source = 'corpus:fake' WHERE sha256 = ?", (allowed_sample.sha256,)
    )
    conn.commit()
    (tmp_path / "fake.json").write_text(
        json.dumps(
            {
                "facts": [
                    {
                        "domain": "sistema_arquivos",
                        "subject": "<env>/a",
                        "attribute": "existência",
                        "value": "presente",
                    }
                ]
            }
        )
    )
    with pytest.raises(ValueError, match="vocabulário"):
        model.load_simulated(conn, cfg, allowed_sample.id, tmp_path)
    assert model.view(conn, allowed_sample.id) == []


def test_simulate_outside_corpus_fails(conn, cfg, canary):
    s = samples.register(conn, cfg, canary[0])
    with pytest.raises(LookupError):
        model.load_simulated(conn, cfg, s.id, SIMULADO)


def test_simulated_json_files_are_valid():
    files = sorted(SIMULADO.glob("*.json"))
    assert files
    for p in files:
        data = json.loads(p.read_text())
        for f in data["facts"]:
            assert f["attribute"] not in model.OBSERVED_ATTRIBUTES
            assert f["domain"] in model.DOMAINS


# ---------- regressões da contestação do diff (code-reviewer, MVP-1) ----------
def _fake_running_run(conn, cfg, sample):
    with conn:
        conn.execute(
            "INSERT INTO runs (label, sample_id, seq, status, started_at, timeout_s)"
            " VALUES ('RUN-900', ?, 900, 'running', ?, 30)",
            (sample.id, samples.now()),
        )


def test_no_detected_sync_while_another_run_is_running(conn, cfg, allowed_sample):
    _fake_running_run(conn, cfg, allowed_sample)
    cfg.env_dir.mkdir(parents=True, exist_ok=True)
    (cfg.env_dir / "x").write_text("escrito durante a run de outro processo")
    environment.sync(conn, cfg, "detectado")
    assert conn.execute("SELECT COUNT(*) FROM env_changes").fetchone()[0] == 0
    with pytest.raises(RuntimeError, match="em andamento"):
        environment.put(conn, cfg, "y.conf", b"1")


def test_stale_running_row_does_not_block_forever(conn, cfg, allowed_sample):
    with conn:
        conn.execute(
            "INSERT INTO runs (label, sample_id, seq, status, started_at, timeout_s)"
            " VALUES ('RUN-901', ?, 901, 'running', '2000-01-01T00:00:00+00:00', 30)",
            (allowed_sample.id,),
        )
    environment.put(conn, cfg, "y.conf", b"1")


class WritesThenFails(WritesEnv):
    def run(self, binary, work_dir, evidence_dir, timeout_s):
        self.cfg.env_dir.mkdir(parents=True, exist_ok=True)
        (self.cfg.env_dir / "x").write_text("escrito antes de o executor falhar")
        raise OSError("executor quebrou no meio")


def test_executor_error_records_env_change_but_no_facts(conn, cfg, allowed_sample):
    r = runs.execute(conn, cfg, allowed_sample.id, executor=WritesThenFails(cfg))
    assert r.status.value == "executor_error"
    (c,) = conn.execute("SELECT origin, run_id FROM env_changes WHERE name = 'x'").fetchall()
    assert tuple(c) == ("run", r.id)
    assert conn.execute("SELECT COUNT(*) FROM facts").fetchone()[0] == 0
    # a próxima run boa não absorve fatos da run que falhou
    r2 = runs.execute(conn, cfg, allowed_sample.id, executor=FakeExecutor({101: TRACE_OK}))
    assert all(
        f["run_id"] == r2.id for f in model.view(conn, allowed_sample.id, include_noise=True)
    )


def test_env_symlinks_are_never_followed_but_are_recorded(conn, cfg, tmp_path):
    secret = tmp_path / "segredo"
    secret.write_text("não pode aparecer")
    cfg.env_dir.mkdir(parents=True, exist_ok=True)
    environment.sync(conn, cfg, "detectado")  # baseline vazia
    (cfg.env_dir / "link").symlink_to(secret)
    environment.sync(conn, cfg, "detectado")
    (c,) = conn.execute("SELECT name, sha256 FROM env_changes WHERE name = 'link'").fetchall()
    assert c["sha256"].startswith("link:")
    with pytest.raises((OSError, ValueError)):
        environment.read(cfg, "link")


def test_interrupted_run_gets_a_diagnosis(conn, cfg, allowed_sample):
    with pytest.raises(KeyboardInterrupt):
        runs.execute(
            conn, cfg, allowed_sample.id, executor=FakeExecutor({}, raises=KeyboardInterrupt())
        )
    row = conn.execute("SELECT status, diagnosis FROM runs").fetchone()
    assert row["status"] == "executor_error" and "ambiente de análise" in row["diagnosis"]


def test_simulated_vocabulary_check_ignores_case(conn, cfg, allowed_sample, tmp_path):
    conn.execute(
        "UPDATE allowlist SET source = 'corpus:fake' WHERE sha256 = ?", (allowed_sample.sha256,)
    )
    conn.commit()
    (tmp_path / "fake.json").write_text(
        json.dumps({"facts": [{"domain": "processos", "subject": "x", "attribute": "Existência"}]})
    )
    with pytest.raises(ValueError, match="vocabulário"):
        model.load_simulated(conn, cfg, allowed_sample.id, tmp_path)


def test_immediate_refuses_to_commit_callers_pending_transaction(conn):
    conn.execute("INSERT INTO allowlist VALUES ('zz', 'teste', 't')")
    assert conn.in_transaction
    with pytest.raises(RuntimeError):
        with db.immediate(conn):
            pass
    conn.rollback()


@requires_isolation
def test_compare_config_with_content_and_empty_file(conn, cfg, built_corpus):
    sid = _submit(conn, cfg, "config_check")
    environment.put(conn, cfg, "config_check.conf", b"modo=teste")
    full = _run(conn, cfg, sid)
    environment.put(conn, cfg, "config_check.conf", b"")
    empty = _run(conn, cfg, sid)
    assert full.exit_code == empty.exit_code == 0
    diff = learning.compare(conn, sid, full.label, empty.label)
    assert diff["environment_changed"] is True
    assert [
        next(e["detail"]["bytes_read"] for e in side["only"] if "bytes_read" in e["detail"])
        for side in diff["runs"]
    ] == [10, 0]
    history = learning.history(conn, sid, "<env>/config_check.conf", "acesso")
    assert [f["value"] for f in history] == ["lido", "leitura de 0 bytes"]
    assert all("read(" in f["lines"][0]["raw_line"] for f in history)
