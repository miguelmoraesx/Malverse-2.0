"""Interface web local: API, segurança básica e a mesma política da CLI."""

from __future__ import annotations

import http.client
import json
import threading
import urllib.parse

import pytest
from conftest import CORPUS_SRC, requires_isolation

from malverse import model
from malverse.config import load_config
from malverse.web.server import make_server


@pytest.fixture
def web(tmp_path):
    cfg = load_config(tmp_path / "ws")
    srv = make_server(cfg, CORPUS_SRC, port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    port = srv.server_address[1]

    class Client:
        token = srv.token
        workspace = cfg.workspace

        def req(self, method, path, body=None, headers=None, token=True, host=None):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            h = {"Host": host or f"127.0.0.1:{port}"}
            if token:
                h["X-Malverse-Token"] = srv.token
            h.update(headers or {})
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
                h["Content-Type"] = "application/json"
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            data = r.read()
            c.close()
            ctype = r.getheader("Content-Type", "")
            return r.status, (json.loads(data) if "json" in ctype else data.decode())

        def upload(self, path):
            return self.req(
                "POST",
                "/api/samples",
                body=path.read_bytes(),
                headers={"X-Filename": urllib.parse.quote(path.name)},
            )

    yield Client()
    srv.shutdown()
    srv.server_close()


def test_index_is_served_with_token(web):
    status, html = web.req("GET", "/", token=False)
    assert status == 200
    assert web.token in html and "MalVerse" in html


def test_api_requires_token(web):
    status, _ = web.req("GET", "/api/state", token=False)
    assert status == 403


def test_foreign_host_is_rejected(web):
    status, _ = web.req("GET", "/api/state", host="evil.example:80")
    assert status == 403


def test_state_starts_empty(web):
    status, st = web.req("GET", "/api/state")
    assert status == 200
    assert st["samples"] == [] and st["corpus"] == [] and st["env"] == []


def test_upload_registers_without_running(web, canary):
    binary, marker = canary
    status, s = web.upload(binary)
    assert status == 201
    assert s["id"] == s["sha256"][:12] and s["original_name"] == "canary"
    assert not marker.exists()
    _, st = web.req("GET", "/api/state")
    assert [x["id"] for x in st["samples"]] == [s["id"]]


@requires_isolation
def test_uploaded_binary_outside_corpus_is_refused(web, canary):
    binary, marker = canary
    _, s = web.upload(binary)
    status, r = web.req("POST", f"/api/samples/{s['id']}/runs", body={"timeout": 5})
    assert status == 200
    assert r["status"] == "refused"
    assert not marker.exists()


@requires_isolation
def test_build_run_and_inspect_corpus_binary(web):
    status, b = web.req("POST", "/api/corpus/build")
    assert status == 200 and "config_check" in b["built"]
    _, st = web.req("GET", "/api/state")
    item = next(c for c in st["corpus"] if c["name"] == "config_check")
    status, s = web.req("POST", "/api/corpus/config_check/submit")
    assert status == 201 and s["sha256"] == item["sha256"]

    status, r = web.req("POST", f"/api/samples/{s['id']}/runs", body={"timeout": 10})
    assert status == 200 and r["status"] == "completed" and r["exit_code"] == 2

    status, d = web.req("GET", f"/api/samples/{s['id']}/runs/{r['label']}")
    assert status == 200
    assert d["summary"]["syscalls"] > 0
    assert any(p.endswith("/env/config_check.conf") for p in d["summary"]["enoent"])
    assert "missing configuration" in d["stderr"]
    assert any(t["errno"] == "ENOENT" for t in d["lines"])


def test_env_files_crud_and_path_traversal(web):
    status, _ = web.req("PUT", "/api/env/config_check.conf", body=b"modo=teste\n")
    assert status == 200
    _, st = web.req("GET", "/api/state")
    assert [e["name"] for e in st["env"]] == ["config_check.conf"]
    assert (web.workspace / "env" / "config_check.conf").read_text() == "modo=teste\n"

    for bad in ("..%2Fescape", "a%2Fb", ".hidden", "..", "x" * 200):
        status, _ = web.req("PUT", f"/api/env/{bad}", body=b"x")
        assert status == 400, bad
    assert not (web.workspace / "escape").exists()

    status, _ = web.req("DELETE", "/api/env/config_check.conf")
    assert status == 200
    assert not (web.workspace / "env" / "config_check.conf").exists()


def test_unknown_sample_is_404(web):
    status, err = web.req("POST", "/api/samples/000000000000/runs", body={})
    assert status == 404 and "error" in err


def test_env_put_via_api_is_recorded_as_interface_change(web):
    web.req("PUT", "/api/env/a.conf", body=b"1")
    _, st = web.req("GET", "/api/state")
    (c,) = st["env_changes"]
    assert (c["name"], c["action"], c["origin"]) == ("a.conf", "created", "interface")


@requires_isolation
def test_model_endpoint_follows_the_q5_cycle(web):
    web.req("POST", "/api/corpus/build")
    _, s = web.req("POST", "/api/corpus/config_check/submit")
    sid = s["id"]
    _, m0 = web.req("GET", f"/api/samples/{sid}/model")
    assert m0["version"] == 0 and m0["facts"] == [] and m0["simulated_available"]

    web.req("POST", f"/api/samples/{sid}/runs", body={"timeout": 10})
    web.req("PUT", "/api/env/config_check.conf", body=b"modo=teste\n")
    _, r2 = web.req("POST", f"/api/samples/{sid}/runs", body={"timeout": 10})
    _, d = web.req("GET", f"/api/samples/{sid}/runs/{r2['label']}")
    assert d["run"]["model_version"] == 2 and d["produced_version"] == 3
    assert d["run"]["diagnosis"].startswith("run complete")

    _, m = web.req("GET", f"/api/samples/{sid}/model")
    assert m["latest"] == 3 and [v["cause_kind"] for v in m["versions"]] == [
        "inicial",
        "run",
        "env_change",
        "run",
    ]
    assert any(f["attribute"] == "access" and f["value"] == "read" for f in m["facts"])
    _, m1 = web.req("GET", f"/api/samples/{sid}/model?version=1")
    assert any(f["value"] == "absent" for f in m1["facts"])

    status, sim = web.req("POST", f"/api/samples/{sid}/simulate")
    assert status == 200 and sim["version"] == 4
    _, real = web.req("GET", f"/api/samples/{sid}/model?real=1")
    assert not any(f["simulated"] for f in real["facts"])
    _, with_noise = web.req("GET", f"/api/samples/{sid}/model?noise=1")
    assert any(f["noise"] for f in with_noise["facts"])


def test_state_does_not_write_to_the_database(web):
    (web.workspace / "env").mkdir(parents=True, exist_ok=True)
    (web.workspace / "env" / "x").write_text("1")
    _, st = web.req("GET", "/api/state")
    assert [e["name"] for e in st["env"]] == ["x"] and st["env_changes"] == []


def test_lookup_errors_are_404(web, canary):
    _, s = web.upload(canary[0])
    status, err = web.req("POST", f"/api/samples/{s['id']}/simulate")
    assert status == 404 and "corpus" in err["error"]
    status, _ = web.req("GET", f"/api/samples/{s['id']}/model?version=9")
    assert status == 404


def test_environment_edit_never_returns_partial_text(web):
    data = b"a" * 65535 + "ç".encode() + b"b" * 4463
    assert web.req("PUT", "/api/env/large.conf", body=data)[0] == 200
    assert web.req("GET", "/api/env/large.conf")[1]["content"].encode() == data
    path = web.workspace / "env" / "large.conf"
    for raw in [b"\xff", b"a" * (1024 * 1024 + 1)]:
        path.write_bytes(raw)
        assert web.req("GET", "/api/env/large.conf")[0] == 400
        assert path.read_bytes() == raw


def test_web_history_metrics_comparison_and_virtual_run_refusal(web):
    from malverse import db, replay

    cfg = load_config(web.workspace)
    conn = db.connect(cfg)
    try:
        for name in ("ausente", "presente"):
            replay.import_run(conn, cfg, CORPUS_SRC / "traces" / f"{name}.json")
    finally:
        conn.close()
    base = "/api/samples/sim-config"
    assert web.req("POST", base + "/runs", body={})[0] == 400
    assert web.req("GET", base + "/runs/RUN-002")[1]["metrics"]["counts"]["new"] == 3
    assert (
        web.req("GET", base + "/compare/RUN-001/RUN-002")[1]["runs"][0]["only"][0]["kind"]
        == "file_missing"
    )
    q = urllib.parse.urlencode({"subject": "<env>/config.conf", "attribute": "existence"})
    status, history = web.req("GET", base + "/history?" + q)
    assert status == 200 and len(history) == 2 and history[0]["lines"][0]["line_no"] == 2
    assert web.req("GET", base + "/history")[0] == 400
    assert web.req("GET", base + "/model?real=1")[1]["diff"]["added"] == []


@requires_isolation
def test_api_speaks_portuguese_on_request_and_english_by_default(web):
    web.req("POST", "/api/corpus/build")
    _, s = web.req("POST", "/api/corpus/config_check/submit")
    sid = s["id"]
    web.req("POST", f"/api/samples/{sid}/runs", body={"timeout": 10})
    _, d_en = web.req("GET", f"/api/samples/{sid}/runs/RUN-001")
    assert d_en["run"]["diagnosis"].startswith("terminated with an error (exit 2)")

    pt = {"X-Malverse-Lang": "pt"}
    _, d_pt = web.req("GET", f"/api/samples/{sid}/runs/RUN-001", headers=pt)
    assert d_pt["run"]["diagnosis"] == (
        "terminou com erro (exit 2); possível causa: arquivo esperado ausente no ambiente"
        " simulado: <env>/config_check.conf"
    )
    _, m_pt = web.req("GET", f"/api/samples/{sid}/model", headers=pt)
    assert any(f["attribute"] == "existência" and f["value"] == "ausente" for f in m_pt["facts"])
    assert m_pt["versions"][0]["cause"].startswith("modelo vazio")
    # identificadores não são traduzidos: o front depende deles
    assert {f["domain"] for f in m_pt["facts"]} <= set(model.DOMAINS)
    assert {f["provenance"] for f in m_pt["facts"]} <= set(model.PROVENANCES)

    status, err = web.req("GET", f"/api/samples/{sid}/runs/RUN-999", headers=pt)
    assert status == 404 and err["error"].startswith("execução não encontrada")


def test_every_core_vocabulary_term_has_a_portuguese_translation():
    from malverse import i18n

    for attr in model.OBSERVED_ATTRIBUTES:
        assert i18n.to_pt(attr) != attr, attr
    for f in json.loads((CORPUS_SRC / "simulado" / "config_check.json").read_text())["facts"]:
        for key in ("attribute", "value", "note"):
            assert i18n.to_pt(f[key]) != f[key], f[key]
    assert i18n.to_pt("failed: ENOENT") == "falhou: ENOENT"
    assert i18n.to_pt("something new") == "something new"  # sem tradução: fica em inglês


def test_portuguese_view_keeps_raw_keys_for_follow_up_queries(web):
    """O front consulta /history com os identificadores originais, mesmo com a tela em PT."""
    from malverse import db, replay

    cfg = load_config(web.workspace)
    conn = db.connect(cfg)
    try:
        for name in ("ausente", "presente"):
            replay.import_run(conn, cfg, CORPUS_SRC / "traces" / f"{name}.json")
    finally:
        conn.close()
    pt = {"X-Malverse-Lang": "pt"}
    _, m = web.req("GET", "/api/samples/sim-config/model", headers=pt)
    fact = next(f for f in m["facts"] if f["attribute"] == "existência")
    raw = fact["_raw"]
    assert raw["attribute"] == "existence" and raw["value"] == "present"
    q = urllib.parse.urlencode(
        {
            "subject": raw.get("subject", fact["subject"]),
            "attribute": raw["attribute"],
            "domain": fact["domain"],
        }
    )
    status, history = web.req("GET", "/api/samples/sim-config/history?" + q, headers=pt)
    assert status == 200 and [h["value"] for h in history] == ["ausente", "presente"]
