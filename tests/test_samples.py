"""A1: registro de amostra com SHA256 e cópia somente leitura, sem tocar no original."""

from __future__ import annotations

import hashlib
import os
import stat

from malverse import samples


def _write(path, data: bytes):
    path.write_bytes(data)
    return path


def test_sha256_matches_hashlib(tmp_path):
    f = _write(tmp_path / "x.bin", b"\x7fELF qualquer conteudo")
    assert samples.sha256_file(f) == hashlib.sha256(f.read_bytes()).hexdigest()


def test_register_stores_readonly_copy_and_keeps_original(conn, cfg, tmp_path):
    original = _write(tmp_path / "amostra.elf", b"\x7fELF" + os.urandom(64))
    before = original.read_bytes()
    before_mode = original.stat().st_mode

    s = samples.register(conn, cfg, original)

    assert s.sha256 == hashlib.sha256(before).hexdigest()
    assert s.id == s.sha256[:12]
    assert s.original_name == "amostra.elf"
    assert s.size == len(before)

    stored = cfg.workspace / s.stored_path if not os.path.isabs(s.stored_path) else s.stored_path
    stored_mode = os.stat(stored).st_mode
    assert not stored_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
    assert open(stored, "rb").read() == before

    assert original.read_bytes() == before
    assert original.stat().st_mode == before_mode


def test_register_is_idempotent(conn, cfg, tmp_path):
    f = _write(tmp_path / "a.elf", b"\x7fELF mesmo conteudo")
    g = _write(tmp_path / "b.elf", b"\x7fELF mesmo conteudo")
    assert samples.register(conn, cfg, f).id == samples.register(conn, cfg, g).id
    assert conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == 1


def test_get_returns_registered_sample(conn, cfg, tmp_path):
    s = samples.register(conn, cfg, _write(tmp_path / "c.elf", b"\x7fELF c"))
    assert samples.get(conn, s.id) == s
