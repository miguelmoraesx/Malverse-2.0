-- Schema v2 (MVP-1): evidências e modelo de ambiente. Migração só aditiva sobre a v1.
-- Fatos, versões, mudanças de ambiente e evidências são SOMENTE ACRÉSCIMO (Q6): triggers
-- abortam qualquer UPDATE ou DELETE.

ALTER TABLE runs ADD COLUMN model_version INTEGER;   -- versão em vigor quando a run começou
ALTER TABLE runs ADD COLUMN diagnosis TEXT;           -- diagnóstico determinístico da execução
ALTER TABLE runs ADD COLUMN collected_at TEXT;
ALTER TABLE runs ADD COLUMN env_before TEXT;          -- digest do manifesto de data/env/ antes
ALTER TABLE runs ADD COLUMN env_after TEXT;           -- ... e depois da run

CREATE TABLE evidence (
    id                INTEGER PRIMARY KEY,
    run_id            INTEGER NOT NULL REFERENCES runs(id),
    kind              TEXT NOT NULL,
    domain            TEXT NOT NULL,
    subject           TEXT NOT NULL,
    detail_json       TEXT NOT NULL,
    noise             INTEGER NOT NULL DEFAULT 0,
    noise_reason      TEXT,
    collector_version TEXT NOT NULL,
    noise_version     TEXT NOT NULL
);
CREATE INDEX evidence_run ON evidence (run_id);

-- Toda evidência aponta para as linhas do trace que a sustentam.
CREATE TABLE evidence_lines (
    evidence_id   INTEGER NOT NULL REFERENCES evidence(id),
    trace_line_id INTEGER NOT NULL REFERENCES trace_lines(id),
    PRIMARY KEY (evidence_id, trace_line_id)
);

-- Mudanças em data/env/. origin: interface (CLI/web), detectado (feita fora, p.ex. pelo shell,
-- vista no início de uma run), run (feita DURANTE uma run: atribuída à amostra, nunca ao
-- analista), baseline (primeiro estado visto, sem fato assumido).
CREATE TABLE env_changes (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL,
    action  TEXT NOT NULL CHECK (action IN ('created', 'modified', 'deleted')),
    sha256  TEXT,
    size    INTEGER,
    origin  TEXT NOT NULL CHECK (origin IN ('interface', 'detectado', 'run', 'baseline')),
    run_id  INTEGER REFERENCES runs(id),
    at      TEXT NOT NULL
);

-- Asserções de fatos. Chave do fato = (sample_id, domain, subject, attribute); a visão de uma
-- versão é a última asserção (maior id) de cada chave com id <= last_fact_id da versão.
CREATE TABLE facts (
    id            INTEGER PRIMARY KEY,
    sample_id     TEXT NOT NULL REFERENCES samples(id),
    domain        TEXT NOT NULL,
    subject       TEXT NOT NULL,
    attribute     TEXT NOT NULL,
    value         TEXT,                        -- NULL = desconhecido
    provenance    TEXT NOT NULL CHECK (provenance IN
                      ('observado', 'sugerido_simbolico', 'assumido', 'desconhecido')),
    noise         INTEGER NOT NULL DEFAULT 0,
    simulated     INTEGER NOT NULL DEFAULT 0,
    source_kind   TEXT NOT NULL CHECK (source_kind IN ('run', 'env_change', 'simulated')),
    run_id        INTEGER REFERENCES runs(id),
    evidence_id   INTEGER REFERENCES evidence(id),
    env_change_id INTEGER REFERENCES env_changes(id),
    note          TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX facts_key ON facts (sample_id, domain, subject, attribute, id);

CREATE TABLE model_versions (
    id                INTEGER PRIMARY KEY,
    sample_id         TEXT NOT NULL REFERENCES samples(id),
    version           INTEGER NOT NULL,
    cause_kind        TEXT NOT NULL CHECK (cause_kind IN
                          ('inicial', 'run', 'env_change', 'simulated')),
    cause             TEXT NOT NULL,
    run_id            INTEGER REFERENCES runs(id),
    last_fact_id      INTEGER NOT NULL,
    digest            TEXT NOT NULL,           -- da visão sem ruído: ruído não cria versão
    collector_version TEXT,
    noise_version     TEXT,
    created_at        TEXT NOT NULL,
    UNIQUE (sample_id, version)
);

-- Somente acréscimo.
CREATE TRIGGER evidence_no_update BEFORE UPDATE ON evidence
BEGIN SELECT RAISE(ABORT, 'evidence: tabela somente de acréscimo'); END;
CREATE TRIGGER evidence_no_delete BEFORE DELETE ON evidence
BEGIN SELECT RAISE(ABORT, 'evidence: tabela somente de acréscimo'); END;
CREATE TRIGGER evidence_lines_no_update BEFORE UPDATE ON evidence_lines
BEGIN SELECT RAISE(ABORT, 'evidence_lines: tabela somente de acréscimo'); END;
CREATE TRIGGER evidence_lines_no_delete BEFORE DELETE ON evidence_lines
BEGIN SELECT RAISE(ABORT, 'evidence_lines: tabela somente de acréscimo'); END;
CREATE TRIGGER env_changes_no_update BEFORE UPDATE ON env_changes
BEGIN SELECT RAISE(ABORT, 'env_changes: tabela somente de acréscimo'); END;
CREATE TRIGGER env_changes_no_delete BEFORE DELETE ON env_changes
BEGIN SELECT RAISE(ABORT, 'env_changes: tabela somente de acréscimo'); END;
CREATE TRIGGER facts_no_update BEFORE UPDATE ON facts
BEGIN SELECT RAISE(ABORT, 'facts: tabela somente de acréscimo'); END;
CREATE TRIGGER facts_no_delete BEFORE DELETE ON facts
BEGIN SELECT RAISE(ABORT, 'facts: tabela somente de acréscimo'); END;
CREATE TRIGGER model_versions_no_update BEFORE UPDATE ON model_versions
BEGIN SELECT RAISE(ABORT, 'model_versions: tabela somente de acréscimo'); END;
CREATE TRIGGER model_versions_no_delete BEFORE DELETE ON model_versions
BEGIN SELECT RAISE(ABORT, 'model_versions: tabela somente de acréscimo'); END;
