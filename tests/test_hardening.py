"""Regressões dos achados da contestação do diff (code-reviewer, 29/12/2026)."""

from __future__ import annotations

import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import CORPUS_SRC, requires_isolation

from malverse import corpus, runs, samples
from malverse.executor import ExecResult
from malverse.schemas import RunStatus


# ---------- executor falso: controla o trace e o retorno do strace ----------
class FakeExecutor:
    name = "fake"

    def __init__(self, traces: dict[int, str], returncode: int = 0, raises=None):
        self.traces = traces
        self.returncode = returncode
        self.raises = raises

    def preflight(self) -> None:
        pass

    def strace_version(self) -> str:
        return "fake"

    def run(self, binary: Path, work_dir: Path, evidence_dir: Path, timeout_s: float):
        if self.raises is not None:
            raise self.raises
        for pid, text in self.traces.items():
            (evidence_dir / f"trace.{pid}").write_text(text)
        for name in ("stdout", "stderr"):
            (evidence_dir / name).write_text("")
        return ExecResult(
            argv=["fake"],
            env={},
            cwd=str(work_dir),
            started_at="t0",
            ended_at="t1",
            duration_s=0.0,
            timed_out=False,
            returncode=self.returncode,
            stdout_path=str(evidence_dir / "stdout"),
            stderr_path=str(evidence_dir / "stderr"),
        )


@pytest.fixture
def allowed_sample(conn, cfg, tmp_path):
    """Amostra qualquer, liberada direto no banco (só para testar a lógica de runs)."""
    f = tmp_path / "dummy"
    f.write_bytes(b"\x7fELF dummy")
    s = samples.register(conn, cfg, f)
    with conn:
        conn.execute(
            "INSERT INTO allowlist (sha256, source, added_at) VALUES (?, 'teste', 'agora')",
            (s.sha256,),
        )
    return s


EXEC_OK = '1.0 execve("./sample", ["./sample"], 0x7ffd /* 2 vars */) = 0\n'


# ---------- A2: execve que falha não é resultado do binário ----------
def test_failed_execve_is_executor_error(conn, cfg, allowed_sample):
    trace = (
        '1.0 execve("./sample", ["./sample"], 0x7ffd /* 2 vars */) = -1 ENOEXEC'
        " (Exec format error)\n1.1 +++ exited with 1 +++\n"
    )
    r = runs.execute(conn, cfg, allowed_sample.id, executor=FakeExecutor({500: trace}, 1))
    assert r.status is RunStatus.EXECUTOR_ERROR
    assert r.exit_code is None
    assert "ENOEXEC" in (r.error or "")


# ---------- M4a: o código de saída vem do trace, não do retorno do strace ----------
def test_exit_code_comes_from_trace_not_strace_returncode(conn, cfg, allowed_sample):
    trace = EXEC_OK + "1.1 exit_group(7) = ?\n1.2 +++ exited with 7 +++\n"
    r = runs.execute(conn, cfg, allowed_sample.id, executor=FakeExecutor({500: trace}, 0))
    assert r.status is RunStatus.COMPLETED
    assert r.exit_code == 7


# ---------- M1: nada fica preso em "running" ----------
def _statuses(conn):
    return [row[0] for row in conn.execute("SELECT status FROM runs")]


def test_missing_stored_copy_does_not_leave_run_running(conn, cfg, allowed_sample):
    stored = Path(allowed_sample.stored_path)
    os.chmod(stored, stat.S_IRUSR | stat.S_IWUSR)
    stored.unlink()
    r = runs.execute(conn, cfg, allowed_sample.id, executor=FakeExecutor({}))
    assert r.status is RunStatus.EXECUTOR_ERROR
    assert "running" not in _statuses(conn)


def test_interrupt_marks_run_and_propagates(conn, cfg, allowed_sample):
    with pytest.raises(KeyboardInterrupt):
        runs.execute(
            conn, cfg, allowed_sample.id, executor=FakeExecutor({}, raises=KeyboardInterrupt())
        )
    assert _statuses(conn) == ["executor_error"]


