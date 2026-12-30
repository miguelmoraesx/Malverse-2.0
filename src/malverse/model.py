"""Modelo de ambiente: fatos só por acréscimo, com proveniência, e versões calculadas.

- Um fato é uma asserção (domínio, sujeito, atributo) = valor, com proveniência. A tabela
  facts só recebe INSERT (triggers abortam UPDATE/DELETE).
- A visão de uma versão é a última asserção de cada chave até o last_fact_id da versão.
- Uma versão nova só nasce quando o digest da visão (sem ruído) muda (Q8). A v0 é vazia:
  no começo não sabemos quase nada sobre o binário.
- Fatos simulados (Q10) entram como sugerido_simbolico, marcados, e não podem usar o
  vocabulário de atributos do coletor e do ambiente (A4).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from malverse import db, evidence, noise, samples
from malverse.config import Config
from malverse.schemas import LineKind, TraceLine

PROVENANCES = ("observado", "sugerido_simbolico", "assumido", "desconhecido")
DOMAINS = ("libraries", "filesystem", "processes", "services", "system")
DOMAIN_LABELS = {
    "libraries": "Libraries",
    "filesystem": "Filesystem",
    "processes": "Processes",
    "services": "Services and network",
    "system": "System properties",
}
PROVENANCE_LABELS = {
    "observado": "observed",
    "sugerido_simbolico": "symbolic suggestion",
    "assumido": "assumed",
    "desconhecido": "unknown",
}
# Atributos que só o coletor e o ambiente escrevem. O simulado não pode usá-los (A4).
OBSERVED_ATTRIBUTES = frozenset(
    {
        "existence",
        "access",
        "expected content",
        "content",
        "availability",
        "semantics",
        "child processes created",
        "threads created",
        "new session (setsid)",
        "executed",
        "connection",
        "expected response",
        "queried",
    }
)
_KEY = ("domain", "subject", "attribute")


# ---------------- leitura ----------------
def _version_row(conn, sample_id: str, version: int):
    return conn.execute(
        "SELECT * FROM model_versions WHERE sample_id = ? AND version = ?", (sample_id, version)
    ).fetchone()


def _view_rows(conn, sample_id: str, last_fact_id: int | None = None) -> list[sqlite3.Row]:
    limit = last_fact_id if last_fact_id is not None else 2**62
    return conn.execute(
        "SELECT f.*, r.label AS run_label, c.origin AS env_origin FROM facts f"
        " JOIN (SELECT MAX(id) AS id FROM facts WHERE sample_id = ? AND id <= ?"
        "       GROUP BY domain, subject, attribute) m ON m.id = f.id"
        " LEFT JOIN runs r ON r.id = f.run_id"
        " LEFT JOIN env_changes c ON c.id = f.env_change_id"
        " ORDER BY f.domain, f.subject, f.attribute",
        (sample_id, limit),
    ).fetchall()


def _digest(rows) -> str:
    items = sorted(
        (r["domain"], r["subject"], r["attribute"], r["value"], r["provenance"], r["simulated"])
        for r in rows
        if not r["noise"]
    )
    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode()).hexdigest()


def _fact_dict(conn, r) -> dict:
    d = dict(r)
    d["trace_line_ids"] = []
    if r["evidence_id"] is not None:
        d["trace_line_ids"] = [
            x[0]
            for x in conn.execute(
                "SELECT trace_line_id FROM evidence_lines WHERE evidence_id = ?"
                " ORDER BY trace_line_id",
                (r["evidence_id"],),
            )
        ]
    return d


def view(conn, sample_id, version=None, include_noise=False, real_only=False) -> list[dict]:
    """Fatos em vigor numa versão (padrão: a mais recente), sem ruído por padrão."""
    last = None
    if version is not None:
        if version == 0:
            last = 0
        else:
            row = _version_row(conn, sample_id, version)
            if row is None:
                raise LookupError(f"model version does not exist: v{version}")
            last = row["last_fact_id"]
    out = []
    for r in _view_rows(conn, sample_id, last):
        if r["noise"] and not include_noise:
            continue
        if r["simulated"] and real_only:
            continue
        out.append(_fact_dict(conn, r))
    return out


def current_version(conn: sqlite3.Connection, sample_id: str) -> int:
    row = conn.execute(
        "SELECT MAX(version) FROM model_versions WHERE sample_id = ?", (sample_id,)
    ).fetchone()
    return row[0] or 0


def versions(conn: sqlite3.Connection, sample_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT v.*, r.label AS run_label FROM model_versions v"
        " LEFT JOIN runs r ON r.id = v.run_id WHERE v.sample_id = ? ORDER BY v.version",
        (sample_id,),
    ).fetchall()
    if not rows:
        return [
            {
                "version": 0,
                "cause_kind": "inicial",
                "cause": "empty model: we still know almost nothing about the binary",
                "run_id": None,
                "run_label": None,
                "last_fact_id": 0,
                "created_at": None,
            }
        ]
    return [dict(r) for r in rows]


def diff(
    conn: sqlite3.Connection, sample_id: str, version: int, include_noise=False, real_only=False
) -> dict:
    """O que a versão trouxe em relação à anterior: fatos novos e fatos que mudaram."""
    after = {
        tuple(f[k] for k in _KEY): f
        for f in view(conn, sample_id, version, include_noise, real_only)
    }
    before = (
        {
            tuple(f[k] for k in _KEY): f
            for f in view(conn, sample_id, version - 1, include_noise, real_only)
        }
        if version > 0
        else {}
    )
    added = [f for k, f in after.items() if k not in before]
    changed = [
        {"before": before[k], "after": f}
        for k, f in after.items()
        if k in before
        and (before[k]["value"], before[k]["provenance"]) != (f["value"], f["provenance"])
    ]
    return {"version": version, "added": added, "changed": changed}


# ---------------- escrita (sem transação: quem chama abre db.immediate) ----------------
def _insert_fact(conn, sample_id, spec, *, source_kind, noise_flag=False, simulated=False,
                 run_id=None, evidence_id=None, env_change_id=None, note=None) -> int:  # fmt: skip
    if spec.provenance not in PROVENANCES:
        raise ValueError(f"invalid provenance: {spec.provenance}")
    cur = conn.execute(
        "INSERT INTO facts (sample_id, domain, subject, attribute, value, provenance, noise,"
        " simulated, source_kind, run_id, evidence_id, env_change_id, note, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            sample_id,
            spec.domain,
            spec.subject,
            spec.attribute,
            spec.value,
            spec.provenance,
            int(noise_flag),
            int(simulated),
            source_kind,
            run_id,
            evidence_id,
            env_change_id,
            note if note is not None else spec.note,
            samples.now(),
        ),
    )
    return cur.lastrowid


def _ensure_v0(conn, sample_id: str) -> None:
    if _version_row(conn, sample_id, 0) is None:
        conn.execute(
            "INSERT INTO model_versions (sample_id, version, cause_kind, cause, last_fact_id,"
            " digest, created_at) VALUES (?, 0, 'inicial', ?, 0, ?, ?)",
            (
                sample_id,
                "empty model: we still know almost nothing about the binary",
                _digest([]),
                samples.now(),
            ),
        )


def _maybe_version(conn, sample_id: str, cause_kind: str, cause: str, run_id=None) -> int | None:
    """Cria uma versão nova se o conjunto de fatos (sem ruído) mudou. Devolve o número."""
    _ensure_v0(conn, sample_id)
    last = conn.execute(
        "SELECT version, digest FROM model_versions WHERE sample_id = ? ORDER BY version DESC"
        " LIMIT 1",
        (sample_id,),
    ).fetchone()
    digest = _digest(_view_rows(conn, sample_id))
    if digest == last["digest"]:
        return None
    last_fact = conn.execute(
        "SELECT COALESCE(MAX(id), 0) FROM facts WHERE sample_id = ?", (sample_id,)
    ).fetchone()[0]
    version = last["version"] + 1
    conn.execute(
        "INSERT INTO model_versions (sample_id, version, cause_kind, cause, run_id, last_fact_id,"
        " digest, collector_version, noise_version, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            sample_id,
            version,
            cause_kind,
            cause,
            run_id,
            last_fact,
            digest,
            evidence.COLLECTOR_VERSION,
            noise.NOISE_VERSION,
            samples.now(),
        ),
    )
    return version


_ACTION_EN = {"created": "created", "modified": "modified", "deleted": "deleted"}


def _content_value(sha: str | None) -> str:
    if not sha:
        return "none (file deleted)"
    if sha.startswith("link:"):
        return "symbolic link (not followed)"
    return sha[:12]


def _facts_from_run_env_changes(conn, run) -> None:
    """O manifesto prova o estado final. Uma escrita no trace comprova participação."""
    for c in conn.execute(
        "SELECT * FROM env_changes WHERE origin = 'run' AND run_id = ? ORDER BY id", (run["id"],)
    ).fetchall():
        subject = f"<env>/{c['name']}"
        write = conn.execute(
            "SELECT id FROM evidence WHERE run_id=? AND kind='file_written' AND subject=?",
            (run["id"], subject),
        ).fetchone()
        note = f"{_ACTION_EN[c['action']]} during {run['label']}. "
        note += (
            "Write by the sample confirmed. The manifest shows the final state."
            if write
            else "Authorship undetermined."
        )
        present = c["action"] != "deleted"
        for attr, value in (
            ("existence", "present" if present else "absent"),
            ("content", _content_value(c["sha256"])),
        ):
            spec = evidence.FactSpec("filesystem", subject, attr, value, "observado")
            _insert_fact(
                conn,
                run["sample_id"],
                spec,
                source_kind="env_change",
                run_id=run["id"],
                env_change_id=c["id"],
                evidence_id=write["id"] if write else None,
                note=note,
            )


def apply_env_change(conn, change_id: int) -> list[int]:
    """Fatos a partir de uma mudança em data/env/. Devolve as versões criadas."""
    c = conn.execute("SELECT * FROM env_changes WHERE id = ?", (change_id,)).fetchone()
    subject = f"<env>/{c['name']}"
    content = _content_value(c["sha256"])

    if c["origin"] in ("baseline", "run"):
        # baseline: nenhum fato (B3). run: os fatos nascem na coleta da run, e só se ela
        # completou (D12), na mesma transação da versão.
        return []

    note = (
        "prepared by the analyst (interface)"
        if c["origin"] == "interface"
        else "change made outside the tool, detected before the run: treated as preparation"
    )
    if c["action"] == "created":
        attrs = [("existence", "present"), ("content", content)]
    elif c["action"] == "modified":
        attrs = [("content", content)]  # M3: editar só muda o conteúdo
    else:
        attrs = [("existence", "absent"), ("content", content)]
    affected = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT sample_id FROM facts WHERE domain = 'filesystem'"
            " AND subject = ? AND simulated=0 ORDER BY sample_id",
            (subject,),
        )
    ]
    created = []
    for sample_id in affected:
        for attr, value in attrs:
            spec = evidence.FactSpec("filesystem", subject, attr, value, "assumido")
            _insert_fact(
                conn, sample_id, spec, source_kind="env_change", env_change_id=change_id, note=note
            )
        v = _maybe_version(
            conn, sample_id, "env_change", f"environment: {c['name']} {_ACTION_EN[c['action']]}"
        )
        if v is not None:
            created.append(v)
    return created


def ingest_run(conn, config: Config, run_id: int, *, virtual_env: str | None = None) -> int | None:
    """Coleta as evidências de uma run, gera fatos, diagnóstico e talvez uma versão nova."""
    run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if run["collected_at"] is not None:
        return None
    status = run["status"]
    rows = conn.execute(
        "SELECT * FROM trace_lines WHERE run_id = ? ORDER BY id", (run_id,)
    ).fetchall()
    lines = [
        (
            r["id"],
            TraceLine(
                pid=r["pid"],
                line_no=r["line_no"],
                kind=LineKind(r["kind"]),
                raw_line=r["raw_line"],
                ts=r["ts"],
                name=r["name"],
                args_raw=r["args_raw"],
                retval=r["retval"],
                errno=r["errno"],
                errno_desc=r["errno_desc"],
                unfinished=bool(r["unfinished"]),
                resumed=bool(r["resumed"]),
            ),
        )
        for r in rows
    ]
    unparsed = sum(1 for r in rows if r["kind"] == "unparsed")
    produces_facts = status in ("completed", "timeout")
    simulated = samples.is_simulated(run["sample_id"])
    env_dir = virtual_env if simulated else str(config.env_dir)
    if simulated and not virtual_env:
        raise ValueError("missing the virtual environment path")
    evs = evidence.collect(lines, run["run_dir"], env_dir) if produces_facts else []
    diagnosis = evidence.diagnose(status, run["exit_code"], run["term_signal"], evs, unparsed)

    # Arquivos de <env>/ que já existiam antes da run por preparação (M4): anotados.
    prepared = (
        {}
        if simulated
        else {
            r["name"]: r["origin"]
            for r in conn.execute(
                "SELECT name, origin FROM env_changes WHERE id IN"
                " (SELECT MAX(id) FROM env_changes WHERE NOT (origin = 'run' AND run_id = ?)"
                "  GROUP BY name) AND action != 'deleted'",
                (run_id,),
            )
        }
    )
    for ev in evs:
        cur = conn.execute(
            "INSERT INTO evidence (run_id, kind, domain, subject, detail_json, noise,"
            " noise_reason, collector_version, noise_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                run_id,
                ev.kind,
                ev.domain,
                ev.subject,
                json.dumps(ev.detail, ensure_ascii=False),
                int(ev.noise),
                ev.noise_reason,
                evidence.COLLECTOR_VERSION,
                noise.NOISE_VERSION,
            ),
        )
        ev_id = cur.lastrowid
        conn.executemany(
            "INSERT OR IGNORE INTO evidence_lines (evidence_id, trace_line_id) VALUES (?, ?)",
            [(ev_id, line_id) for line_id in ev.line_ids],
        )
        note = None
        if ev.subject.startswith("<env>/") and ev.kind != "file_missing":
            origin = prepared.get(ev.subject[len("<env>/") :])
            if origin in ("interface", "detectado", "baseline"):
                note = "the file was prepared in the environment before the run"
        for spec in evidence.facts_for(ev):
            _insert_fact(
                conn,
                run["sample_id"],
                spec,
                source_kind="run",
                noise_flag=ev.noise,
                simulated=simulated,
                run_id=run_id,
                evidence_id=ev_id,
                note=note or spec.note,
            )
    if simulated:
        diagnosis = "SIMULATED · " + diagnosis
    elif produces_facts:
        _facts_from_run_env_changes(conn, run)
    conn.execute(
        "UPDATE runs SET diagnosis = ?, collected_at = ? WHERE id = ?",
        (diagnosis, samples.now(), run_id),
    )
    if not produces_facts:
        return None
    return _maybe_version(conn, run["sample_id"], "run", f"{run['label']}", run_id=run_id)


def run_ingest(conn, config: Config, run_id: int) -> int | None:
    with db.immediate(conn):
        return ingest_run(conn, config, run_id)


def produced_version(conn, run_id: int) -> int | None:
    row = conn.execute(
        "SELECT version FROM model_versions WHERE run_id = ? AND cause_kind = 'run'", (run_id,)
    ).fetchone()
    return row[0] if row else None


# ---------------- simulado (Q10) ----------------
def _corpus_name(conn, sha256: str) -> str | None:
    row = conn.execute(
        "SELECT source FROM allowlist WHERE sha256 = ? AND source LIKE 'corpus:%'", (sha256,)
    ).fetchone()
    return row[0].split(":", 1)[1] if row else None


def simulated_file(conn, sample_id: str, source_dir: Path) -> Path | None:
    s = samples.get(conn, sample_id)
    name = _corpus_name(conn, s.sha256)
    if name is None:
        return None
    p = Path(source_dir) / f"{name}.json"
    return p if p.is_file() else None


def load_simulated(conn, config: Config, sample_id: str, source_dir: Path) -> int | None:
    """Carrega os fatos simulados da amostra. Devolve a versão criada, ou None se nada mudou."""
    s = samples.get(conn, sample_id)
    name = _corpus_name(conn, s.sha256)
    if name is None:
        raise LookupError("simulated facts only exist for corpus samples")
    path = Path(source_dir) / f"{name}.json"
    if not path.is_file():
        raise LookupError(f"no simulated facts for {name}: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    specs = []
    for f in data.get("facts", []):
        if f.get("domain") not in DOMAINS:
            raise ValueError(f"invalid domain in simulated facts: {f.get('domain')!r}")
        attr = (f.get("attribute") or "").strip()
        if not attr or attr.casefold() in {a.casefold() for a in OBSERVED_ATTRIBUTES}:
            raise ValueError(
                f"attribute {f.get('attribute')!r} belongs to the observed vocabulary: simulated"
                " facts cannot overwrite what was observed"
            )
        specs.append(
            evidence.FactSpec(
                f["domain"],
                f["subject"],
                f["attribute"],
                f.get("value"),
                "sugerido_simbolico",
                f.get("note"),
            )  # fmt: skip
        )
    with db.immediate(conn):
        current = {tuple(r[k] for k in _KEY): r for r in _view_rows(conn, sample_id)}
        for spec in specs:
            old = current.get((spec.domain, spec.subject, spec.attribute))
            if old is not None and old["value"] == spec.value and old["simulated"]:
                continue
            _insert_fact(conn, sample_id, spec, source_kind="simulated", simulated=True)
        return _maybe_version(conn, sample_id, "simulated", f"simulated facts: {path.name}")
