"""Servidor HTTP local (somente 127.0.0.1) da interface web.

Só biblioteca padrão. A interface usa exatamente as mesmas funções da CLI: registrar uma amostra
não executa nada, e executar passa pela mesma política (lista permitida do corpus).

Proteções básicas, porque um navegador pode ser induzido a falar com o localhost:
- o servidor só escuta em 127.0.0.1 e confere o cabeçalho Host (contra DNS rebinding);
- toda rota /api/ exige o cabeçalho X-Malverse-Token, um segredo aleatório gerado a cada
  inicialização e embutido na página. Outro site não consegue ler a página para obter o token.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import sqlite3
import tempfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from malverse import corpus, db, environment, i18n, learning, model, runs, samples
from malverse.config import Config

MAX_UPLOAD = 64 * 1024 * 1024
MAX_ENV_FILE = 1024 * 1024
MAX_TEXT = 64 * 1024
MAX_LINES = 5000
_ENV_NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}$")
_UPLOAD_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/i18n.js": ("i18n.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _static(name: str) -> str:
    return resources.files("malverse.web").joinpath("static", name).read_text(encoding="utf-8")


def _read_text(path: str | None) -> str:
    if not path:
        return ""
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_TEXT + 1)
    except FileNotFoundError:
        return ""
    text = data[:MAX_TEXT].decode("utf-8", errors="replace")
    return text + ("\n… (truncated)" if len(data) > MAX_TEXT else "")


class Api:
    """As operações da interface. Cada método recebe uma conexão nova ao banco."""

    def __init__(self, config: Config, corpus_src: Path) -> None:
        self.config = config
        self.corpus_src = Path(corpus_src)
        self.simulated_src = self.corpus_src / "simulado"

    # ---------- leitura ----------
    def state(self, conn: sqlite3.Connection) -> dict:
        cfg = self.config
        registered = {r["sha256"]: r["id"] for r in conn.execute("SELECT id, sha256 FROM samples")}
        corpus_items = [
            {
                "name": r["source"].split(":", 1)[1],
                "sha256": r["sha256"],
                "sample_id": registered.get(r["sha256"]),
            }
            for r in conn.execute(
                "SELECT sha256, source FROM allowlist WHERE source LIKE 'corpus:%' ORDER BY source"
            )
        ]
        allowed = {c["sha256"] for c in corpus_items}
        sample_list = []
        for s in conn.execute("SELECT * FROM samples ORDER BY created_at DESC"):
            last = conn.execute(
                "SELECT label, status, exit_code FROM runs WHERE sample_id = ?"
                " ORDER BY seq DESC LIMIT 1",
                (s["id"],),
            ).fetchone()
            count = conn.execute(
                "SELECT COUNT(*) FROM runs WHERE sample_id = ?", (s["id"],)
            ).fetchone()[0]
            sample_list.append(
                {
                    "id": s["id"],
                    "sha256": s["sha256"],
                    "original_name": s["original_name"],
                    "size": s["size"],
                    "created_at": s["created_at"],
                    "allowed": s["sha256"] in allowed,
                    "runs": count,
                    "last": dict(last) if last else None,
                }
            )
        # Só leitura: sincronizar aqui poderia atribuir ao analista uma escrita da amostra (A2).
        env = [
            {"name": n, "size": (cfg.env_dir / n).lstat().st_size, "sha256": sha}
            for n, sha in environment.manifest(cfg).items()
        ]
        return {
            "workspace": str(cfg.workspace),
            "env_dir": str(cfg.env_dir),
            "timeout_s": cfg.timeout_s,
            "corpus": corpus_items,
            "samples": sample_list,
            "env": env,
            "env_changes": environment.changes(conn, limit=20),
        }

    def sample(self, conn: sqlite3.Connection, sample_id: str) -> dict:
        s = samples.get(conn, sample_id)
        rows = conn.execute(
            "SELECT r.label, r.seq, r.collected_at, r.status, r.exit_code, r.term_signal,"
            " r.error, r.started_at,"
            " r.duration_s, r.model_version, r.diagnosis, v.version AS produced_version"
            " FROM runs r LEFT JOIN model_versions v ON v.run_id = r.id AND v.cause_kind = 'run'"
            " WHERE r.sample_id = ? ORDER BY r.seq DESC",
            (s.id,),
        )
        return {
            "id": s.id,
            "sha256": s.sha256,
            "original_name": s.original_name,
            "size": s.size,
            "created_at": s.created_at,
            "allowed": corpus.is_allowed(conn, s.sha256),
            "simulated": samples.is_simulated(s.id),
            "runs": [dict(r) for r in rows],
            "model_version": model.current_version(conn, s.id),
        }

    def run_detail(self, conn: sqlite3.Connection, sample_id: str, label: str) -> dict:
        r = runs.get(conn, sample_id, label)
        row = dict(conn.execute("SELECT * FROM runs WHERE id = ?", (r.id,)).fetchone())
        lines = [
            dict(x)
            for x in conn.execute(
                "SELECT id, trace_file, line_no, pid, ts, kind, name, args_raw, retval,"
                " errno, errno_desc, raw_line"
                " FROM trace_lines WHERE run_id = ? ORDER BY ts, id LIMIT ?",
                (r.id, MAX_LINES + 1),
            )
        ]
        return {
            "run": row,
            "produced_version": model.produced_version(conn, r.id),
            "summary": runs.summary(conn, r.id),
            "metrics": learning.metrics(conn, sample_id, label),
            "stdout": _read_text(row["stdout_path"]),
            "stderr": _read_text(row["stderr_path"]),
            "lines": lines[:MAX_LINES],
            "truncated": len(lines) > MAX_LINES,
        }

    def model(self, conn: sqlite3.Connection, sample_id: str, query: dict) -> dict:
        s = samples.get(conn, sample_id)
        vs = model.versions(conn, s.id)
        version = int(query.get("version", [vs[-1]["version"]])[0])
        noise_on = query.get("noise", ["0"])[0] == "1"
        real = query.get("real", ["0"])[0] == "1"
        return {
            "sample_id": s.id,
            "versions": vs,
            "version": version,
            "latest": vs[-1]["version"],
            "facts": model.view(conn, s.id, version, include_noise=noise_on, real_only=real),
            "diff": model.diff(conn, s.id, version, include_noise=noise_on, real_only=real),
            "domains": model.DOMAIN_LABELS,
            "simulated_available": model.simulated_file(conn, s.id, self.simulated_src) is not None,
        }

    def simulate(self, conn: sqlite3.Connection, sample_id: str) -> dict:
        v = model.load_simulated(conn, self.config, sample_id, self.simulated_src)
        return {"version": v}

    # ---------- ações ----------
    def build_corpus(self, conn: sqlite3.Connection) -> dict:
        return {"built": corpus.build(conn, self.config, self.corpus_src)}

    def submit_corpus(self, conn: sqlite3.Connection, name: str) -> dict:
        path = self.config.corpus_build_dir / name
        if not _ENV_NAME.match(name) or not path.is_file():
            raise ApiError(HTTPStatus.NOT_FOUND, f"corpus binary not found: {name}")
        return self.sample(conn, samples.register(conn, self.config, path).id)

    def upload(self, conn: sqlite3.Connection, filename: str, data: bytes) -> dict:
        name = Path(unquote(filename or "")).name
        if not _UPLOAD_NAME.match(name):
            name = "upload.bin"
        self.config.workspace.mkdir(parents=True, exist_ok=True)
        tmp_dir = Path(tempfile.mkdtemp(dir=self.config.workspace, prefix=".upload-"))
        try:
            path = tmp_dir / name
            path.write_bytes(data)
            s = samples.register(conn, self.config, path)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        return self.sample(conn, s.id)

    def run(self, conn: sqlite3.Connection, sample_id: str, body: dict) -> dict:
        timeout = body.get("timeout")
        if timeout is not None:
            timeout = float(timeout)
            if not 0.1 <= timeout <= 600:
                raise ApiError(HTTPStatus.BAD_REQUEST, "timeout must be between 0.1 and 600 s")
        if samples.is_simulated(sample_id):
            raise ApiError(HTTPStatus.BAD_REQUEST, "simulated scenario has no executable")
        try:
            r = runs.execute(conn, self.config, sample_id, timeout_s=timeout)
        except RuntimeError as e:
            raise ApiError(HTTPStatus.CONFLICT, str(e)) from e
        return {
            "label": r.label,
            "status": r.status.value,
            "exit_code": r.exit_code,
            "term_signal": r.term_signal,
            "error": r.error,
        }

    @staticmethod
    def _env_name(name: str) -> str:
        name = unquote(name)
        if not _ENV_NAME.match(name):
            raise ApiError(HTTPStatus.BAD_REQUEST, f"invalid file name: {name!r}")
        return name

    def env_get(self, name: str) -> dict:
        name = self._env_name(name)
        try:
            return {"name": name, "content": environment.read(self.config, name)}
        except FileNotFoundError as e:
            raise ApiError(HTTPStatus.NOT_FOUND, str(e)) from e
        except ValueError as e:
            raise ApiError(HTTPStatus.BAD_REQUEST, str(e)) from e

    def env_put(self, conn: sqlite3.Connection, name: str, data: bytes) -> dict:
        name = self._env_name(name)
        if len(data) > MAX_ENV_FILE:
            raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "file too large")
        try:
            return environment.put(conn, self.config, name, data)
        except RuntimeError as e:
            raise ApiError(HTTPStatus.CONFLICT, str(e)) from e

    def env_delete(self, conn: sqlite3.Connection, name: str) -> dict:
        try:
            return environment.delete(conn, self.config, self._env_name(name))
        except RuntimeError as e:
            raise ApiError(HTTPStatus.CONFLICT, str(e)) from e


def _route(api: Api, conn, method: str, parts: list[str], body: bytes, headers, query) -> tuple:
    """Devolve (status, objeto). parts = caminho sem o prefixo /api, dividido por '/'."""
    match method, parts:
        case "GET", ["state"]:
            return HTTPStatus.OK, api.state(conn)
        case "POST", ["corpus", "build"]:
            return HTTPStatus.OK, api.build_corpus(conn)
        case "POST", ["corpus", name, "submit"]:
            return HTTPStatus.CREATED, api.submit_corpus(conn, name)
        case "POST", ["samples"]:
            if not body:
                raise ApiError(HTTPStatus.BAD_REQUEST, "empty file")
            return HTTPStatus.CREATED, api.upload(conn, headers.get("X-Filename", ""), body)
        case "GET", ["samples", sid]:
            return HTTPStatus.OK, api.sample(conn, sid)
        case "POST", ["samples", sid, "runs"]:
            payload = json.loads(body or b"{}")
            return HTTPStatus.OK, api.run(conn, sid, payload if isinstance(payload, dict) else {})
        case "GET", ["samples", sid, "compare", first, second]:
            return HTTPStatus.OK, learning.compare(
                conn, sid, first, second, query.get("noise") == ["1"]
            )
        case "GET", ["samples", sid, "history"]:
            return HTTPStatus.OK, learning.history(
                conn,
                sid,
                query.get("subject", [None])[0],
                query.get("attribute", [None])[0],
                query.get("domain", [None])[0],
            )
        case "GET", ["samples", sid, "model"]:
            return HTTPStatus.OK, api.model(conn, sid, query)
        case "POST", ["samples", sid, "simulate"]:
            return HTTPStatus.OK, api.simulate(conn, sid)
        case "GET", ["samples", sid, "runs", label]:
            return HTTPStatus.OK, api.run_detail(conn, sid, label)
        case "GET", ["env", name]:
            return HTTPStatus.OK, api.env_get(name)
        case "PUT", ["env", name]:
            return HTTPStatus.OK, api.env_put(conn, name, body)
        case "DELETE", ["env", name]:
            return HTTPStatus.OK, api.env_delete(conn, name)
    raise ApiError(HTTPStatus.NOT_FOUND, "route not found")


class MalverseServer(ThreadingHTTPServer):
    daemon_threads = True
    token: str


def make_server(
    config: Config, corpus_src: Path, host: str = "127.0.0.1", port: int = 8765
) -> MalverseServer:
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("the interface can only listen on 127.0.0.1")
    api = Api(config, corpus_src)
    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        server_version = "malverse"
        sys_version = ""

        def log_message(self, fmt, *args):  # silencioso: a interface mostra o que importa
            pass

        def _send(self, status: int, data: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:",
            )
            self.end_headers()
            self.wfile.write(data)

        def _json(self, status: int, obj) -> None:
            lang = "pt" if self.headers.get("X-Malverse-Lang", "en").lower() == "pt" else "en"
            obj = i18n.localize(obj, lang)
            self._send(status, json.dumps(obj).encode(), "application/json; charset=utf-8")

        def _host_ok(self) -> bool:
            port_now = self.server.server_address[1]
            return self.headers.get("Host", "") in {
                f"127.0.0.1:{port_now}",
                f"localhost:{port_now}",
            }

        def _handle(self, method: str) -> None:
            if not self._host_ok():
                return self._json(HTTPStatus.FORBIDDEN, {"error": "host not allowed"})
            url = urlparse(self.path)
            path = url.path
            if method == "GET" and path in _STATIC:
                name, ctype = _STATIC[path]
                text = _static(name)
                if name == "index.html":
                    text = text.replace("__MALVERSE_TOKEN__", token)
                return self._send(HTTPStatus.OK, text.encode(), ctype)
            if not path.startswith("/api/"):
                return self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            if not secrets.compare_digest(self.headers.get("X-Malverse-Token", ""), token):
                return self._json(HTTPStatus.FORBIDDEN, {"error": "missing or invalid token"})

            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_UPLOAD:
                return self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "too large"})
            body = self.rfile.read(length) if length else b""
            parts = [p for p in path[len("/api/") :].split("/") if p]
            try:
                conn = db.connect(config)
            except RuntimeError as e:
                return self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(e)})
            try:
                query = parse_qs(url.query)
                status, obj = _route(api, conn, method, parts, body, self.headers, query)
                self._json(status, obj)
            except ApiError as e:
                self._json(e.status, {"error": str(e)})
            except LookupError as e:
                self._json(HTTPStatus.NOT_FOUND, {"error": str(e)})
            except (ValueError, json.JSONDecodeError) as e:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(e)})
            except (RuntimeError, OSError, sqlite3.Error) as e:
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(e)})
            finally:
                conn.close()

        def do_GET(self):  # noqa: N802
            self._handle("GET")

        def do_POST(self):  # noqa: N802
            self._handle("POST")

        def do_PUT(self):  # noqa: N802
            self._handle("PUT")

        def do_DELETE(self):  # noqa: N802
            self._handle("DELETE")

    srv = MalverseServer((host, port), Handler)
    srv.token = token
    return srv