def test_leftover_run_dir_is_not_a_crash(conn, cfg, allowed_sample):
    (cfg.runs_dir / allowed_sample.id / "RUN-001").mkdir(parents=True)
    r = runs.execute(conn, cfg, allowed_sample.id, executor=FakeExecutor({500: EXEC_OK}))
    assert r.status is RunStatus.EXECUTOR_ERROR
    assert "running" not in _statuses(conn)


# ---------- M3: evidência separada da pasta de trabalho; só trace.<dígitos> ----------
def test_stray_trace_file_is_ignored(conn, cfg, allowed_sample):
    traces = {500: EXEC_OK + "1.1 +++ exited with 0 +++\n"}
    ex = FakeExecutor(traces)
    original_run = ex.run

    def run_and_plant(binary, work_dir, evidence_dir, timeout_s):
        res = original_run(binary, work_dir, evidence_dir, timeout_s)
        (evidence_dir / "trace.foo").write_text("forjado\n")
        return res

    ex.run = run_and_plant
    r = runs.execute(conn, cfg, allowed_sample.id, executor=ex)
    assert r.status is RunStatus.COMPLETED
    files = {row[0] for row in conn.execute("SELECT DISTINCT trace_file FROM trace_lines")}
    assert files == {"trace.500"}


# ---------- A1: a lista permitida só aceita o que acabou de ser compilado ----------
@requires_isolation
def test_stray_executable_in_build_dir_is_not_allowed(conn, cfg, canary):
    binary, marker = canary
    cfg.corpus_build_dir.mkdir(parents=True)
    shutil.copy(binary, cfg.corpus_build_dir / "intruso")
    built = corpus.build(conn, cfg, CORPUS_SRC)
    assert "intruso" not in built
    s = samples.register(conn, cfg, cfg.corpus_build_dir / "intruso")
    assert runs.execute(conn, cfg, s.id).status is RunStatus.REFUSED
    assert not marker.exists()


@requires_isolation
def test_overwritten_corpus_binary_is_recompiled(conn, cfg, canary):
    binary, _ = canary
    cfg.corpus_build_dir.mkdir(parents=True)
    fake = cfg.corpus_build_dir / "net_probe"
    shutil.copy(binary, fake)
    os.utime(fake, (time.time() + 3600, time.time() + 3600))  # mais novo que o .c
    built = corpus.build(conn, cfg, CORPUS_SRC)
    assert built["net_probe"] != samples.sha256_file(binary)
    assert not corpus.is_allowed(conn, samples.sha256_file(binary))


# ---------- M4b: a raiz do ambiente é estável entre runs (base do critério Q5) ----------
@requires_isolation
def test_env_root_persists_between_runs(conn, cfg, built_corpus):
    s = samples.register(conn, cfg, cfg.corpus_build_dir / "config_check")
    r1 = runs.execute(conn, cfg, s.id)
    assert r1.exit_code == 2
    (cfg.env_dir / "config_check.conf").write_text("modo=teste\n")
    r2 = runs.execute(conn, cfg, s.id)
    assert r2.status is RunStatus.COMPLETED and r2.exit_code == 0
    assert (Path(r2.run_dir) / "work" / "output.txt").exists()
    assert not (Path(r2.run_dir) / "evidence" / "output.txt").exists()


# ---------- M2: sinais no `malverse run` não deixam a árvore viva ----------
def _cli_env(ws):
    return {**os.environ, "MALVERSE_HOME": str(ws)}


def _cli(ws, *a):
    return subprocess.run(
        [sys.executable, "-m", "malverse.cli", *a], env=_cli_env(ws), capture_output=True, text=True
    )


