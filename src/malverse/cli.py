"""CLI do corpus, das execuções e do aprendizado incremental."""

from __future__ import annotations

import argparse
import json
import signal
import sqlite3
import sys
from pathlib import Path

from malverse import corpus, db, environment, learning, model, replay, runs, samples
from malverse.config import load_config
from malverse.schemas import RunStatus

# corpus/ na raiz do repositório (instalação em modo editável).
DEFAULT_CORPUS = Path(__file__).resolve().parents[2] / "corpus"

_EXIT_BY_STATUS = {
    RunStatus.COMPLETED: 0,
    RunStatus.TIMEOUT: 0,
    RunStatus.REFUSED: 2,
    RunStatus.EXECUTOR_ERROR: 3,
}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="malverse",
        description="MalVerse 2.0 (MVP): strace execution, evidence and environment model",
    )
    p.add_argument("--workspace", help="data folder (default: $MALVERSE_HOME or ./data)")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("corpus", help="benign synthetic corpus")
    csub = c.add_subparsers(dest="corpus_cmd", required=True)
    b = csub.add_parser("build", help="compile the corpus and register its hashes in the allowlist")
    b.add_argument(
        "--source", default=str(DEFAULT_CORPUS), help="folder with the .c files and the Makefile"
    )

    s = sub.add_parser("submit", help="register a sample (does not run it)")
    s.add_argument("path")

    r = sub.add_parser("run", help="run a sample under strace")
    r.add_argument("sample_id")
    r.add_argument("--timeout", type=float, help="seconds (default: 30)")

    sh = sub.add_parser("show", help="show a sample and its runs, or a single run")
    sh.add_argument("sample_id")
    sh.add_argument("run", nargs="?", help="e.g. RUN-001")

    imp = sub.add_parser(
        "import-run", help="import a simulated run from JSON, without running an ELF"
    )
    imp.add_argument("path")
    metrics = sub.add_parser("metrics", help="what each run taught the model")
    metrics.add_argument("sample_id")
    metrics.add_argument("run", nargs="?")
    history = sub.add_parser("history", help="history of a subject, including confirmations")
    history.add_argument("sample_id")
    history.add_argument("subject")
    history.add_argument("--attribute")
    history.add_argument("--domain")
    compare = sub.add_parser("compare", help="compare the evidence of two runs")
    compare.add_argument("sample_id")
    compare.add_argument("first")
    compare.add_argument("second")
    compare.add_argument("--noise", action="store_true")
    for command in (metrics, history, compare):
        command.add_argument("--json", action="store_true", help="structured output")

    m = sub.add_parser("model", help="show the environment model of a sample")
    m.add_argument("sample_id")
    m.add_argument("--version", type=int, help="version (default: the latest)")
    m.add_argument("--noise", action="store_true", help="include loader noise")
    m.add_argument("--real", action="store_true", help="hide simulated facts")

    si = sub.add_parser(
        "simulate", help="load simulated facts (symbolic suggestions) from the corpus"
    )
    si.add_argument("sample_id")
    si.add_argument("--source", default=str(DEFAULT_CORPUS / "simulado"))

    e = sub.add_parser("env", help="simulated environment (data/env/)")
    esub = e.add_subparsers(dest="env_cmd", required=True)
    es = esub.add_parser("set", help="create or change a file (becomes an assumed fact)")
    es.add_argument("name")
    src = es.add_mutually_exclusive_group(required=True)
    src.add_argument("--text")
    src.add_argument("--file")
    er = esub.add_parser("rm", help="delete a file")
    er.add_argument("name")
    esub.add_parser("ls", help="list the files and the latest changes")

    w = sub.add_parser("serve", help="open the local web interface (http://127.0.0.1)")
    w.add_argument("--port", type=int, default=8765)
    w.add_argument("--source", default=str(DEFAULT_CORPUS), help="corpus folder")
    w.add_argument("--no-browser", action="store_true", help="do not open the browser")
    return p


def _cmd_corpus_build(conn, cfg, args) -> int:
    built = corpus.build(conn, cfg, Path(args.source))
    for name, digest in built.items():
        print(f"{name:<14} {digest}")
    print(f"{len(built)} binaries in the allowlist; environment at {cfg.env_dir}")
    return 0


def _cmd_submit(conn, cfg, args) -> int:
    s = samples.register(conn, cfg, Path(args.path))
    print(f"{s.id}  {s.sha256}  {s.original_name}")
    return 0


def _cmd_run(conn, cfg, args) -> int:
    r = runs.execute(conn, cfg, args.sample_id, timeout_s=args.timeout)
    line = f"{r.label}  {r.status.value}"
    if r.exit_code is not None:
        line += f"  exit={r.exit_code}"
    if r.term_signal:
        line += f"  signal={r.term_signal}"
    print(line)
    if r.error:
        print(f"reason: {r.error}", file=sys.stderr)
    return _EXIT_BY_STATUS.get(r.status, 1)


def _visible(text):
    """Mostra dados de traces sem enviar caracteres de controle ao terminal."""
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in text)


