"""Gerenciador de execuções: política, cópia, execução, parse e registro.

Ordem de uma run:
1. cria RUN-NNN e a pasta da run;
2. copia a amostra guardada para a pasta e confere o hash DESSA cópia (a que vai rodar);
3. política: o hash tem que bater com o registrado e estar na lista permitida;
4. pré-checagem do executor (falha fechado);
5. execução com strace, com cwd em work/ e as evidências em evidence/;
6. parse dos arquivos trace.<pid> e gravação das linhas, inclusive as não parseáveis;
7. status, código de saída e sinal saem do trace do processo raiz; um execve do raiz que
   falha é falha do ambiente (executor_error), não resultado do binário;
8. (MVP-1) antes de executar, data/env/ é sincronizado (mudanças feitas por fora viram fatos
   assumidos) e a versão do modelo em vigor é registrada; depois, o que mudou em data/env/
   durante a run fica registrado sem presumir autoria. O coletor gera fatos, diagnóstico
   e, se o conjunto de fatos mudou, uma nova versão do modelo.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import sqlite3
import stat
from pathlib import Path

from malverse import __version__, corpus, db, environment, model, samples
from malverse.config import Config
from malverse.evidence import _first_quoted  # mesma decodificação de escapes do coletor
from malverse.executor import Executor, ExecutorError, LocalStraceExecutor
from malverse.schemas import LineKind, Run, RunStatus
from malverse.strace_parser import PARSER_VERSION, find_root_pid, parse_trace_file

# Syscalls cujo primeiro argumento em aspas é um caminho de arquivo.
_PATH_CALLS = {
    "open",
    "openat",
    "openat2",
    "stat",
    "lstat",
    "newfstatat",
    "statx",
    "access",
    "faccessat",
    "faccessat2",
    "readlink",
    "readlinkat",
    "execve",
    "execveat",
}


class RunNotFound(LookupError):
    pass


def _from_row(row: sqlite3.Row) -> Run:
    return Run(
        id=row["id"],
        label=row["label"],
        sample_id=row["sample_id"],
        seq=row["seq"],
        status=RunStatus(row["status"]),
        exit_code=row["exit_code"],
        term_signal=row["term_signal"],
        error=row["error"],
        root_pid=row["root_pid"],
        run_dir=row["run_dir"],
    )


# Colunas que o gerenciador de execuções pode atualizar. Nomes de coluna nunca vêm de fora.
_UPDATABLE = {
    "status",
    "exit_code",
    "term_signal",
    "error",
    "root_pid",
    "started_at",
    "ended_at",
    "duration_s",
    "stdout_path",
    "stderr_path",
    "argv_json",
    "cwd",
    "env_json",
    "executed_sha256",
    "strace_version",
    "model_version",
    "env_before",
    "env_after",
    "diagnosis",
}
_TRACE_FILE = re.compile(r"^trace\.\d+$")


def _write_fields(conn: sqlite3.Connection, run_id: int, **fields) -> None:
    unknown = set(fields) - _UPDATABLE
    if unknown:
        raise ValueError(f"columns that cannot be updated: {sorted(unknown)}")
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE runs SET {cols} WHERE id = ?", (*fields.values(), run_id))


def _update(conn: sqlite3.Connection, run_id: int, **fields) -> None:
    with conn:
        _write_fields(conn, run_id, **fields)


def _get_by_id(conn: sqlite3.Connection, run_id: int) -> Run:
    return _from_row(conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone())


def next_label(conn, sample_id):
    seq = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 FROM runs WHERE sample_id = ?", (sample_id,)
    ).fetchone()[0]
    return seq, f"RUN-{seq:03d}"


def store_lines(conn, run_id, all_lines):
    conn.executemany(
        "INSERT INTO trace_lines (run_id, trace_file, line_no, pid, ts, kind, name, args_raw,"
        " retval, errno, errno_desc, unfinished, resumed, raw_line, parser_version)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                run_id,
                name,
                t.line_no,
                t.pid,
                t.ts,
                t.kind.value,
                t.name,
                t.args_raw,
                t.retval,
                t.errno,
                t.errno_desc,
                int(t.unfinished),
                int(t.resumed),
                t.raw_line,
                PARSER_VERSION,
            )
            for name, t in all_lines
        ],
    )


def execute(
    conn: sqlite3.Connection,
    config: Config,
    sample_id: str,
    executor: Executor | None = None,
    timeout_s: float | None = None,
) -> Run:
    """Executa uma amostra e devolve a run registrada.

    Depois que a run é criada, nenhuma saída a deixa em "running": erros viram
    executor_error, e uma interrupção (Ctrl-C) também, antes de ser propagada.
    """
    executor = executor or LocalStraceExecutor()
    timeout = config.timeout_s if timeout_s is None else timeout_s
    sample = samples.get(conn, sample_id)

    if samples.is_simulated(sample_id):
        raise ValueError("simulated scenario has no executable, use import-run")
    with db.immediate(conn):
        if environment.active_run(conn):
            raise RuntimeError("a run is already in progress in this workspace")
        seq, label = next_label(conn, sample.id)
        run_dir = config.runs_dir / sample.id / label
        cur = conn.execute(
            "INSERT INTO runs (label, sample_id, seq, status, run_dir, timeout_s, executor,"
            " tool_version, kernel, started_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                label,
                sample.id,
                seq,
                RunStatus.RUNNING.value,
                str(run_dir),
                timeout,
                executor.name,
                __version__,
                platform.release(),
                samples.now(),
            ),
        )
    run_id = cur.lastrowid

    def finish(status: RunStatus, **fields) -> Run:
        # Publica o término e o modelo juntos. A próxima run deve ler a versão já coletada.
        with db.immediate(conn):
            _write_fields(conn, run_id, status=status.value, ended_at=samples.now(), **fields)
            if "diagnosis" not in fields:
                conn.execute("SAVEPOINT ingest")
                try:
                    model.ingest_run(conn, config, run_id)
                except Exception as e:
                    # Uma coleta incompleta não pode publicar fatos nem apagar o resultado.
                    conn.execute("ROLLBACK TO ingest")
                    _write_fields(
                        conn,
                        run_id,
                        diagnosis=f"evidence collection failed: {type(e).__name__}: {e}",
                    )
                conn.execute("RELEASE ingest")
        return _get_by_id(conn, run_id)

    try:
        return _execute(conn, config, sample, run_dir, executor, timeout, run_id, finish)
    except Exception as e:
        return finish(RunStatus.EXECUTOR_ERROR, error=f"{type(e).__name__}: {e}")
    except BaseException as e:
        finish(
            RunStatus.EXECUTOR_ERROR,
            error=f"interrupted ({type(e).__name__})",
            diagnosis=(
                "interrupted: analysis environment failure,"
                " nothing can be concluded about the binary"
            ),
        )
        raise


def _execute(conn, config, sample, run_dir: Path, executor, timeout, run_id, finish) -> Run:
    # Layout: sample (cópia executada), work/ (cwd do binário), evidence/ (trace, stdout, stderr).
    # O binário não roda dentro da pasta de evidências.
    run_dir.mkdir(parents=True)
    work_dir = run_dir / "work"
    evidence_dir = run_dir / "evidence"
    work_dir.mkdir()
    evidence_dir.mkdir()

    # Política: confere a cópia que vai de fato ser executada.
    binary = run_dir / "sample"
    shutil.copyfile(sample.stored_path, binary)
    os.chmod(binary, stat.S_IRUSR | stat.S_IXUSR)
    executed = samples.sha256_file(binary)
    _update(conn, run_id, executed_sha256=executed)
    if executed != sample.sha256:
        return finish(
            RunStatus.REFUSED,
            error="hash of the executed copy differs from the registered one: tampered sample?",
        )
    if not corpus.is_allowed(conn, executed):
        return finish(
            RunStatus.REFUSED,
            error="not in the allowlist: the MVP only runs the corpus compiled by the tool",
        )

    # Modelo em vigor: antes, registra o que mudou em data/env/ por fora (fatos assumidos).
    env_before = environment.sync(conn, config, "detectado", current_run_id=run_id)
    _update(
        conn, run_id, env_before=env_before, model_version=model.current_version(conn, sample.id)
    )
    try:
        executor.preflight()
        _update(conn, run_id, strace_version=executor.strace_version())
        try:
            res = executor.run(binary, work_dir, evidence_dir, timeout)
        finally:
            # A comparação dos manifestos só estabelece o intervalo da mudança.
            _update(conn, run_id, env_after=environment.sync(conn, config, "run", run_id))
    except (ExecutorError, OSError) as e:
        return finish(RunStatus.EXECUTOR_ERROR, error=str(e))

    _update(
        conn,
        run_id,
        argv_json=json.dumps(res.argv),
        env_json=json.dumps(res.env),
        cwd=res.cwd,
        started_at=res.started_at,
        duration_s=res.duration_s,
        stdout_path=res.stdout_path,
        stderr_path=res.stderr_path,
    )

    all_lines = []
    for trace in sorted(evidence_dir.iterdir()):
        if _TRACE_FILE.match(trace.name):
            for t in parse_trace_file(trace):
                all_lines.append((trace.name, t))
    with conn:
        store_lines(conn, run_id, all_lines)

    lines = [t for _, t in all_lines]
    root = find_root_pid(lines)
    root_lines = [t for t in lines if t.pid == root]
    exit_code = term_signal = None
    for t in root_lines:
        if t.kind is LineKind.EXIT:
            exit_code = int(t.retval)
        elif t.kind is LineKind.KILLED:
            term_signal = t.name

    if res.timed_out:
        return finish(
            RunStatus.TIMEOUT, root_pid=root, exit_code=exit_code, term_signal=term_signal
        )
    # No início só existe o processo raiz, então o execve dele não aparece dividido em
    # <unfinished ...>/resumed; se um dia aparecer, retval fica None e cai em executor_error.
    first_call = next((t for t in root_lines if t.kind is LineKind.SYSCALL), None)
    if first_call is not None and first_call.name == "execve" and first_call.retval != "0":
        # O strace não conseguiu executar o binário (noexec, formato, permissão): falha do
        # ambiente de análise, não comportamento do binário (D12).
        return finish(
            RunStatus.EXECUTOR_ERROR,
            root_pid=root,
            error=f"exec of the binary failed: {first_call.errno} ({first_call.errno_desc})",
        )
    if root is None or (exit_code is None and term_signal is None):
        return finish(
            RunStatus.EXECUTOR_ERROR,
            root_pid=root,
            error=f"trace has no end for the root process (strace exited with {res.returncode})",
        )
    return finish(RunStatus.COMPLETED, root_pid=root, exit_code=exit_code, term_signal=term_signal)


def get(conn: sqlite3.Connection, sample_id: str, label: str) -> Run:
    row = conn.execute(
        "SELECT * FROM runs WHERE sample_id = ? AND label = ?", (sample_id, label.upper())
    ).fetchone()
    if row is None:
        raise RunNotFound(f"run not found: {sample_id} {label}")
    return _from_row(row)


def list_for_sample(conn: sqlite3.Connection, sample_id: str) -> list[Run]:
    rows = conn.execute("SELECT * FROM runs WHERE sample_id = ? ORDER BY seq", (sample_id,))
    return [_from_row(r) for r in rows]


def summary(conn: sqlite3.Connection, run_id: int) -> dict:
    """Contagens e arquivos não encontrados (ENOENT) de uma run."""
    kinds = dict(
        conn.execute(
            "SELECT kind, COUNT(*) FROM trace_lines WHERE run_id = ? GROUP BY kind", (run_id,)
        ).fetchall()
    )
    pids = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT pid FROM trace_lines WHERE run_id = ? ORDER BY pid", (run_id,)
        )
    ]
    enoent: list[str] = []
    for name, args in conn.execute(
        "SELECT name, args_raw FROM trace_lines WHERE run_id = ? AND kind = 'syscall'"
        " AND errno = 'ENOENT' ORDER BY id",
        (run_id,),
    ):
        path = _first_quoted(args) if name in _PATH_CALLS else None
        if path and path not in enoent:
            enoent.append(path)
    for (raw,) in conn.execute(
        "SELECT t.args_raw FROM evidence e JOIN evidence_lines l ON l.evidence_id=e.id"
        " JOIN trace_lines t ON t.id=l.trace_line_id"
        " WHERE e.run_id=? AND e.kind='file_missing' AND t.unfinished=1",
        (run_id,),
    ):
        path = _first_quoted(raw)
        if path and path not in enoent:
            enoent.append(path)
    return {
        "errors": conn.execute(
            "SELECT COUNT(*) FROM trace_lines WHERE run_id=? AND errno IS NOT NULL", (run_id,)
        ).fetchone()[0],
        "lines": sum(kinds.values()),
        "syscalls": kinds.get("syscall", 0),
        "signals": kinds.get("signal", 0),
        "unparsed": kinds.get("unparsed", 0),
        "pids": pids,
        "enoent": enoent,
    }


def run_dir_path(run: Run) -> Path:
    return Path(run.run_dir)
