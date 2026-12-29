"""Tipos de dados que circulam entre os módulos."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class RunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"  # o binário rodou e terminou (com qualquer código de saída)
    TIMEOUT = "timeout"  # o binário rodou e foi encerrado pelo timeout
    EXECUTOR_ERROR = "executor_error"  # falha do ambiente de análise, não do binário (D12)
    REFUSED = "refused"  # a política recusou executar; nada rodou


class LineKind(StrEnum):
    SYSCALL = "syscall"
    SIGNAL = "signal"
    EXIT = "exit"
    KILLED = "killed"
    UNPARSED = "unparsed"  # nunca descartada: o trace bruto é a evidência (D13)


@dataclass(frozen=True)
class Sample:
    id: str
    sha256: str
    original_name: str
    size: int
    stored_path: str
    created_at: str


@dataclass(frozen=True)
class TraceLine:
    pid: int
    line_no: int
    kind: LineKind
    raw_line: str
    ts: float | None = None
    name: str | None = None
    args_raw: str | None = None
    retval: str | None = None
    errno: str | None = None
    errno_desc: str | None = None
    unfinished: bool = False
    resumed: bool = False


@dataclass
class Run:
    id: int
    label: str
    sample_id: str
    seq: int
    status: RunStatus
    exit_code: int | None = None
    term_signal: str | None = None
    error: str | None = None
    root_pid: int | None = None
    run_dir: str | None = None
    extra: dict = field(default_factory=dict)
