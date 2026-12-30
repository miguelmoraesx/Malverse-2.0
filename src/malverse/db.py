"""Conexão SQLite e aplicação do schema."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from importlib import resources

from malverse.config import Config

SCHEMA_VERSION = 2
# Cada arquivo leva o banco da versão anterior para a seguinte. Só migrações aditivas.
_MIGRATIONS = {1: "schema.sql", 2: "schema_v2.sql"}


def connect(config: Config) -> sqlite3.Connection:
    """Abre o banco do workspace, criando o schema se preciso."""
    config.workspace.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < SCHEMA_VERSION:
        for target in range(version + 1, SCHEMA_VERSION + 1):
            sql = resources.files("malverse").joinpath(_MIGRATIONS[target]).read_text("utf-8")
            # executescript faz COMMIT antes; o script inteiro roda numa transação explícita.
            try:
                conn.executescript(
                    f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {target};\nCOMMIT;"
                )
            except sqlite3.Error:
                if conn.in_transaction:
                    conn.rollback()
                conn.close()
                raise
    elif version != SCHEMA_VERSION:
        conn.close()
        raise RuntimeError(
            f"database has schema v{version}, this version expects v{SCHEMA_VERSION}:"
            f" {config.db_path}"
        )
    return conn


@contextmanager
def immediate(conn: sqlite3.Connection):
    """Transação com trava de escrita desde o início (CLI e interface web podem concorrer)."""
    if conn.in_transaction:
        raise RuntimeError("pending transaction: the caller must commit first")
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.rollback()
        raise
    conn.commit()
