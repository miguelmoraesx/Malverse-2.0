"""Coletor de evidências (unidade): normalização, evidências, fatos, ruído e diagnóstico."""

from __future__ import annotations

from conftest import FIXTURES

from malverse import evidence, noise
from malverse.evidence import Evidence
from malverse.strace_parser import parse_line, parse_trace_file

RUN = "/WS/runs/ae1fa3af04c1/RUN-001"
ENV = "/WS/env"


def _fixture_lines(tmp_path):
    p = tmp_path / "trace.4242"
    p.write_text((FIXTURES / "config_check.strace-6.19.trace").read_text())
    return [(t.line_no, t) for t in parse_trace_file(p)]


def _lines(*raw: str, pid: int = 100):
    return [(i + 1, parse_line(r, pid=pid, line_no=i + 1)) for i, r in enumerate(raw)]


def _by_kind(evs, kind):
    return [e for e in evs if e.kind == kind]


# ---------- normalização de caminhos ----------
def test_normalize_run_and_env_prefixes():
    n = evidence.normalize_path
    assert n(f"{RUN}/work/output.txt", RUN, ENV) == "<run>/work/output.txt"
    assert n(f"{RUN}/sample", RUN, ENV) == "<run>/sample"
    assert n(f"{ENV}/config_check.conf", RUN, ENV) == "<env>/config_check.conf"
    assert n("/etc/passwd", RUN, ENV) == "/etc/passwd"


def test_normalize_compares_whole_components():
    n = evidence.normalize_path
    assert n("/WS/env2/x", RUN, ENV) == "/WS/env2/x"
    assert n(f"{RUN}0/x", RUN, ENV) == f"{RUN}0/x"
    assert n(f"{ENV}/../segredo", RUN, ENV) == "/WS/segredo"


def test_normalize_relative_uses_base_dir():
    n = evidence.normalize_path
    assert n("output.txt", RUN, ENV, base=f"{RUN}/work") == "<run>/work/output.txt"


# ---------- coleta sobre o trace real ----------
def test_collect_real_config_check_trace(tmp_path):
    evs = evidence.collect(_fixture_lines(tmp_path), RUN, ENV)
    missing = {e.subject: e for e in _by_kind(evs, "file_missing")}
    conf = missing["<env>/config_check.conf"]
    assert not conf.noise and conf.line_ids == [33]
    assert missing["/etc/ld.so.preload"].noise
    assert missing["/etc/ld.so.preload"].noise_reason

    libs = {e.subject: e for e in _by_kind(evs, "library_opened")}
    assert "libc.so.6" in libs and not libs["libc.so.6"].noise

    end = _by_kind(evs, "execution_end")
    assert len(end) == 1 and end[0].detail["exit_code"] == 2
    # a própria execve da amostra não vira "programa executado"
    assert not _by_kind(evs, "program_executed")
    assert all(e.line_ids for e in evs)


def test_collect_relative_written_file_in_current_layout():
    evs = evidence.collect(
        _lines(
            f'1.0 openat(AT_FDCWD<{RUN}/work>, "output.txt", O_WRONLY|O_CREAT|O_TRUNC, 0666)'
            f" = 3<{RUN}/work/output.txt>",
            f'1.01 write(3<{RUN}/work/output.txt>, "ok", 2) = 2',
            f"1.02 close(3<{RUN}/work/output.txt>) = 0",
            f'1.1 openat(AT_FDCWD<{RUN}/work>, "{ENV}/a.conf", O_RDONLY) = 3<{ENV}/a.conf>',
            f'1.15 read(3<{ENV}/a.conf>, "x", 1024) = 1',
            "1.2 +++ exited with 0 +++",
        ),
        RUN,
        ENV,
    )
    assert [e.subject for e in _by_kind(evs, "file_written")] == ["<run>/work/output.txt"]
    assert [e.subject for e in _by_kind(evs, "file_read")] == ["<env>/a.conf"]


def test_collect_network_processes_and_system():
    evs = evidence.collect(
        _lines(
            "1.0 socket(AF_INET, SOCK_STREAM, IPPROTO_IP) = 3<socket:[1]>",
            '1.1 connect(3<socket:[1]>, {sa_family=AF_INET, sin_port=htons(80), sin_addr=inet_addr("192.0.2.1")}, 16)'
            " = -1 ENETUNREACH (Network is unreachable)",
            "1.2 clone(child_stack=NULL, flags=CLONE_CHILD_SETTID|SIGCHLD, child_tidptr=0x7f) = 4321",
            "1.3 setsid() = 4321",
            '1.4 uname({sysname="Linux", ...}) = 0',
            "1.5 +++ exited with 0 +++",
        ),
        RUN,
        ENV,
    )
    (c,) = _by_kind(evs, "connect_attempt")
    assert c.subject == "AF_INET 192.0.2.1:80" and c.detail["errno"] == "ENETUNREACH"
    assert len(_by_kind(evs, "process_spawned")) == 1
    assert len(_by_kind(evs, "session_created")) == 1
    assert [e.subject for e in _by_kind(evs, "system_query")] == ["uname"]


