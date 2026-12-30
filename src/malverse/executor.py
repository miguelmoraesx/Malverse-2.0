"""Executores. O MVP-0 só tem o local, que NÃO é sandbox (ver docs/mvp.md, modelo de ameaça).

O LocalStraceExecutor corta a rede IP com `unshare -Un` e encerra a árvore inteira no timeout.
Ele não isola o sistema de arquivos, o uid real nem sockets Unix por caminho. Por isso a
política em runs.py só deixa rodar o corpus sintético compilado pela própria ferramenta.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

# Ambiente mínimo e explícito: nada de HOME, tokens, SSH_AUTH_SOCK ou DBUS da sessão.
MINIMAL_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}


class ExecutorError(Exception):
    """Falha do ambiente de análise. O binário não chegou a rodar (D12)."""


@dataclass
class ExecResult:
    argv: list[str]
    env: dict[str, str]
    cwd: str
    started_at: str
    ended_at: str
    duration_s: float
    timed_out: bool
    returncode: int | None
    stdout_path: str
    stderr_path: str


class Executor(Protocol):
    name: str

    def preflight(self) -> None: ...

    def run(
        self, binary: Path, work_dir: Path, evidence_dir: Path, timeout_s: float
    ) -> ExecResult: ...

    def strace_version(self) -> str: ...


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


_PR_SET_PDEATHSIG = 1
_libc = ctypes.CDLL(None, use_errno=True)


def _die_with_parent(parent_pid: int):
    """preexec_fn: se o processo de controle (Python) morrer, até por SIGKILL, o kernel manda
    SIGKILL para o strace, e o --kill-on-exit leva junto todos os processos traçados."""

    def setup() -> None:
        if _libc.prctl(_PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0) != 0:
            os._exit(127)
        if os.getppid() != parent_pid:  # o pai morreu antes do prctl
            os._exit(127)

    return setup


def _kill_tree(proc: subprocess.Popen) -> None:
    """SIGKILL no grupo do strace. Com --kill-on-exit, o kernel mata os processos traçados
    que saíram do grupo (setsid)."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


class LocalStraceExecutor:
    """strace no host, sem rede (unshare -Un), com timeout que mata a árvore inteira."""

    name = "local-unshare-strace"

    def __init__(self, unshare: str = "unshare", strace: str = "strace") -> None:
        # Caminho absoluto resolvido uma vez: a pré-checagem e a execução usam o mesmo binário,
        # mesmo com o PATH mínimo da execução.
        self.unshare = shutil.which(unshare) or unshare
        self.strace = shutil.which(strace) or strace

    def preflight(self) -> None:
        """Falha fechado: se o isolamento de rede ou o strace não funcionam, nada roda."""
        for argv in ([self.unshare, "-Un", "true"], [self.strace, "-V"]):
            try:
                r = subprocess.run(argv, capture_output=True, text=True, timeout=10)
            except (OSError, subprocess.TimeoutExpired) as e:
                raise ExecutorError(f"preflight check failed ({argv[0]}): {e}") from e
            if r.returncode != 0:
                raise ExecutorError(
                    f"preflight check failed ({' '.join(argv)}): {r.stderr.strip()}"
                )

    def strace_version(self) -> str:
        r = subprocess.run([self.strace, "-V"], capture_output=True, text=True, timeout=10)
        return r.stdout.splitlines()[0].strip() if r.stdout else "desconhecida"

    def argv(self, binary: Path, evidence_dir: Path) -> list[str]:
        # unshare sem --fork faz exec do strace, que fica como líder do grupo de processos.
        # --kill-on-exit: se o strace morrer, o kernel mata todos os processos traçados,
        # inclusive os que saíram do grupo com setsid().
        return [
            self.unshare,
            "-Un",
            self.strace,
            "--kill-on-exit",
            "-f",
            "-ff",
            "-ttt",
            "-y",
            "-s",
            "256",
            "-o",
            str(evidence_dir / "trace"),
            str(binary),
        ]

    def run(self, binary: Path, work_dir: Path, evidence_dir: Path, timeout_s: float) -> ExecResult:
        """Roda com cwd=work_dir. Traces, stdout e stderr vão para evidence_dir."""
        argv = self.argv(binary, evidence_dir)
        stdout_path = evidence_dir / "stdout"
        stderr_path = evidence_dir / "stderr"
        started_at = _now()
        t0 = time.monotonic()
        timed_out = False
        with open(stdout_path, "wb") as out, open(stderr_path, "wb") as err:
            try:
                proc = subprocess.Popen(
                    argv,
                    cwd=work_dir,
                    env=MINIMAL_ENV,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=err,
                    start_new_session=True,
                    preexec_fn=_die_with_parent(os.getpid()),
                )
            except OSError as e:
                raise ExecutorError(f"could not start the run: {e}") from e
            try:
                returncode = proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill_tree(proc)
                returncode = proc.wait()
            except BaseException:
                # Ctrl-C ou qualquer outra saída: nada pode continuar rodando no host.
                _kill_tree(proc)
                proc.wait()
                raise
        return ExecResult(
            argv=argv,
            env=dict(MINIMAL_ENV),
            cwd=str(work_dir),
            started_at=started_at,
            ended_at=_now(),
            duration_s=time.monotonic() - t0,
            timed_out=timed_out,
            returncode=returncode,
            stdout_path=str(stdout_path),
            stderr_path=str(stderr_path),
        )