def _cmd_show(conn, cfg, args) -> int:
    s = samples.get(conn, args.sample_id)
    if args.run is None:
        print(f"sample:     {s.id}")
        if not samples.is_simulated(s.id):
            print(f"sha256:     {s.sha256}")
        print(f"name:       {s.original_name} ({s.size} bytes)")
        print(f"registered: {s.created_at}")
        print("runs:")
        for r in runs.list_for_sample(conn, s.id):
            print(f"  {r.label}  {r.status.value}  exit={r.exit_code}")
        return 0

    r = runs.get(conn, s.id, args.run)
    info = runs.summary(conn, r.id)
    print(f"{r.label} of {s.id} ({s.original_name})")
    print(f"status:    {r.status.value}")
    print(f"exit code: {r.exit_code}")
    if r.term_signal:
        print(f"signal:    {r.term_signal}")
    if r.error:
        print(f"reason:    {r.error}")
    print(f"processes: {len(info['pids'])} {info['pids']}")
    print(
        f"syscalls:  {info['syscalls']}  signals: {info['signals']}  unparsed: {info['unparsed']}"
    )
    row = conn.execute("SELECT diagnosis, model_version FROM runs WHERE id = ?", (r.id,)).fetchone()
    print(f"diagnosis: {_visible(row['diagnosis'] or '(not collected)')}")
    stats = learning.metrics(conn, s.id, r.label)
    produced = stats["produced_version"]
    if row["model_version"] is not None:
        after = (
            f"produced v{produced}"
            if produced is not None
            else (
                "no new facts in this run"
                if stats["coverage"] == "complete"
                else "no conclusion about convergence"
            )
        )
        print(f"model:     ran with v{row['model_version']}; {after}")
    _print_metrics(stats)
    print(f"folder:    {r.run_dir!r}")
    print("files not found (ENOENT):")
    for path in info["enoent"] or ["(none)"]:
        print(f"  {_visible(path)}")
    return 0


_TRANSITIONS = {
    "new": "new",
    "confirmed": "confirmed",
    "changed": "changed",
    "contradicted": "contradiction",
    "unknown": "unknown",
}
_COVERAGE = {"unavailable": "unavailable", "partial": "partial", "complete": "complete"}


def _print_metrics(stats):
    print(f"{stats['label']} · collection {_COVERAGE[stats['coverage']]}")
    if c := stats["counts"]:
        print(
            f"  new {c['new']} · confirmed {c['confirmed']} · changed {c['changed']}"
            f" · contradictions {c['contradicted']} · unknown in the model {c['unknown']}"
            f" · evidence {c['evidence']} of {c['evidence_total']}"
        )
        for x in stats["contradictions"]:
            print(
                f"  ! {x['subject']!r} · {x['attribute']} · {x['before']!r} → {x['after']!r}"
                f" (facts #{x['before_id']} → #{x['after_id']})"
            )


def _cmd_learning(conn, cfg, args):
    sid = args.sample_id
    samples.get(conn, sid)
    if args.cmd == "history":
        data = learning.history(conn, sid, args.subject, args.attribute, args.domain)
    elif args.cmd == "metrics":
        labels = [args.run] if args.run else [r.label for r in runs.list_for_sample(conn, sid)]
        data = [learning.metrics(conn, sid, label) for label in labels]
    else:
        data = learning.compare(conn, sid, args.first, args.second, args.noise)
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    if samples.is_simulated(sid):
        print("SIMULATED · imported trace")
    if args.cmd == "metrics":
        for stats in data:
            _print_metrics(stats)
    elif args.cmd == "history":
        if not data:
            print("No observations for this filter.")
        for f in data:
            source = f["run_label"] or f["env_origin"] or "simulated"
            value = _visible(f["value"]) if f["value"] is not None else "?"
            print(
                f"v{f['version']} · {source} · #{f['id']} · {f['domain']} · {f['subject']!r}"
                f" · {f['attribute']} = {value}"
                f" [{f['provenance']}]"
                f" · {_TRANSITIONS[f['transition']]}"
            )
            for line in f["lines"]:
                print(f"  {line['trace_file']}:{line['line_no']}  {line['raw_line']!r}")
    else:
        env = {True: "different", False: "same", None: "undetermined"}[data["environment_changed"]]
        print(f"Initial manifest {env} · {data['common']} evidence in common")
        if data["different_rules"]:
            print("Warning: the versions of the collection or noise rules differ.")
        for r in data["runs"]:
            end = f"signal {r['signal']}" if r["signal"] else f"exit {r['exit_code']}"
            print(
                f"{r['label']} · {r['status']} · {end}"
                f" · collection {_COVERAGE[r['coverage']]} · {len(r['only'])} only here"
            )
            for e in r["only"]:
                print(
                    f"  {e['subject']!r} · {e['kind']} {json.dumps(e['detail'])}"
                    f" · {', '.join(e['lines'])}"
                )
    return 0


