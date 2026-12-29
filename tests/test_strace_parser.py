"""A5: parser mínimo do strace, incluindo os casos chatos. Linha não parseável nunca some."""

from __future__ import annotations

from malverse.schemas import LineKind
from malverse.strace_parser import find_root_pid, parse_line


def p(raw, pid=100, n=1):
    return parse_line(raw, pid, n)


def test_successful_syscall_with_fd_path():
    raw = (
        '1735480000.123456 openat(AT_FDCWD, "/etc/ld.so.cache", O_RDONLY|O_CLOEXEC)'
        " = 3</etc/ld.so.cache>"
    )
    t = p(raw)
    assert t.kind is LineKind.SYSCALL
    assert t.ts == 1735480000.123456
    assert t.name == "openat"
    assert t.args_raw == 'AT_FDCWD, "/etc/ld.so.cache", O_RDONLY|O_CLOEXEC'
    assert t.retval == "3"
    assert t.errno is None
    assert t.raw_line == raw


def test_failed_syscall_enoent():
    t = p(
        '1735480000.2 openat(AT_FDCWD, "/tmp/x.conf", O_RDONLY) = -1 ENOENT'
        " (No such file or directory)"
    )
    assert t.name == "openat"
    assert t.retval == "-1"
    assert t.errno == "ENOENT"
    assert t.errno_desc == "No such file or directory"


def test_args_with_quotes_commas_and_equals():
    raw = r'1735480000.3 write(1, "a = b, \"c\" (d)\n", 16) = 16'
    t = p(raw)
    assert t.name == "write"
    assert t.args_raw == r'1, "a = b, \"c\" (d)\n", 16'
    assert t.retval == "16"


def test_hex_return_and_question_mark():
    assert p("1735480000.4 brk(NULL) = 0x55d0c0a4e000").retval == "0x55d0c0a4e000"
    t = p("1735480000.5 exit_group(2) = ?")
    assert t.name == "exit_group"
    assert t.retval == "?"


def test_unfinished_and_resumed():
    a = p("1735480000.6 wait4(-1,  <unfinished ...>")
    assert a.kind is LineKind.SYSCALL and a.name == "wait4" and a.unfinished
    b = p("1735480000.7 <... wait4 resumed>[{WIFEXITED(s) && WEXITSTATUS(s) == 0}], 0, NULL) = 101")
    assert b.kind is LineKind.SYSCALL and b.name == "wait4" and b.resumed
    assert b.retval == "101"


def test_signal_exit_and_killed():
    s = p("1735480000.8 --- SIGCHLD {si_signo=SIGCHLD, si_code=CLD_EXITED, si_pid=101} ---")
    assert s.kind is LineKind.SIGNAL and s.name == "SIGCHLD"
    e = p("1735480000.9 +++ exited with 2 +++")
    assert e.kind is LineKind.EXIT and e.retval == "2"
    k = p("1735480001.0 +++ killed by SIGKILL +++")
    assert k.kind is LineKind.KILLED and k.name == "SIGKILL"


def test_garbage_is_kept_as_unparsed():
    raw = "isto não é uma linha do strace"
    t = p(raw)
    assert t.kind is LineKind.UNPARSED
    assert t.raw_line == raw


def test_find_root_pid_ignores_children():
    lines = [
        p('1.0 execve("./bin", ["./bin"], 0x7ff /* 2 vars */) = 0', pid=100),
        p("1.1 clone(child_stack=NULL, flags=CLONE_CHILD_SETTID|SIGCHLD) = 101", pid=100),
        p("1.2 +++ exited with 0 +++", pid=101),
        p("1.3 +++ exited with 0 +++", pid=100),
    ]
    assert find_root_pid(lines) == 100


def test_real_strace_trace_parses_completely(tmp_path):
    """Trace real do strace 6.19: config_check sem configuração, caminhos locais trocados."""
    from pathlib import Path

    from malverse.strace_parser import parse_trace_file

    src = Path(__file__).parent / "fixtures" / "config_check.strace-6.19.trace"
    tmp = tmp_path / "trace.4242"
    tmp.write_text(src.read_text())
    lines = parse_trace_file(tmp)
    assert lines and all(t.pid == 4242 for t in lines)
    assert [t.raw_line for t in lines if t.kind is LineKind.UNPARSED] == []
    assert lines[0].name == "execve"
    missing = [
        t for t in lines if t.errno == "ENOENT" and "config_check.conf" in (t.args_raw or "")
    ]
    assert missing, "o openat do arquivo de configuração ausente deveria aparecer"
    assert lines[-1].kind is LineKind.EXIT and lines[-1].retval == "2"
