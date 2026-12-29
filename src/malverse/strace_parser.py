"""Parser mínimo dos traces do strace (-f -ff -ttt -y). O trace bruto é sempre preservado.

Cada arquivo trace.<pid> tem uma linha por evento, prefixada pelo horário (-ttt):

    1735480000.123456 openat(AT_FDCWD, "/x", O_RDONLY) = -1 ENOENT (No such file or directory)
    1735480000.2 wait4(-1,  <unfinished ...>
    1735480000.3 <... wait4 resumed>[...], 0, NULL) = 101
    1735480000.4 --- SIGCHLD {si_signo=SIGCHLD, ...} ---
    1735480000.5 +++ exited with 2 +++
    1735480000.6 +++ killed by SIGKILL +++

Uma linha que não se encaixa em nada vira LineKind.UNPARSED, com o texto bruto.
"""

from __future__ import annotations

import re
from pathlib import Path

from malverse.schemas import LineKind, TraceLine

PARSER_VERSION = "1"

_TS = re.compile(r"^(?P<ts>\d+\.\d+) (?P<body>.*)$", re.S)
_SIGNAL = re.compile(r"^--- (?P<sig>SIG\w+) .*---$")
_EXITED = re.compile(r"^\+\+\+ exited with (?P<code>-?\d+) \+\+\+$")
_KILLED = re.compile(r"^\+\+\+ killed by (?P<sig>SIG\w+)(?: \(core dumped\))? \+\+\+$")
_UNFINISHED = re.compile(r"^(?P<name>\w+)\((?P<args>.*?)\s*<unfinished \.\.\.>$", re.S)
_RESUMED = re.compile(r"^<\.\.\. (?P<name>\w+) resumed>(?P<rest>.*)$", re.S)
_CALL = re.compile(r"^(?P<name>\w+)\((?P<rest>.*)$", re.S)
# Resultado no fim da linha: ") = ret[<fd-path>] [ERRNO (descrição)] [(nota)]"
_RESULT = re.compile(
    r"\)\s+=\s+(?P<ret>-?\d+|0x[0-9a-fA-F]+|\?)(?:<[^>]*>)?"
    r"(?:\s+(?P<errno>E[A-Z0-9_]+)\s+\((?P<edesc>.*)\))?"
    r"(?:\s+\((?P<note>[^()]*)\))?\s*$",
    re.S,
)
_CHILD_CREATORS = {"clone", "clone3", "fork", "vfork"}


def _split_result(rest: str) -> tuple[str, re.Match[str]] | None:
    """Separa "args) = resultado". Usa a última ocorrência válida de ") = "."""
    for m in reversed(list(_RESULT.finditer(rest))):
        if m.end() == len(rest.rstrip()) or rest[m.end() :].strip() == "":
            return rest[: m.start()], m
    return None


def parse_line(raw: str, pid: int, line_no: int) -> TraceLine:
    raw = raw.rstrip("\n")
    base = {"pid": pid, "line_no": line_no, "raw_line": raw}

    m = _TS.match(raw)
    if m is None:
        return TraceLine(kind=LineKind.UNPARSED, **base)
    ts = float(m["ts"])
    body = m["body"]
    base["ts"] = ts

    if s := _SIGNAL.match(body):
        return TraceLine(kind=LineKind.SIGNAL, name=s["sig"], **base)
    if e := _EXITED.match(body):
        return TraceLine(kind=LineKind.EXIT, retval=e["code"], **base)
    if k := _KILLED.match(body):
        return TraceLine(kind=LineKind.KILLED, name=k["sig"], **base)
    if u := _UNFINISHED.match(body):
        return TraceLine(
            kind=LineKind.SYSCALL, name=u["name"], args_raw=u["args"], unfinished=True, **base
        )

    resumed = False
    if r := _RESUMED.match(body):
        name, rest, resumed = r["name"], r["rest"], True
    elif c := _CALL.match(body):
        name, rest = c["name"], c["rest"]
    else:
        return TraceLine(kind=LineKind.UNPARSED, **base)

    split = _split_result(rest)
    if split is None:
        return TraceLine(kind=LineKind.UNPARSED, **base)
    args, res = split
    return TraceLine(
        kind=LineKind.SYSCALL,
        name=name,
        args_raw=args,
        retval=res["ret"],
        errno=res["errno"],
        errno_desc=res["edesc"],
        resumed=resumed,
        **base,
    )


def parse_trace_file(path: Path) -> list[TraceLine]:
    """Lê um arquivo trace.<pid>."""
    pid = int(Path(path).name.rsplit(".", 1)[1])
    with open(path, encoding="utf-8", errors="backslashreplace") as f:
        return [parse_line(line, pid, n) for n, line in enumerate(f, start=1)]


def find_root_pid(lines: list[TraceLine]) -> int | None:
    """O processo raiz é o único PID que não foi criado por clone/fork de outro PID traçado."""
    pids = {t.pid for t in lines}
    children = {
        int(t.retval)
        for t in lines
        if t.kind is LineKind.SYSCALL
        and t.name in _CHILD_CREATORS
        and t.retval is not None
        and t.retval.isdigit()
    }
    roots = pids - children
    return roots.pop() if len(roots) == 1 else None