def _cmd_import(conn, cfg, args):
    r = replay.import_run(conn, cfg, Path(args.path))
    end = f"signal={r.term_signal}" if r.term_signal else f"exit={r.exit_code}"
    print(f"{r.sample_id}  {r.label}  SIMULATED  {end}")
    return 0


def _cmd_serve(cfg, args) -> int:
    import webbrowser

    from malverse.web.server import make_server

    srv = make_server(cfg, Path(args.source), port=args.port)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"MalVerse 2.0 at {url}  (workspace: {cfg.workspace})")
    print("Press Ctrl-C to stop.")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
    return 0


_PROV = model.PROVENANCE_LABELS
_ORIGIN = {
    "interface": "interface",
    "detectado": "detected",
    "run": "by the sample",
    "baseline": "baseline",
}


def _cmd_model(conn, cfg, args) -> int:
    s = samples.get(conn, args.sample_id)
    vs = model.versions(conn, s.id)
    version = vs[-1]["version"] if args.version is None else args.version
    facts = model.view(conn, s.id, version, include_noise=args.noise, real_only=args.real)
    print(f"environment model of {s.id} ({s.original_name}), v{version} of v{vs[-1]['version']}")
    print("versions:")
    for v in vs:
        mark = "*" if v["version"] == version else " "
        print(f" {mark} v{v['version']:<3} {v['cause']}")
    new = {
        (f["domain"], f["subject"], f["attribute"])
        for f in model.diff(conn, s.id, version, args.noise, args.real)["added"]
    }
    current = None
    for f in facts:
        if f["domain"] != current:
            current = f["domain"]
            print(f"\n{model.DOMAIN_LABELS.get(current, current)}")
        value = "unknown" if f["value"] is None else f["value"]
        tags = [_PROV[f["provenance"]]]
        if f["simulated"]:
            tags.append("SIMULATED")
        if f["noise"]:
            tags.append("noise")
        if f["run_label"]:
            tags.append(f["run_label"])
        star = "+" if (f["domain"], f["subject"], f["attribute"]) in new else " "
        print(_visible(f" {star} {f['subject']}  {f['attribute']}: {value}  [{', '.join(tags)}]"))
    if not facts:
        print("\n(no facts: we still know almost nothing about the binary)")
    print("\n+ = new in this version")
    return 0


def _cmd_simulate(conn, cfg, args) -> int:
    v = model.load_simulated(conn, cfg, args.sample_id, Path(args.source))
    if v is None:
        print("simulated facts already loaded: no new version")
    else:
        print(f"simulated facts loaded (symbolic suggestions): v{v}")
    return 0


def _cmd_env(conn, cfg, args) -> int:
    if args.env_cmd == "set":
        data = args.text.encode() if args.text is not None else Path(args.file).read_bytes()
        environment.put(conn, cfg, args.name, data)
        print(
            f"{args.name} written to {cfg.env_dir} (assumed fact for the samples that refer to it)"
        )
    elif args.env_cmd == "rm":
        environment.delete(conn, cfg, args.name)
        print(f"{args.name} deleted from {cfg.env_dir}")
    else:
        for name, sha in environment.manifest(cfg).items():
            print(f"{name:<30} {sha[:12]}")
        print("latest changes:")
        for c in environment.changes(conn, limit=10):
            run = f" ({c['run_label']})" if c["run_label"] else ""
            origin = _ORIGIN.get(c["origin"], c["origin"])
            print(f"  {c['at']}  {c['name']}  {c['action']}  origin={origin}{run}")
    return 0


class Terminated(BaseException):
    """SIGTERM ou SIGHUP: tratado como Ctrl-C, para a run ser encerrada e registrada."""

    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


def _raise_terminated(signum, _frame):
    raise Terminated(signum)


def main(argv: list[str] | None = None) -> int:
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _raise_terminated)
    args = _parser().parse_args(argv)
    cfg = load_config(args.workspace)
    if args.cmd == "serve":
        try:
            return _cmd_serve(cfg, args)
        except OSError as e:
            print(f"error: could not open port {args.port}: {e}", file=sys.stderr)
            return 1
        except (KeyboardInterrupt, Terminated):
            print("interface stopped", file=sys.stderr)
            return 0
    try:
        conn = db.connect(cfg)
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    try:
        if args.cmd == "corpus":
            return _cmd_corpus_build(conn, cfg, args)
        handler = {
            "submit": _cmd_submit,
            "run": _cmd_run,
            "import-run": _cmd_import,
            "compare": _cmd_learning,
            "metrics": _cmd_learning,
            "history": _cmd_learning,
            "show": _cmd_show,
            "model": _cmd_model,
            "simulate": _cmd_simulate,
            "env": _cmd_env,
        }[args.cmd]
        return handler(conn, cfg, args)
    except (LookupError, RuntimeError, OSError, ValueError, sqlite3.Error) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(
            "interrupted: the run was stopped and recorded as executor_error",
            file=sys.stderr,
        )
        return 130
    except Terminated as t:
        print(f"terminated by signal {t.signum}: the run was stopped and recorded", file=sys.stderr)
        return 128 + t.signum
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
