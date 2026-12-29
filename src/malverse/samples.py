"""Gerenciador de amostras: registro, SHA256 e cópia somente leitura."""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import stat
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from malverse.config import Config
from malverse.schemas import Sample

_READ_ONLY = stat.S_IRUSR | stat.S_IRGRP


class SampleNotFound(LookupError):
    pass


def is_simulated(sample_id: str) -> bool:
    """IDs do corpus são hexadecimais. Cenários têm um namespace próprio."""
    return sample_id.startswith("sim-")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _from_row(row: sqlite3.Row) -> Sample:
    return Sample(
        id=row["id"],
        sha256=row["sha256"],
        original_name=row["original_name"],
        size=row["size"],
        stored_path=row["stored_path"],
        created_at=row["created_at"],
    )


def register(conn: sqlite3.Connection, config: Config, path: Path) -> Sample:
    """Registra a amostra. Idempotente: o mesmo conteúdo devolve a mesma amostra.

    O original só é lido. A cópia guardada fica em samples/<sha256>, somente leitura.
    """
    path = Path(path)
    digest = sha256_file(path)
    row = conn.execute("SELECT * FROM samples WHERE sha256 = ?", (digest,)).fetchone()
    if row is not None:
        return _from_row(row)

    config.samples_dir.mkdir(parents=True, exist_ok=True)
    stored = config.samples_dir / digest
    if not stored.exists():
        fd, tmp_name = tempfile.mkstemp(dir=config.samples_dir, prefix=f".{digest}.", suffix=".tmp")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as out, open(path, "rb") as src:
                shutil.copyfileobj(src, out)
            if sha256_file(tmp) != digest:
                raise RuntimeError(f"o arquivo mudou durante o registro: {path}")
            os.chmod(tmp, _READ_ONLY)
            tmp.rename(stored)
        finally:
            if tmp.exists():
                tmp.unlink()

    sample = Sample(
        id=digest[:12],
        sha256=digest,
        original_name=path.name,
        size=stored.stat().st_size,
        stored_path=str(stored),
        created_at=now(),
    )
    with conn:
        conn.execute(
            "INSERT INTO samples (id, sha256, original_name, size, stored_path, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                sample.id,
                sample.sha256,
                sample.original_name,
                sample.size,
                sample.stored_path,
                sample.created_at,
            ),
        )
    return sample


def get(conn: sqlite3.Connection, sample_id: str) -> Sample:
    row = conn.execute("SELECT * FROM samples WHERE id = ?", (sample_id,)).fetchone()
    if row is None:
        raise SampleNotFound(f"amostra não encontrada: {sample_id}")
    return _from_row(row)