def _start_long_run(ws):
    assert _cli(ws, "corpus", "build", "--source", str(CORPUS_SRC)).returncode == 0
    sid = _cli(ws, "submit", str(ws / "corpus" / "fork_setsid")).stdout.split()[0]
    p = subprocess.Popen(
        [sys.executable, "-m", "malverse.cli", "run", sid, "--timeout", "30"],
        env=_cli_env(ws),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    evidence = ws / "runs" / sid / "RUN-001" / "evidence"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and len(list(evidence.glob("trace.*"))) < 2:
        time.sleep(0.1)
    return sid, p, evidence


def _alive(pid: int) -> bool:
    try:
        return "State:\tZ" not in Path(f"/proc/{pid}/status").read_text()
    except (FileNotFoundError, ProcessLookupError):  # ESRCH: morreu entre o open e o read
        return False


def _describe(pids):
    """Estado, pai e comando de cada processo ainda vivo (para diagnosticar falhas)."""
    out = []
    for p in pids:
        try:
            st = Path(f"/proc/{p}/status").read_text()
            fields = dict(line.split(":\t", 1) for line in st.splitlines() if ":\t" in line)
            cmd = Path(f"/proc/{p}/cmdline").read_bytes().replace(b"\0", b" ").decode()[:80]
            out.append(f"{p} {fields.get('State')} ppid={fields.get('PPid')} {cmd}")
        except (FileNotFoundError, ProcessLookupError):
            out.append(f"{p} morto")
    return out


def _assert_tree_dies(evidence):
    pids = [int(f.name.split(".")[1]) for f in evidence.glob("trace.*")]
    try:
        assert len(pids) == 2
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and any(_alive(p) for p in pids):
            time.sleep(0.1)
        assert not any(_alive(p) for p in pids), f"processos vivos: {_describe(pids)}"
    finally:
        for pid in pids:  # se o teste falhar, não deixa órfãos no host
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


@requires_isolation
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_signal_kills_tree_and_closes_run(tmp_path, sig):
    ws = tmp_path / "ws"
    sid, p, evidence = _start_long_run(ws)
    p.send_signal(sig)
    p.wait(timeout=15)
    _assert_tree_dies(evidence)
    assert "running" not in _cli(ws, "show", sid).stdout


@requires_isolation
def test_sigkill_of_controller_still_kills_tree(tmp_path):
    """Sem chance de limpar: PR_SET_PDEATHSIG + --kill-on-exit precisam bastar."""
    ws = tmp_path / "ws"
    _, p, evidence = _start_long_run(ws)
    p.kill()
    p.wait(timeout=15)
    _assert_tree_dies(evidence)


# ---------- B2 e B3: erros comuns sem traceback; sobra de .tmp não trava o registro ----------
def test_submit_directory_fails_cleanly(tmp_path):
    env = {**os.environ, "MALVERSE_HOME": str(tmp_path / "ws")}
    r = subprocess.run(
        [sys.executable, "-m", "malverse.cli", "submit", str(tmp_path)],
        env=env,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 1
    assert "Traceback" not in r.stderr


def test_leftover_tmp_copy_does_not_block_register(conn, cfg, tmp_path):
    f = tmp_path / "a.elf"
    f.write_bytes(b"\x7fELF sobra")
    digest = samples.sha256_file(f)
    cfg.samples_dir.mkdir(parents=True)
    leftover = cfg.samples_dir / f".{digest}.sobra.tmp"
    leftover.write_bytes(b"pela metade")
    os.chmod(leftover, 0o440)
    assert samples.register(conn, cfg, f).sha256 == digest


# ---------- B7: o build substitui a lista do corpus, não acumula hashes antigos ----------
@requires_isolation
def test_build_replaces_old_corpus_entries(conn, cfg):
    with conn:
        conn.execute(
            "INSERT INTO allowlist (sha256, source, added_at) VALUES ('abcd', 'corpus:velho', 'x')"
        )
    built = corpus.build(conn, cfg, CORPUS_SRC)
    rows = {r[0] for r in conn.execute("SELECT sha256 FROM allowlist")}
    assert rows == set(built.values())
