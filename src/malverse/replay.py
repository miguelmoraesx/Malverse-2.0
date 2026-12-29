"""Importação atômica de traces sintéticos. Caminhos do JSON só normalizam texto."""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
from pathlib import Path

from malverse import __version__, db, model, runs, samples
from malverse.schemas import LineKind
from malverse.strace_parser import find_root_pid, parse_line

MAX_BYTES = 4 * 1024 * 1024


def _parse(data):
    if not isinstance(data, dict) or not isinstance(data.get("traces"), dict):
        raise ValueError("informe um objeto JSON com traces por PID")
    name = data.get("scenario")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", name):
        raise ValueError("scenario deve ter 1 a 48 caracteres minúsculos, números, _ ou -")
    for key in ("run_dir", "env_dir"):
        path = data.get(key)
        if (
            not isinstance(path, str)
            or not path.startswith("/")
            or path == "/"
            or path.startswith("//")
            or not path.isprintable()
            or posixpath.normpath(path) != path
        ):
            raise ValueError(f"{key} deve ser um caminho absoluto normalizado")
    if posixpath.commonpath([data["run_dir"], data["env_dir"]]) in (
        data["run_dir"],
        data["env_dir"],
    ):
        raise ValueError("run_dir e env_dir devem ser diretórios separados")
    records = []
    for pid, lines in data["traces"].items():
        if not re.fullmatch("[1-9][0-9]{0,8}", pid) or not isinstance(lines, list) or not lines:
            raise ValueError("cada PID deve ter uma lista não vazia de linhas")
        for index, raw in enumerate(lines, 1):
            if not isinstance(raw, str) or not raw or "\n" in raw or "\r" in raw:
                raise ValueError("cada entrada deve ser uma linha de trace")
            records.append((f"trace.{pid}", parse_line(raw, int(pid), index)))
    root = find_root_pid([t for _, t in records])
    main = [t for _, t in records if t.pid == root]
    if not main or main[0].name != "execve" or main[0].retval != "0":
        raise ValueError("esperado um único processo raiz iniciado por execve bem-sucedido")
    end = main[-1]
    if end.kind not in (LineKind.EXIT, LineKind.KILLED):
        raise ValueError("trace sem término do processo raiz")
    code = int(end.retval) if end.kind is LineKind.EXIT else None
    if code is not None and not 0 <= code <= 255:
        raise ValueError("código de saída inválido no trace")
    if "exit_code" in data and (type(data["exit_code"]) is not int or data["exit_code"] != code):
        raise ValueError("exit_code incompatível com o trace")
    return f"sim-{name}", root, code, end.name, records


def import_run(conn, config, path: Path):
    """Não recebe um ELF, não sincroniza data/env e não chama o executor."""
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("arquivo de simulação acima de 4 MiB")
    try:
        data = json.loads(raw)
    except RecursionError as e:
        raise ValueError("JSON muito profundo") from e
    sid, root, code, signal, records = _parse(data)
    now = samples.now()
    with db.immediate(conn):
        # Um identificador virtual nunca pode coincidir com o SHA256 hexadecimal de um ELF.
        conn.execute(
            "INSERT INTO samples(id,sha256,original_name,size,stored_path,created_at)"
            " VALUES(?,?,?,0,'',?) ON CONFLICT(id) DO NOTHING",
            (sid, "scenario:" + sid, "SIMULADO · " + data["scenario"], now),
        )
        seq, label = runs.next_label(conn, sid)
        metadata = {"env_dir": data["env_dir"], "input_sha256": hashlib.sha256(raw).hexdigest()}
        cur = conn.execute(
            "INSERT INTO runs(sample_id,seq,label,status,root_pid,exit_code,term_signal,run_dir,"
            "started_at,ended_at,executor,env_json,tool_version,model_version)"
            " VALUES(?,?,?,'completed',?,?,?,?,?,?,'trace-import',?,?,?)",
            (
                sid,
                seq,
                label,
                root,
                code,
                signal,
                data["run_dir"],
                now,
                now,
                json.dumps(metadata),
                __version__,
                model.current_version(conn, sid),
            ),
        )
        run_id = cur.lastrowid
        runs.store_lines(conn, run_id, records)
        model.ingest_run(conn, config, run_id, virtual_env=data["env_dir"])
    return runs.get(conn, sid, label)
