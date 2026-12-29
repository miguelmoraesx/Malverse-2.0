-- Schema do MalVerse 2.0, MVP-0. Versão controlada por PRAGMA user_version.
-- Evolução prevista para o MVP-1 sem migração destrutiva:
--   runs.model_version (ALTER TABLE ADD COLUMN, nula no MVP-0);
--   tabelas novas de evidências e de fatos do ambiente (somente acréscimo),
--   apontando para trace_lines.id, que é estável.

CREATE TABLE samples (
    id            TEXT PRIMARY KEY,           -- prefixo de 12 caracteres do SHA256
    sha256        TEXT NOT NULL UNIQUE,
    original_name TEXT NOT NULL,
    size          INTEGER NOT NULL,
    stored_path   TEXT NOT NULL,              -- cópia somente leitura; o original nunca é tocado
    created_at    TEXT NOT NULL
);

-- Só entra aqui o que a própria ferramenta compilou a partir de corpus/.
CREATE TABLE allowlist (
    sha256   TEXT PRIMARY KEY,
    source   TEXT NOT NULL,
    added_at TEXT NOT NULL
);

CREATE TABLE runs (
    id              INTEGER PRIMARY KEY,
    label           TEXT NOT NULL,            -- RUN-001, RUN-002... por amostra
    sample_id       TEXT NOT NULL REFERENCES samples(id),
    seq             INTEGER NOT NULL,
    status          TEXT NOT NULL CHECK (status IN
                        ('running', 'completed', 'timeout', 'executor_error', 'refused')),
    exit_code       INTEGER,                  -- do "+++ exited with N +++" do processo raiz
    term_signal     TEXT,                     -- do "+++ killed by SIG... +++" do processo raiz
    error           TEXT,
    root_pid        INTEGER,
    started_at      TEXT,
    ended_at        TEXT,
    duration_s      REAL,
    run_dir         TEXT,
    stdout_path     TEXT,
    stderr_path     TEXT,
    -- Proveniência da execução: suficiente para reproduzir e auditar a run.
    argv_json       TEXT,
    cwd             TEXT,
    env_json        TEXT,
    timeout_s       REAL,
    executed_sha256 TEXT,                     -- hash da cópia executada, conferido antes do exec
    executor        TEXT,
    tool_version    TEXT,
    strace_version  TEXT,
    kernel          TEXT,
    UNIQUE (sample_id, seq)
);

CREATE TABLE trace_lines (
    id             INTEGER PRIMARY KEY,
    run_id         INTEGER NOT NULL REFERENCES runs(id),
    trace_file     TEXT NOT NULL,
    line_no        INTEGER NOT NULL,
    pid            INTEGER NOT NULL,
    ts             REAL,
    kind           TEXT NOT NULL CHECK (kind IN
                       ('syscall', 'signal', 'exit', 'killed', 'unparsed')),
    name           TEXT,
    args_raw       TEXT,
    retval         TEXT,
    errno          TEXT,
    errno_desc     TEXT,
    unfinished     INTEGER NOT NULL DEFAULT 0,
    resumed        INTEGER NOT NULL DEFAULT 0,
    raw_line       TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    UNIQUE (run_id, trace_file, line_no)
);

CREATE INDEX trace_lines_run ON trace_lines (run_id, kind, name);