def test_library_search_failures_are_noise_when_found_later():
    evs = evidence.collect(
        _lines(
            '1.0 openat(AT_FDCWD</x>, "/opt/a/glibc-hwcaps/x86-64-v3/libfoo.so.1", O_RDONLY|O_CLOEXEC)'
            " = -1 ENOENT (No such file or directory)",
            '1.1 openat(AT_FDCWD</x>, "/opt/a/libfoo.so.1", O_RDONLY|O_CLOEXEC) = -1 ENOENT (No such'
            " file or directory)",
            '1.2 openat(AT_FDCWD</x>, "/usr/lib/libfoo.so.1", O_RDONLY|O_CLOEXEC) = 3</usr/lib/libfoo.so.1>',
            '1.3 openat(AT_FDCWD</x>, "/opt/libbar.so", O_RDONLY|O_CLOEXEC) = -1 ENOENT (No such file'
            " or directory)",
        ),
        RUN,
        ENV,
    )
    assert [e.subject for e in _by_kind(evs, "library_opened")] == ["libfoo.so.1"]
    (missing,) = _by_kind(evs, "library_missing")
    assert missing.subject == "libbar.so" and not missing.noise
    # nada de .so vira fato de sistema de arquivos
    assert not [e for e in evs if e.domain == "sistema_arquivos" and ".so" in e.subject]


# ---------- regra A1: sujeito e valor determinísticos ----------
def test_facts_never_carry_pid_fd_or_timestamp():
    evs = evidence.collect(
        _lines(
            "1.0 clone(child_stack=NULL, flags=SIGCHLD) = 4321",
            "1.1 clone(child_stack=NULL, flags=SIGCHLD) = 4322",
            '1.2 openat(AT_FDCWD</x>, "/etc/hostname", O_RDONLY) = 7</etc/hostname>',
            "1.3 +++ exited with 0 +++",
        ),
        RUN,
        ENV,
    )
    facts = [f for e in evs for f in evidence.facts_for(e)]
    text = " ".join(f"{f.subject} {f.attribute} {f.value}" for f in facts)
    for forbidden in ("4321", "4322", "100", "1.0", "1.2"):
        assert forbidden not in text.split(), (forbidden, text)
    spawned = [f for f in facts if f.attribute == "processos filhos criados"]
    assert [f.value for f in spawned] == ["2"]


def test_missing_file_facts_include_unknown_content():
    ev = Evidence(kind="file_missing", domain="sistema_arquivos", subject="<env>/a", line_ids=[1])
    facts = {(f.attribute, f.provenance, f.value) for f in evidence.facts_for(ev)}
    assert ("existência", "observado", "ausente") in facts
    assert ("conteúdo esperado", "desconhecido", None) in facts


def test_blocked_connection_is_attributed_to_environment():
    ev = Evidence(
        kind="connect_attempt",
        domain="servicos",
        subject="AF_INET 192.0.2.1:80",
        detail={"errno": "ENETUNREACH", "connected": False},
        line_ids=[1],
    )
    facts = {f.attribute: f for f in evidence.facts_for(ev)}
    assert "ambiente de análise" in facts["conexão"].value
    assert facts["resposta esperada"].provenance == "desconhecido"


def test_noise_list_is_explicit():
    assert noise.NOISE_VERSION
    assert noise.reason("/etc/ld.so.preload")
    assert noise.reason("/etc/ld.so.cache")
    assert noise.reason("/x/glibc-hwcaps/x86-64-v2/libc.so.6")
    assert noise.reason("/WS/env/config_check.conf") is None


# ---------- diagnóstico (componente 5, A3/B2) ----------
def test_diagnosis_never_claims_absence_of_behavior():
    missing = Evidence(kind="file_missing", domain="sistema_arquivos", subject="<env>/a.conf")
    locale = Evidence(kind="file_missing", domain="sistema_arquivos", subject="/usr/share/x")
    d = evidence.diagnose("completed", 2, None, [locale, missing], unparsed=0)
    assert "exit 2" in d and "<env>/a.conf" in d and "/usr/share/x" not in d

    t = evidence.diagnose("timeout", None, "SIGKILL", [], unparsed=3)
    assert "timeout" in t and "incompleto" in t and "3" in t

    e = evidence.diagnose("executor_error", None, None, [], unparsed=0)
    assert "ambiente de análise" in e
    for d in (t, e, evidence.diagnose("refused", None, None, [], 0)):
        assert "nenhum comportamento" not in d.lower()


# ---------- regressões da contestação do diff (code-reviewer, MVP-1) ----------
def test_truly_missing_library_is_not_noise_even_with_hwcaps_attempts():
    evs = evidence.collect(
        _lines(
            '1.0 openat(AT_FDCWD</x>, "/lib/x86_64-linux-gnu/glibc-hwcaps/x86-64-v3/libfoo.so.1",'
            " O_RDONLY|O_CLOEXEC) = -1 ENOENT (No such file or directory)",
            '1.1 openat(AT_FDCWD</x>, "/lib/x86_64-linux-gnu/libfoo.so.1", O_RDONLY|O_CLOEXEC)'
            " = -1 ENOENT (No such file or directory)",
            "1.2 +++ exited with 127 +++",
        ),
        RUN,
        ENV,
    )
    (missing,) = _by_kind(evs, "library_missing")
    assert not missing.noise
    d = evidence.diagnose("completed", 127, None, evs, 0)
    assert "biblioteca ausente: libfoo.so.1" in d


