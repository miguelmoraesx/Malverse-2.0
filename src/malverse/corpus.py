"""Compila o corpus sintético e registra os hashes na lista permitida.

Só entra na lista o que esta função acabou de compilar, a partir dos `.c` de corpus/.
A compilação acontece numa pasta temporária nova: um arquivo deixado na pasta de build
(por exemplo, uma amostra real guardada ali por engano) nunca é liberado. Não existe comando
para liberar um binário qualquer: essa é a trava que impede executar uma amostra real no host
(Q1 em docs/mvp.md).
"""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from malverse.config import Config
from malverse.samples import now, sha256_file


def build(conn: sqlite3.Connection, config: Config, source_dir: Path) -> dict[str, str]:
    """Compila corpus/ do zero e devolve {nome: sha256} dos alvos recém-compilados."""
    source_dir = Path(source_dir)
    names = sorted(p.stem for p in source_dir.glob("*.c"))
    if not names:
        raise RuntimeError(f"no .c files in {source_dir}")
    config.workspace.mkdir(parents=True, exist_ok=True)
    config.env_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=config.workspace, prefix=".corpus-build-") as tmp:
        tmp_dir = Path(tmp)
        r = subprocess.run(
            [
                "make",
                "-s",
                "-B",
                "-C",
                str(source_dir),
                f"BUILD_DIR={tmp_dir}",
                f"ENV_ROOT={config.env_dir}",
            ],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            raise RuntimeError(f"falha ao compilar o corpus:\n{r.stderr}")
        missing = [n for n in names if not (tmp_dir / n).is_file()]
        if missing:
            raise RuntimeError(f"the Makefile did not produce: {', '.join(missing)}")

        built = {n: sha256_file(tmp_dir / n) for n in names}
        config.corpus_build_dir.mkdir(parents=True, exist_ok=True)
        for n in names:
            dest = config.corpus_build_dir / n
            dest.unlink(missing_ok=True)
            shutil.move(tmp_dir / n, dest)

    with conn:
        # A lista do corpus é substituída: hashes de versões antigas deixam de valer.
        conn.execute("DELETE FROM allowlist WHERE source LIKE 'corpus:%'")
        for name, digest in built.items():
            conn.execute(
                "INSERT OR IGNORE INTO allowlist (sha256, source, added_at) VALUES (?, ?, ?)",
                (digest, f"corpus:{name}", now()),
            )
    return built


def is_allowed(conn: sqlite3.Connection, sha256: str) -> bool:
    row = conn.execute("SELECT 1 FROM allowlist WHERE sha256 = ?", (sha256,)).fetchone()
    return row is not None
