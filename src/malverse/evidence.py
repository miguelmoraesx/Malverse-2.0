"""Coletor de evidências (componente 5): linhas do trace de uma run → evidências → fatos.

Regras:
- Toda evidência aponta para as linhas do trace que a sustentam (line_ids = trace_lines.id).
- Sujeitos e valores de fatos são determinísticos: nunca levam pid, fd, endereço de memória
  ou horário (A1). Caminhos da run e do ambiente são normalizados para `<run>/` e `<env>/`,
  para que runs diferentes produzam as mesmas chaves.
- Ruído (noise.py) continua sendo evidência, só fica marcado.
- Ausência de observação não vira ausência de comportamento: o diagnóstico nunca diz isso.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field, replace

from malverse import noise
from malverse.schemas import LineKind, TraceLine

COLLECTOR_VERSION = "2"

_OPEN_CALLS = {"open", "openat", "openat2", "creat"}
_PROBE_CALLS = {
    "stat",
    "lstat",
    "newfstatat",
    "statx",
    "access",
    "faccessat",
    "faccessat2",
    "readlink",
    "readlinkat",
}
_SPAWN_CALLS = {"clone", "clone3", "fork", "vfork"}
_SYSTEM_CALLS = {"uname", "sysinfo"}
_READ_CALLS = {"read", "pread64", "readv", "preadv", "preadv2"}
_IO_CALLS = _READ_CALLS | {
    "write",
    "pwrite64",
    "writev",
    "pwritev",
    "pwritev2",
    "close",
    "dup",
    "dup2",
    "dup3",
}
_FD = re.compile(r"^\s*(\d+)(?:<([^>]*)>)?(?:,|$)")
_BLOCKED_ERRNOS = {"ENETUNREACH", "EHOSTUNREACH", "ENETDOWN"}

_LIB = re.compile(r"\.so(\.\d+)*$")
_DIRFD = re.compile(r"^\s*(?:AT_FDCWD|\d+)<([^>]*)>")
_INET = re.compile(r'sa_family=AF_INET, sin_port=htons\((\d+)\), sin_addr=inet_addr\("([^"]+)"\)')
_INET6 = re.compile(
    r'sa_family=AF_INET6, sin6_port=htons\((\d+)\).*?inet_pton\(AF_INET6, "([^"]+)"'
)
_UNIX = re.compile(r'sa_family=AF_UNIX, sun_path=(@?"[^"]*")')
_FAMILY = re.compile(r"sa_family=(AF_\w+)")


@dataclass
class Evidence:
    kind: str
    domain: str
    subject: str
    detail: dict = field(default_factory=dict)
    line_ids: list[int] = field(default_factory=list)
    noise: bool = False
    noise_reason: str | None = None


@dataclass(frozen=True)
class FactSpec:
    domain: str
    subject: str
    attribute: str
    value: str | None  # None = desconhecido
    provenance: str
    note: str | None = None


def _under(path: str, prefix: str) -> str | None:
    """Resto de `path` se ele estiver dentro de `prefix`, comparando componentes inteiros."""
    prefix = posixpath.normpath(prefix)
    if path == prefix:
        return ""
    if path.startswith(prefix + "/"):
        return path[len(prefix) :]
    return None


def normalize_path(path: str, run_dir: str, env_dir: str, base: str | None = None) -> str:
    """Caminho comparável entre runs: `<run>/...`, `<env>/...` ou absoluto. Sem seguir links."""
    if not path.startswith("/") and base:
        path = posixpath.join(base, path)
    path = posixpath.normpath(path) if path else path
    for prefix, tag in ((run_dir, "<run>"), (env_dir, "<env>")):
        rest = _under(path, prefix)
        if rest is not None:
            return tag + rest
    return path


_SIMPLE_ESCAPES = {"n": 10, "t": 9, "r": 13, "v": 11, "f": 12, "\\": 92, '"': 34, "'": 39}


def _first_quoted(args: str | None) -> str | None:
    """Primeira string entre aspas, com os escapes do strace decodificados (\\", \\303\\251...)."""
    if not args:
        return None
    start = args.find('"')
    if start == -1:
        return None
    out = bytearray()
    i = start + 1
    while i < len(args):
        c = args[i]
        if c == '"':
            return out.decode("utf-8", errors="backslashreplace")
        if c == "\\" and i + 1 < len(args):
            n = args[i + 1]
            if n in "xX" and re.fullmatch("[0-9a-fA-F]{2}", args[i + 2 : i + 4]):
                out.append(int(args[i + 2 : i + 4], 16))
                i += 4
                continue
            if n in "01234567":
                j = i + 1
                while j < len(args) and j < i + 4 and args[j] in "01234567":
                    j += 1
                out.append(int(args[i + 1 : j], 8) & 0xFF)
                i = j
                continue
            if n in _SIMPLE_ESCAPES:
                out.append(_SIMPLE_ESCAPES[n])
                i += 2
                continue
        out += c.encode("utf-8")
        i += 1
    return None  # string sem fim: não inventa um caminho


def _ok(t: TraceLine) -> bool:
    return t.retval is not None and t.errno is None and not t.retval.startswith("-")


class _Acc:
    """Agrupa resultados iguais, mantendo tentativas distintas e suas respectivas linhas."""

    def __init__(self) -> None:
        self.items: dict[tuple, Evidence] = {}
        self.writes: dict[str, Evidence] = {}

    def add(self, kind: str, domain: str, subject: str, line_id: int, **detail) -> Evidence:
        key = (kind, subject, tuple(sorted(detail.items())))
        ev = self.items.get(key)
        if ev is None:
            ev = Evidence(kind=kind, domain=domain, subject=subject)
            self.items[key] = ev
            if kind == "file_written":
                self.writes[subject] = ev
        ev.line_ids.append(line_id)
        ev.detail.update(detail)
        return ev


def _address(args: str) -> str:
    if m := _INET.search(args):
        return f"AF_INET {m.group(2)}:{m.group(1)}"
    if m := _INET6.search(args):
        return f"AF_INET6 [{m.group(2)}]:{m.group(1)}"
    if m := _UNIX.search(args):
        return f"AF_UNIX {m.group(1)}"
    if m := _FAMILY.search(args):
        return m.group(1)
    return "unparsed address"


def _calls(ordered):
    """Junta pares pelo PID. O resultado e a ordem vêm da retomada."""
    calls, pairs, gaps = [], {}, []
    pending = {}
    for i, t in ordered:
        if t.kind is not LineKind.SYSCALL:
            continue
        if t.unfinished:
            if t.pid in pending:
                gaps.append(pending[t.pid][0])
            pending[t.pid] = (i, t)
            continue
        if t.resumed:
            start = pending.pop(t.pid, None)
            if start is None or start[1].name != t.name:
                if start:
                    gaps.append(start[0])
                gaps.append(i)
                continue
            pairs[i] = start[0]
            t = replace(t, args_raw=(start[1].args_raw or "") + (t.args_raw or ""))
        if t.retval in (None, "?"):
            if t.name not in ("exit", "exit_group", "rt_sigreturn"):
                gaps.append(i)
            continue
        calls.append((i, t))
    gaps.extend(i for i, _ in pending.values())
    return calls, pairs, gaps


def _io(acc, opened, line_id, t, run_dir, env_dir):
    """Vincula a transferência ao arquivo, nunca aos dados entre aspas de read/write."""
    m = _FD.match(t.args_raw or "")
    if not m:
        return
    key = (t.pid, m[1])
    if t.name == "close":
        opened.pop(key, None)
        return
    if t.name in ("dup", "dup2", "dup3"):
        if _ok(t):
            dest = (t.pid, t.retval)
            if key in opened:
                opened[dest] = opened[key]
            else:
                opened.pop(dest, None)
        return
    # -y tem precedência sobre o cache, inclusive após reutilização ou herança do fd.
    path = opened.get(key)
    if m[2] is not None:
        path = normalize_path(m[2], run_dir, env_dir) if m[2].startswith("/") else None
        if path:
            opened[key] = path
        else:
            opened.pop(key, None)
    if not path or path.startswith("<run>/evidence/") or _LIB.search(path):
        return
    reading = t.name in _READ_CALLS
    if not _ok(t):
        acc.add("io_error", "filesystem", path, line_id, errno=t.errno, operation=t.name)
    elif t.retval == "0":
        acc.add("io_empty", "filesystem", path, line_id, operation=t.name)
    elif t.retval.isdigit():
        kind = "file_read" if reading else "file_written"
        ev = acc.add(kind, "filesystem", path, line_id)
        attr = "bytes_read" if reading else "bytes_written"
        ev.detail[attr] = ev.detail.get(attr, 0) + int(t.retval)


def collect(lines: list[tuple[int, TraceLine]], run_dir: str, env_dir: str) -> list[Evidence]:
    """Evidências de uma run, a partir das linhas (trace_lines.id, TraceLine)."""
    ordered = sorted(lines, key=lambda x: (x[1].ts or 0.0, x[0]))
    calls, pairs, gaps = _calls(ordered)
    first_exec = next((i for i, t in calls if t.name == "execve"), None)
    root_pid = next((t.pid for i, t in calls if i == first_exec), None)
    acc = _Acc()
    opened = {}
    libs: dict[str, list[tuple[int, TraceLine, str]]] = {}
    for i in gaps:
        acc.add("trace_gap", "execution", "incomplete call", i)
    for line_id, t in calls:
        name = t.name or ""
        if name in _IO_CALLS:
            _io(acc, opened, line_id, t, run_dir, env_dir)
        elif name in _OPEN_CALLS or name in _PROBE_CALLS:
            if name in _OPEN_CALLS and _ok(t):
                opened.pop((t.pid, t.retval), None)
            raw = _first_quoted(t.args_raw)
            if not raw:
                continue
            m = _DIRFD.match(t.args_raw or "")
            path = normalize_path(raw, run_dir, env_dir, base=m.group(1) if m else None)
            if _LIB.search(posixpath.basename(path)):
                libs.setdefault(posixpath.basename(path), []).append((line_id, t, path))
            elif t.errno == "ENOENT":
                acc.add("file_missing", "filesystem", path, line_id)
            elif not _ok(t):
                acc.add("file_error", "filesystem", path, line_id, errno=t.errno)
            elif name in _OPEN_CALLS:
                opened[t.pid, t.retval] = path
                acc.add("file_opened", "filesystem", path, line_id)
            else:
                acc.add("file_present", "filesystem", path, line_id)
        elif name in _SPAWN_CALLS and _ok(t):
            kind = "thread_spawned" if "CLONE_THREAD" in (t.args_raw or "") else "process_spawned"
            ev = acc.add(kind, "processes", "process tree", line_id)
            ev.detail["count"] = len(ev.line_ids)
        elif name == "setsid" and _ok(t):
            acc.add("session_created", "processes", "process tree", line_id)
        elif name == "execve" and line_id != first_exec:
            path = normalize_path(_first_quoted(t.args_raw) or "?", run_dir, env_dir)
            acc.add("program_executed", "processes", path, line_id, errno=t.errno)
        elif name == "connect":
            addr = _address(t.args_raw or "")
            acc.add(
                "connect_attempt",
                "services",
                addr,
                line_id,
                errno=t.errno,
                connected=t.retval == "0",
            )
        elif name in _SYSTEM_CALLS and _ok(t):
            acc.add("system_query", "system", name, line_id)

    for base, attempts in libs.items():
        found = any(_ok(t) for _, t, _ in attempts)
        denied = any(t.errno not in (None, "ENOENT") for _, t, _ in attempts)
        for i, t, path in attempts:
            if _ok(t):
                kind = "library_opened" if t.name in _OPEN_CALLS else "library_present"
                acc.add(kind, "libraries", base, i, path=path)
            elif t.errno != "ENOENT":
                acc.add("library_error", "libraries", base, i, path=path, errno=t.errno)
            elif found or denied:
                ev = acc.add("library_search", "libraries", base, i, path=path)
                if found:
                    ev.noise = True
                    ev.noise_reason = "the library was found at another path"
            else:
                ev = acc.add("library_missing", "libraries", base, i)
                ev.detail.setdefault("paths", []).append(path)

    for line_id, t in ordered:
        if t.pid == root_pid and t.kind in (LineKind.EXIT, LineKind.KILLED):
            detail = {"exit_code": int(t.retval)} if t.kind is LineKind.EXIT else {"signal": t.name}
            acc.add("execution_end", "execution", "root process", line_id, **detail)

    # A ordem de inserção dos fatos define a visão vigente. Em A, B, A deve vencer A.
    order = {i: n for n, (i, _) in enumerate(ordered)}
    transfers = {e.subject for e in acc.items.values() if e.kind in ("file_read", "file_written")}
    evidences = []
    for ev in acc.items.values():
        # Uma leitura positiva normalmente é seguida de outra, de zero bytes (EOF).
        # Só registrar acesso sem transferência quando não houve I/O positivo nesse arquivo.
        if (
            ev.kind == "io_empty"
            and ev.subject not in transfers
            and ev.detail["operation"] in _READ_CALLS
        ):
            ev.detail["bytes_read"] = 0
        if ev.kind == "file_read" and ev.subject in acc.writes:
            written = acc.writes[ev.subject]
            written.line_ids.extend(ev.line_ids)
            written.detail.update(ev.detail, also_read=True)
            continue
        evidences.append(ev)
    evidences.sort(key=lambda ev: max(order[i] for i in ev.line_ids))
    for ev in evidences:
        ev.line_ids = sorted(set(ev.line_ids) | {pairs[i] for i in ev.line_ids if i in pairs})
        if ev.domain in ("filesystem", "libraries") and not ev.noise:
            paths = ev.detail.get("paths") or [ev.detail.get("path") or ev.subject]
            reasons = [noise.reason(p) for p in paths]
            if reasons and all(reasons):
                ev.noise, ev.noise_reason = True, reasons[0]
    return evidences


def facts_for(ev: Evidence) -> list[FactSpec]:
    """Fatos do modelo de ambiente sustentados por uma evidência (observado / desconhecido)."""
    d, s = ev.domain, ev.subject

    def obs(attribute: str, value: str, note: str | None = None) -> FactSpec:
        return FactSpec(d, s, attribute, value, "observado", note)

    def unknown(attribute: str, note: str) -> FactSpec:
        return FactSpec(d, s, attribute, None, "desconhecido", note)

    match ev.kind:
        case "file_missing":
            return [
                obs("existence", "absent"),
                unknown(
                    "expected content", "the binary looked for the file; its format is not observed"
                ),
            ]
        case "io_empty" if ev.detail.get("bytes_read") == 0:
            return [obs("access", "0-byte read")]
        case "file_read":
            return [obs("access", "read")]
        case "file_written":
            access = "read and written" if ev.detail.get("also_read") else "written"
            return [obs("access", access)]
        case "file_present" | "file_opened":
            return [obs("existence", "present")]
        case "file_error":
            return [obs("access", f"failed: {ev.detail.get('errno')}")]
        case "library_error":
            return [obs("access", f"failed: {ev.detail['errno']}")]
        case "library_opened" | "library_present":
            return [obs("availability", "available")]
        case "library_missing":
            return [
                obs("availability", "absent"),
                unknown("semantics", "functions and behavior expected from the library"),
            ]
        case "process_spawned":
            return [obs("child processes created", str(ev.detail["count"]))]
        case "thread_spawned":
            return [obs("threads created", str(ev.detail["count"]))]
        case "session_created":
            return [obs("new session (setsid)", "yes")]
        case "program_executed":
            err = ev.detail.get("errno")
            return [obs("executed", f"failed: {err}" if err else "yes")]
        case "connect_attempt":
            err = ev.detail.get("errno")
            if err in ("EINPROGRESS", "EALREADY"):
                value, note = "pending", "completion of the connection not yet observed"
            elif ev.detail.get("connected"):
                value, note = "established", None
            elif err in _BLOCKED_ERRNOS and s.startswith("AF_INET"):
                value = f"blocked by the analysis environment ({err})"
                note = (
                    "the network is cut by the executor (unshare -Un):"
                    " nothing can be concluded about the service"
                )
            else:
                value, note = f"failed ({err})", None
            return [
                obs("connection", value, note),
                unknown(
                    "expected response",
                    "what the binary would do with the response was not observed",
                ),
            ]
        case "system_query":
            return [obs("queried", "yes")]
    return []


def diagnose(status: str, exit_code, term_signal, evidences: list[Evidence], unparsed: int) -> str:
    """Diagnóstico determinístico da execução. Nunca afirma ausência de comportamento."""
    if status == "refused":
        return "not executed: refused by the policy (nothing ran)"
    if status == "executor_error":
        return "analysis environment failure: nothing can be concluded about the binary"
    if status == "running":
        return "run without a recorded end"

    parts = []
    if status == "timeout":
        parts.append("stopped by timeout: the observed behavior may be incomplete")
    elif term_signal:
        parts.append(f"terminated by signal {term_signal}")
    elif exit_code == 0:
        parts.append("run complete (exit 0)")
    else:
        parts.append(f"terminated with an error (exit {exit_code})")

    real = [e for e in evidences if not e.noise]
    if status != "completed" or exit_code != 0:
        env_missing = [
            e.subject for e in real if e.kind == "file_missing" and e.subject.startswith("<env>/")
        ]
        libs_missing = [e.subject for e in real if e.kind == "library_missing"]
        if env_missing:
            parts.append(
                "possible cause: expected file missing from the simulated environment: "
                + ", ".join(env_missing)
            )
        if libs_missing:
            parts.append("possible cause: missing library: " + ", ".join(libs_missing))
    blocked = [
        e
        for e in real
        if e.kind == "connect_attempt"
        and not e.detail.get("connected")
        and e.detail.get("errno") in _BLOCKED_ERRNOS
    ]
    if blocked:
        parts.append(f"{len(blocked)} network destination(s) blocked by the analysis environment")
    if any(e.kind == "trace_gap" for e in real):
        parts.append("incomplete call in the trace: partial coverage")
    if unparsed:
        parts.append(f"{unparsed} trace line(s) not interpreted: partial coverage")
    return "; ".join(parts)
