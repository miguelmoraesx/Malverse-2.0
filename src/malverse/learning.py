"""Leituras históricas do MVP. As métricas são derivadas dos registros imutáveis."""

from __future__ import annotations

import json
from collections import Counter

from malverse import model, runs, samples


def _key(fact):
    return fact["domain"], fact["subject"], fact["attribute"]


def _transition(before, after):
    if after["value"] is None:
        return "unknown"
    if not before or before["value"] is None:
        return "new"
    if after["provenance"] == "observado":
        if before["value"] == after["value"]:
            return "confirmed"
        if before["provenance"] == "assumido":
            return "contradicted"
    return "changed"


def history(conn, sample_id, subject, attribute=None, domain=None):
    """Inclui confirmações que não geraram versão. Cada linha identifica sua fonte."""
    samples.get(conn, sample_id)
    if not subject:
        raise ValueError("informe o sujeito do fato")
    rows = conn.execute(
        "SELECT f.*,r.label AS run_label,c.origin AS env_origin,"
        " CASE WHEN f.run_id IS NOT NULL THEN COALESCE(v.version,r.model_version)"
        " ELSE (SELECT MIN(m.version) FROM model_versions m"
        " WHERE m.sample_id=f.sample_id AND m.last_fact_id>=f.id) END AS version"
        " FROM facts f LEFT JOIN runs r ON r.id=f.run_id"
        " LEFT JOIN model_versions v ON v.run_id=f.run_id"
        " LEFT JOIN env_changes c ON c.id=f.env_change_id"
        " WHERE f.sample_id=? AND f.subject=? AND (? IS NULL OR f.attribute=?)"
        " AND (? IS NULL OR f.domain=?) ORDER BY f.id",
        (sample_id, subject, attribute, attribute, domain, domain),
    )
    entries = []
    previous = {}
    for row in rows:
        f = dict(row)
        old = previous.get(_key(f))
        f["transition"] = _transition(old, f)
        f["previous_id"] = old["id"] if old else None
        f["previous_value"] = old["value"] if old else None
        f["lines"] = [
            dict(t)
            for t in conn.execute(
                "SELECT t.id,t.trace_file,t.line_no,t.raw_line FROM evidence_lines l"
                " JOIN trace_lines t ON t.id=l.trace_line_id"
                " WHERE l.evidence_id=? AND t.run_id=? ORDER BY t.id",
                (f["evidence_id"], f["run_id"]),
            )
        ]
        entries.append(f)
        previous[_key(f)] = f
    return entries


def metrics(conn, sample_id, label):
    """Uma contagem por chave contra a versão inicial, mesmo sem nova versão."""
    run = runs.get(conn, sample_id, label)
    row = conn.execute("SELECT * FROM runs WHERE id=?", (run.id,)).fetchone()
    version = row["model_version"]
    produced = model.produced_version(conn, run.id)
    result = {
        "label": run.label,
        "simulated": samples.is_simulated(sample_id),
        "version": version,
        "produced_version": produced,
        "coverage": "unavailable",
        "counts": None,
        "contradictions": [],
    }
    if run.status not in ("completed", "timeout") or not row["collected_at"] or version is None:
        return result
    unparsed = conn.execute(
        "SELECT COUNT(*) FROM trace_lines WHERE run_id=? AND kind='unparsed'", (run.id,)
    ).fetchone()[0]
    total, relevant, gaps = conn.execute(
        "SELECT COUNT(*), COUNT(*) FILTER (WHERE noise=0 AND kind!='trace_gap'),"
        " COUNT(*) FILTER (WHERE kind='trace_gap') FROM evidence WHERE run_id=?",
        (run.id,),
    ).fetchone()
    partial = run.status == "timeout" or run.term_signal or unparsed or gaps
    result["coverage"] = "partial" if partial else "complete"
    baseline = {_key(f): f for f in model.view(conn, sample_id, version)}
    latest = {
        _key(f): dict(f)
        for f in conn.execute(
            "SELECT * FROM facts WHERE run_id=? AND noise=0 ORDER BY id", (run.id,)
        )
    }
    counts = Counter()
    for key, fact in latest.items():
        prior = baseline.get(key)
        category = _transition(prior, fact)
        counts[category] += 1
        if category == "contradicted":
            result["contradictions"].append(
                {
                    "domain": key[0],
                    "subject": key[1],
                    "attribute": key[2],
                    "before": prior["value"],
                    "after": fact["value"],
                    "before_id": prior["id"],
                    "after_id": fact["id"],
                    "env_change_id": prior["env_change_id"],
                    "evidence_id": fact["evidence_id"],
                }
            )
    baseline.update(latest)
    result["counts"] = {
        "new": counts["new"],
        "confirmed": counts["confirmed"],
        "changed": counts["changed"],
        "contradicted": counts["contradicted"],
        "unknown": sum(f["value"] is None for f in baseline.values()),
        "evidence": relevant,
        "evidence_total": total,
    }
    return result


def _events(conn, run_id, noise):
    """As referências sustentam o resultado, mas PID e posição não definem igualdade."""
    events = {}
    for row in conn.execute(
        "SELECT e.id,e.domain,e.subject,e.kind,e.detail_json,e.collector_version,e.noise_version,"
        " t.trace_file,t.line_no FROM evidence e"
        " JOIN evidence_lines l ON l.evidence_id=e.id"
        " JOIN trace_lines t ON t.id=l.trace_line_id AND t.run_id=e.run_id"
        " WHERE e.run_id=? AND (e.noise=0 OR ?) AND e.kind NOT IN ('execution_end','trace_gap')"
        " ORDER BY e.id,t.id",
        (run_id, noise),
    ):
        detail = json.loads(row["detail_json"])
        key = (row["domain"], row["subject"], row["kind"], json.dumps(detail, sort_keys=True))
        if key not in events:
            events[key] = {
                "domain": row["domain"],
                "subject": row["subject"],
                "kind": row["kind"],
                "detail": detail,
                "collector_version": row["collector_version"],
                "noise_version": row["noise_version"],
                "lines": [],
            }
        events[key]["lines"].append(f"{row['trace_file']}:{row['line_no']}")
    return events


def compare(conn, sample_id, first, second, include_noise=False):
    if first.upper() == second.upper():
        raise ValueError("selecione duas execuções diferentes")
    sides, groups, manifests = [], [], []
    for label in (first, second):
        run = runs.get(conn, sample_id, label)
        stats = metrics(conn, sample_id, label)
        if stats["coverage"] == "unavailable":
            raise ValueError(f"{run.label} não possui coleta utilizável")
        manifests.append(
            conn.execute("SELECT env_before FROM runs WHERE id=?", (run.id,)).fetchone()[0]
        )
        sides.append(
            {
                "label": run.label,
                "status": run.status.value,
                "exit_code": run.exit_code,
                "signal": run.term_signal,
                "coverage": stats["coverage"],
            }
        )
        groups.append(_events(conn, run.id, include_noise))
    a, b = groups
    sides[0]["only"] = [a[k] for k in sorted(a.keys() - b.keys())]
    sides[1]["only"] = [b[k] for k in sorted(b.keys() - a.keys())]
    versions = {(e["collector_version"], e["noise_version"]) for g in groups for e in g.values()}
    return {
        "sample_id": sample_id,
        "simulated": samples.is_simulated(sample_id),
        "runs": sides,
        "common": len(a.keys() & b.keys()),
        "different_rules": len(versions) > 1,
        "environment_changed": manifests[0] != manifests[1] if all(manifests) else None,
    }
