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
from dataclasses import dataclass, field

from malverse import noise
from malverse.schemas import LineKind, TraceLine

COLLECTOR_VERSION = "1"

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
_WRITE_FLAGS = ("O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND")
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
            if n in "xX" and i + 3 < len(args) + 1:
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
    """Acumula evidências por (kind, subject), na ordem da primeira ocorrência."""

    def __init__(self) -> None:
        self.items: dict[tuple[str, str], Evidence] = {}

    def add(self, kind: str, domain: str, subject: str, line_id: int, **detail) -> Evidence:
        ev = self.items.get((kind, subject))
        if ev is None:
            ev = Evidence(kind=kind, domain=domain, subject=subject)
            self.items[(kind, subject)] = ev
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
    return "endereço não interpretado"


def collect(lines: list[tuple[int, TraceLine]], run_dir: str, env_dir: str) -> list[Evidence]:
    """Evidências de uma run, a partir das linhas (trace_lines.id, TraceLine)."""
    ordered = sorted(lines, key=lambda x: (x[1].ts if x[1].ts is not None else 0.0, x[0]))
    calls = [(i, t) for i, t in ordered if t.kind is LineKind.SYSCALL and t.retval is not None]

    # A primeira execve é o próprio strace iniciando a amostra: não é "programa executado".
    first_exec = next((i for i, t in calls if t.name == "execve"), None)
    root_pid = next((t.pid for i, t in calls if i == first_exec), None)

    acc = _Acc()
    libs: dict[str, list[tuple[int, TraceLine, str]]] = {}
    spawned: list[int] = []
    threads: list[int] = []

    for line_id, t in calls:
        name = t.name or ""
        if name in _OPEN_CALLS or name in _PROBE_CALLS:
            raw = _first_quoted(t.args_raw)
            if not raw:
                continue
            m = _DIRFD.match(t.args_raw or "")
            path = normalize_path(raw, run_dir, env_dir, base=m.group(1) if m else None)
            if _LIB.search(posixpath.basename(path)):
                libs.setdefault(posixpath.basename(path), []).append((line_id, t, path))
                continue
            if t.errno == "ENOENT":
                kind = "file_missing"
            elif t.errno is not None:
                kind = "file_error"
            elif name in _OPEN_CALLS:
                written = name == "creat" or any(f in (t.args_raw or "") for f in _WRITE_FLAGS)
                kind = "file_written" if written else "file_read"
            else:
                kind = "file_present"
            ev = acc.add(kind, "sistema_arquivos", path, line_id)
            if t.errno and t.errno != "ENOENT":
                ev.detail["errno"] = t.errno
        elif name in _SPAWN_CALLS and _ok(t):
            (threads if "CLONE_THREAD" in (t.args_raw or "") else spawned).append(line_id)
        elif name == "setsid" and _ok(t):
            acc.add("session_created", "processos", "árvore de processos", line_id)
        elif name == "execve" and line_id != first_exec:
            path = normalize_path(_first_quoted(t.args_raw) or "?", run_dir, env_dir)
            acc.add("program_executed", "processos", path, line_id, errno=t.errno)
        elif name == "connect":
            addr = _address(t.args_raw or "")
            ok = t.retval == "0" or t.errno == "EINPROGRESS"
            acc.add("connect_attempt", "servicos", addr, line_id, errno=t.errno, connected=ok)
        elif name in _SYSTEM_CALLS and _ok(t):
            acc.add("system_query", "propriedades_sistema", name, line_id)

    if spawned:
        ev = acc.add("process_spawned", "processos", "árvore de processos", spawned[0])
        ev.line_ids = spawned
        ev.detail["count"] = len(spawned)
    if threads:
        ev = acc.add("thread_spawned", "processos", "árvore de processos", threads[0])
        ev.line_ids = threads
        ev.detail["count"] = len(threads)

    for base, attempts in libs.items():
        found = [a for a in attempts if _ok(a[1])]
        failed = [a for a in attempts if not _ok(a[1])]
        if found:
            acc.add("library_loaded", "bibliotecas", base, found[0][0], path=found[0][2])
            acc.items[("library_loaded", base)].line_ids = [a[0] for a in found]
            if failed:
                ev = acc.add("library_search", "bibliotecas", base, failed[0][0])
                ev.line_ids = [a[0] for a in failed]
                ev.noise = True
                ev.noise_reason = "busca do loader: a biblioteca foi achada em outro caminho"
        else:
            ev = acc.add("library_missing", "bibliotecas", base, failed[0][0])
            ev.line_ids = [a[0] for a in failed]
            ev.detail["paths"] = sorted({a[2] for a in failed})

    for line_id, t in ordered:
        if t.pid == root_pid and t.kind in (LineKind.EXIT, LineKind.KILLED):
            detail = {"exit_code": int(t.retval)} if t.kind is LineKind.EXIT else {"signal": t.name}
            acc.add("execution_end", "execucao", "processo raiz", line_id, **detail)

    # Escrito e lido na mesma run: uma evidência só, com os dois acessos.
    for (kind, subject), read in list(acc.items.items()):
        written = acc.items.get(("file_written", subject))
        if kind == "file_read" and written is not None:
            written.line_ids = sorted(set(written.line_ids) | set(read.line_ids))
            written.detail["also_read"] = True
            del acc.items[(kind, subject)]

    evidences = list(acc.items.values())
    for ev in evidences:
        if ev.domain in ("sistema_arquivos", "bibliotecas") and not ev.noise:
            paths = ev.detail.get("paths") or [ev.detail.get("path") or ev.subject]
            reasons = [noise.reason(p) for p in paths]
            # Só é ruído se TODOS os caminhos forem ruído: uma biblioteca ausente cuja busca
            # passou por glibc-hwcaps continua sendo uma biblioteca ausente.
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
                obs("existência", "ausente"),
                unknown("conteúdo esperado", "o binário procurou o arquivo; o formato não é visto"),
            ]
        case "file_read":
            return [obs("existência", "presente"), obs("acesso", "lido")]
        case "file_written":
            access = "lido e escrito" if ev.detail.get("also_read") else "escrito"
            return [obs("existência", "presente"), obs("acesso", access)]
        case "file_present":
            return [obs("existência", "presente")]
        case "file_error":
            return [obs("acesso", f"falhou: {ev.detail.get('errno')}")]
        case "library_loaded":
            return [obs("disponibilidade", "disponível")]
        case "library_missing":
            return [
                obs("disponibilidade", "ausente"),
                unknown("semântica", "funções e comportamento esperados da biblioteca"),
            ]
        case "process_spawned":
            return [obs("processos filhos criados", str(ev.detail["count"]))]
        case "thread_spawned":
            return [obs("threads criadas", str(ev.detail["count"]))]
        case "session_created":
            return [obs("nova sessão (setsid)", "sim")]
        case "program_executed":
            err = ev.detail.get("errno")
            return [obs("executado", f"falhou: {err}" if err else "sim")]
        case "connect_attempt":
            err = ev.detail.get("errno")
            if ev.detail.get("connected"):
                value, note = "estabelecida", None
            elif err in _BLOCKED_ERRNOS and s.startswith("AF_INET"):
                value = f"bloqueada pelo ambiente de análise ({err})"
                note = "a rede é cortada pelo executor (unshare -Un): nada se conclui do serviço"
            else:
                value, note = f"falhou ({err})", None
            return [
                obs("conexão", value, note),
                unknown("resposta esperada", "o que o binário faria com a resposta não foi visto"),
            ]
        case "system_query":
            return [obs("consultado", "sim")]
    return []