def test_written_then_read_keeps_both_accesses():
    evs = evidence.collect(
        _lines(
            f'1.0 openat(AT_FDCWD<{RUN}/work>, "f", O_WRONLY|O_CREAT, 0644) = 3<{RUN}/work/f>',
            f'1.01 write(3<{RUN}/work/f>, "x", 1) = 1',
            f"1.02 close(3<{RUN}/work/f>) = 0",
            f'1.1 openat(AT_FDCWD<{RUN}/work>, "f", O_RDONLY) = 3<{RUN}/work/f>',
            f'1.2 read(3<{RUN}/work/f>, "x", 4096) = 1',
        ),
        RUN,
        ENV,
    )
    facts = {f.attribute: f.value for e in evs for f in evidence.facts_for(e)}
    assert facts["acesso"] == "lido e escrito"


def test_strace_escapes_in_paths_are_decoded():
    evs = evidence.collect(
        _lines(
            f'1.0 openat(AT_FDCWD</x>, "{ENV}/caf\\303\\251.conf", O_RDONLY) = -1 ENOENT (No such'
            " file or directory)",
            f'1.1 openat(AT_FDCWD</x>, "{ENV}/a\\"b", O_RDONLY) = -1 ENOENT (No such file or'
            " directory)",
        ),
        RUN,
        ENV,
    )
    assert {e.subject for e in evs} == {"<env>/café.conf", '<env>/a"b'}


def test_open_close_is_not_io_and_reused_fd_has_a_new_path():
    evs = evidence.collect(
        _lines(
            '1.0 openat(AT_FDCWD, "/a", O_WRONLY) = 3',
            "1.1 close(3) = 0",
            '1.2 write(3, "x", 1) = 1',
            '1.3 openat(AT_FDCWD, "/b", O_RDWR) = 3',
            '1.4 read(3, "", 10) = 0',
            '1.5 write(3, "abc", 3) = 2',
        ),
        RUN,
        ENV,
    )
    assert not _by_kind(evs, "file_read")
    (write,) = _by_kind(evs, "file_written")
    assert (write.subject, write.line_ids, write.detail) == ("/b", [6], {"bytes_written": 2})
    assert _by_kind(evs, "io_empty")[0].line_ids == [5]


def test_same_fd_of_different_pids_and_annotated_paths():
    events = [
        (101, '1.0 open("/a", O_RDONLY) = 3'),
        (102, '1.1 open("/b", O_RDONLY) = 3'),
        (101, '1.2 read(3, "x", 1) = 1'),
        (102, '1.3 read(3, "y", 1) = 1'),
        (101, '1.4 read(3</c>, "z", 1) = 1'),
    ]
    evs = evidence.collect(
        [(i, parse_line(x, pid, i)) for i, (pid, x) in enumerate(events, 1)], RUN, ENV
    )
    assert [(e.subject, e.line_ids) for e in _by_kind(evs, "file_read")] == [
        ("/a", [3]),
        ("/b", [4]),
        ("/c", [5]),
    ]


def test_split_call_keeps_both_references_and_last_outcome_wins():
    evs = evidence.collect(
        _lines(
            '1.0 access("/x", F_OK) = -1 ENOENT (No such file or directory)',
            '1.1 access("/x", F_OK) = 0',
            '1.2 openat(AT_FDCWD, "/x", O_RDONLY <unfinished ...>',
            "1.3 <... openat resumed>) = -1 ENOENT (No such file or directory)",
        ),
        RUN,
        ENV,
    )
    assert evs[-1].kind == "file_missing"
    assert {3, 4}.issubset(evs[-1].line_ids)


def test_pending_connection_and_denied_library():
    evs = evidence.collect(
        _lines(
            '1.0 connect(3, {sa_family=AF_INET, sin_port=htons(80), sin_addr=inet_addr("192.0.2.1")}, 16) = -1 EINPROGRESS (Operation now in progress)',
            '1.1 access("/lib/libx.so", F_OK) = 0',
            '1.2 openat(AT_FDCWD, "/lib/libx.so", O_RDONLY) = -1 EACCES (Permission denied)',
            '1.3 openat(AT_FDCWD, "/x/liby.so", O_RDONLY) = -1 ENOENT (No such file or directory)',
            '1.4 openat(AT_FDCWD, "/lib/liby.so", O_RDONLY) = -1 EACCES (Permission denied)',
        ),
        RUN,
        ENV,
    )
    assert not _by_kind(evs, "library_missing") and not _by_kind(evs, "library_opened")
    assert len(_by_kind(evs, "library_error")) == 2
    assert evidence.facts_for(_by_kind(evs, "connect_attempt")[0])[0].value == "pendente"
