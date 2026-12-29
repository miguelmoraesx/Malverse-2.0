"""Ambiente simulado (data/env/): manifesto, sincronização e mudanças registradas (Q9).

Toda mudança em data/env/ vira uma linha em env_changes, com a origem:
- interface: feita pela CLI (`malverse env`) ou pela interface web;
- detectado: feita fora da ferramenta (p.ex. pelo shell), vista no início de uma run;
- run: feita DURANTE uma run. A autoria depende do trace;
- baseline: o primeiro estado visto. Não gera fato assumido (B3).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
from datetime import UTC, datetime

from malverse import db, model
from malverse.config import Config
from malverse.samples import now, sha256_file

NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}$")
MAX_FILE = 1024 * 1024


def validate_name(name: str) -> str:
    if not NAME.match(name or ""):
        raise ValueError(f"nome de arquivo inválido para o ambiente: {name!r}")
    return name


def manifest(config: Config) -> dict[str, str]:
    """{nome: sha256} de data/env/, sem seguir links.

    Arquivos regulares levam o hash do conteúdo. Links simbólicos entram como "link:<hash do
    alvo>": são registrados (uma amostra pode plantá-los), mas nunca seguidos.
    Temporários da própria ferramenta (.*.tmp) ficam de fora.
    """
    out: dict[str, str] = {}
    if not config.env_dir.is_dir():
        return out
    for entry in os.scandir(config.env_dir):
        if entry.name.startswith(".") and entry.name.endswith(".tmp"):
            continue
        mode = entry.stat(follow_symlinks=False).st_mode
        if stat.S_ISLNK(mode):
            target = os.readlink(entry.path)
            out[entry.name] = "link:" + hashlib.sha256(target.encode(errors="replace")).hexdigest()
        elif stat.S_ISREG(mode):
            out[entry.name] = sha256_file(entry.path)
    return dict(sorted(out.items()))


def active_run(conn: sqlite3.Connection, exclude_run_id: int | None = None):
    """Uma run em andamento (de outro processo), se houver. Linhas 'running' velhas demais
    (o processo de controle morreu por SIGKILL) não contam."""
    rows = conn.execute(
        "SELECT id, label, started_at, timeout_s FROM runs"
        " WHERE status = 'running' AND id IS NOT ?",
        (exclude_run_id,),
    ).fetchall()
    now_ts = datetime.now(UTC)
    for r in rows:
        try:
            started = datetime.fromisoformat(r["started_at"])
        except (TypeError, ValueError):
            continue
        if (now_ts - started).total_seconds() <= (r["timeout_s"] or 30) + 120:
            return r
    return None


def manifest_digest(m: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()


def _known_state(conn: sqlite3.Connection) -> dict[str, str]:
    """Estado do ambiente segundo o banco: última mudança de cada arquivo."""
    rows = conn.execute(
        "SELECT name, action, sha256 FROM env_changes WHERE id IN"
        " (SELECT MAX(id) FROM env_changes GROUP BY name)"
    )
    return {r["name"]: r["sha256"] for r in rows if r["action"] != "deleted"}


def _baseline_done(conn: sqlite3.Connection) -> bool:
    return bool(
        conn.execute("SELECT 1 FROM env_changes LIMIT 1").fetchone()
        or conn.execute("SELECT 1 FROM runs WHERE env_before IS NOT NULL LIMIT 1").fetchone()
    )


def _record(conn, config, name, action, sha, origin, run_id=None) -> int:
    path = config.env_dir / name
    size = path.lstat().st_size if action != "deleted" and os.path.lexists(path) else None
    cur = conn.execute(
        "INSERT INTO env_changes (name, action, sha256, size, origin, run_id, at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (name, action, sha, size, origin, run_id, now()),
    )
    return cur.lastrowid


def _sync(conn, config: Config, origin: str, run_id=None, current_run_id=None) -> str:
    """Registra as diferenças entre data/env/ e o último estado conhecido. Sem transação.

    Devolve o digest do manifesto atual. Uma mudança "detectada" enquanto outra run está em
    andamento não é registrada: ela pode ser da amostra, e a sincronização do fim daquela run
    vai registrar a janela da mudança (A2).
    """
    current = manifest(config)
    if origin == "detectado" and active_run(conn, current_run_id) is not None:
        return manifest_digest(current)
    if origin == "detectado" and not _baseline_done(conn):
        origin = "baseline"
    known = _known_state(conn)
    changes = []
    for name, sha in current.items():
        if name not in known:
            changes.append((name, "created", sha))
        elif known[name] != sha:
            changes.append((name, "modified", sha))
    for name in known.keys() - current.keys():
        changes.append((name, "deleted", None))
    for name, action, sha in sorted(changes):
        change_id = _record(conn, config, name, action, sha, origin, run_id)
        model.apply_env_change(conn, change_id)
    return manifest_digest(current)


def sync(conn, config: Config, origin="detectado", run_id=None, current_run_id=None) -> str:
    with db.immediate(conn):
        return _sync(conn, config, origin, run_id, current_run_id)


def _refuse_during_run(conn) -> None:
    r = active_run(conn)
    if r is not None:
        raise RuntimeError(
            f"há uma execução em andamento ({r['label']}, iniciada em {r['started_at']}): espere"
            " terminar para mudar o ambiente. Se o processo morreu sem registrar o fim, este"
            " bloqueio expira sozinho em timeout + 2 min."
        )


def _write_atomic(config: Config, name: str, data: bytes) -> None:
    config.env_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=config.env_dir, prefix=f".{name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, config.env_dir / name)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def put(conn: sqlite3.Connection, config: Config, name: str, data: bytes) -> dict:
    """Cria ou altera um arquivo do ambiente e registra a mudança (origem: interface)."""
    validate_name(name)
    if len(data) > MAX_FILE:
        raise ValueError("arquivo grande demais para o ambiente simulado (máx. 1 MiB)")
    with db.immediate(conn):
        _refuse_during_run(conn)
        _sync(conn, config, "detectado")  # o que mudou por fora antes fica registrado como tal
        _write_atomic(config, name, data)
        _sync(conn, config, "interface")
    return {"name": name, "size": len(data)}


def delete(conn: sqlite3.Connection, config: Config, name: str) -> dict:
    validate_name(name)
    with db.immediate(conn):
        _refuse_during_run(conn)
        _sync(conn, config, "detectado")
        (config.env_dir / name).unlink(missing_ok=True)
        _sync(conn, config, "interface")
    return {"name": name}


def read(config: Config, name: str, limit: int = MAX_FILE) -> str:
    validate_name(name)
    path = config.env_dir / name
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError as e:
        raise FileNotFoundError(f"arquivo não existe no ambiente: {name}") from e
    except OSError as e:  # ELOOP: é um link simbólico, que nunca é seguido
        raise ValueError(f"{name} não é um arquivo regular (link simbólico?): não é lido") from e
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError(f"{name} não é um arquivo regular: não é lido")
        data = f.read(limit + 1)
        if len(data) > limit:
            raise ValueError("arquivo grande demais para edição integral")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ValueError("arquivo não é texto UTF-8 válido para edição") from e


def changes(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    rows = conn.execute(
        "SELECT c.*, r.label AS run_label FROM env_changes c LEFT JOIN runs r ON r.id = c.run_id"
        " ORDER BY c.id DESC LIMIT ?",
        (limit,),
    )
    return [dict(r) for r in rows]