def diagnose(status: str, exit_code, term_signal, evidences: list[Evidence], unparsed: int) -> str:
    """Diagnóstico determinístico da execução. Nunca afirma ausência de comportamento."""
    if status == "refused":
        return "não executada: recusada pela política (nada rodou)"
    if status == "executor_error":
        return "falha do ambiente de análise: nada se conclui sobre o binário"
    if status == "running":
        return "execução sem término registrado"

    parts = []
    if status == "timeout":
        parts.append("encerrada por timeout: o comportamento observado pode estar incompleto")
    elif term_signal:
        parts.append(f"terminou pelo sinal {term_signal}")
    elif exit_code == 0:
        parts.append("execução completa (exit 0)")
    else:
        parts.append(f"terminou com erro (exit {exit_code})")

    real = [e for e in evidences if not e.noise]
    if status != "completed" or exit_code != 0:
        env_missing = [
            e.subject for e in real if e.kind == "file_missing" and e.subject.startswith("<env>/")
        ]
        libs_missing = [e.subject for e in real if e.kind == "library_missing"]
        if env_missing:
            parts.append(
                "possível causa: arquivo esperado ausente no ambiente simulado: "
                + ", ".join(env_missing)
            )
        if libs_missing:
            parts.append("possível causa: biblioteca ausente: " + ", ".join(libs_missing))
    blocked = [
        e
        for e in real
        if e.kind == "connect_attempt"
        and not e.detail.get("connected")
        and e.detail.get("errno") in _BLOCKED_ERRNOS
    ]
    if blocked:
        parts.append(f"{len(blocked)} destino(s) de rede bloqueado(s) pelo ambiente de análise")
    if unparsed:
        parts.append(f"{unparsed} linha(s) do trace não interpretadas: cobertura parcial")
    return "; ".join(parts)
