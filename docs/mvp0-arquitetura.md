# MVP-0: como a arquitetura e a pipeline funcionam

> Este documento explica o que o MVP-0 faz hoje, peça por peça. As decisões e o porquê de cada uma estão em [`mvp.md`](mvp.md); o plano completo de módulos, em [`modulos.md`](modulos.md).

## Em uma frase

O MVP-0 recebe um binário ELF **do nosso corpus sintético**, executa esse binário com o `strace` sem acesso à rede, e guarda no SQLite tudo o que aconteceu: a amostra, cada execução (RUN-001, RUN-002…) e cada linha do trace.

O MVP-0 não tem evidências estruturadas nem modelo de ambiente: isso é o MVP-1, explicado em [`mvp1-modelo.md`](mvp1-modelo.md). Também não há angr, LLM ou VM.

## Visão geral

```mermaid
flowchart LR
    SRC["corpus/*.c<br/>(código benigno)"] -->|"malverse corpus build"| BUILD["data/corpus/<br/>binários compilados"]
    BUILD -->|"hashes"| ALLOW[("lista permitida")]
    BUILD -->|"malverse submit"| SAMPLE["data/samples/&lt;sha256&gt;<br/>cópia somente leitura"]
    SAMPLE -->|"malverse run"| RUN["execução isolada<br/>unshare -Un + strace"]
    ALLOW -.->|"confere"| RUN
    RUN --> EVID["data/runs/&lt;id&gt;/RUN-NNN/<br/>traces, stdout, stderr"]
    EVID -->|"parser"| DB[("SQLite<br/>data/malverse.db")]
    DB -->|"malverse show"| OUT["status, exit code,<br/>syscalls, ENOENT"]

    classDef store fill:#eef,stroke:#557
    classDef step fill:#efe,stroke:#575
    class ALLOW,DB store
    class RUN step
```

São **quatro comandos**, cada um com uma responsabilidade:

| Comando | O que faz | Executa o binário? |
|---|---|---|
| `malverse corpus build` | Compila `corpus/*.c` e registra os hashes na lista permitida | Não |
| `malverse submit <arquivo>` | Registra a amostra: SHA256, metadados, cópia somente leitura | Não |
| `malverse run <id>` | Cria uma execução, aplica a política, roda com strace e grava o trace | **Sim**, só se a política permitir |
| `malverse show <id> [RUN-NNN]` | Mostra a amostra e suas execuções, ou os detalhes de uma execução | Não |

### Interface web

`malverse serve` abre a mesma pipeline no navegador, em `http://127.0.0.1:8765`. O módulo `web/server.py` chama as mesmas funções que a CLI (`corpus`, `samples`, `runs`), então nada muda na política nem no banco: as duas interfaces são só portas de entrada diferentes.

```mermaid
flowchart LR
    T["Terminal<br/>malverse run ..."] --> CLI["cli.py"]
    N["Navegador<br/>127.0.0.1:8765"] -->|"HTTP + token"| WEB["web/server.py"]
    CLI --> CORE["corpus · samples · runs"]
    WEB --> CORE
    CORE --> DB[("data/malverse.db")]
```

## Os módulos e quem chama quem

```mermaid
flowchart TB
    CLI["cli.py<br/>comandos e mensagens"]
    CFG["config.py<br/>pastas do workspace"]
    DBM["db.py + schema.sql<br/>conexão e schema"]
    SMP["samples.py<br/>registro e SHA256"]
    COR["corpus.py<br/>compilação e lista permitida"]
    RUNS["runs.py<br/>gerenciador de execuções"]
    EXE["executor.py<br/>LocalStraceExecutor"]
    PAR["strace_parser.py<br/>linhas do trace"]
    SCH["schemas.py<br/>tipos de dados"]

    CLI --> CFG
    CLI --> DBM
    CLI --> SMP
    CLI --> COR
    CLI --> RUNS
    RUNS --> SMP
    RUNS --> COR
    RUNS --> EXE
    RUNS --> PAR
    SMP & RUNS & PAR -.-> SCH
```

- **`runs.py`** é o coração: ele coordena a política, a execução e o registro.
- **`executor.py`** é o único lugar que sabe *como* executar. Ele fica atrás da interface `Executor`, e quando a VM existir ela entra no lugar dele sem mexer no resto.
- **`strace_parser.py`** não sabe nada de banco nem de execução: recebe texto e devolve linhas estruturadas.

## Passo a passo de uma execução (`malverse run`)

```mermaid
sequenceDiagram
    autonumber
    actor U as Você
    participant CLI as cli.py
    participant R as runs.py
    participant DB as SQLite
    participant E as executor.py
    participant K as Kernel
    participant P as strace_parser.py

    U->>CLI: malverse run fc6d613b193f
    CLI->>R: execute(sample_id)
    R->>DB: cria RUN-001 com status "running"
    R->>R: cria as pastas work/ e evidence/
    R->>R: copia a amostra e recalcula o SHA256 da cópia

    alt hash diferente do registrado ou fora da lista permitida
        R->>DB: status "refused" (nada é executado)
    else política aprovada
        R->>E: preflight(): unshare -Un true e strace -V
        alt isolamento ou strace quebrados
            R->>DB: status "executor_error" (nada é executado)
        else tudo certo
            E->>K: unshare -Un strace --kill-on-exit -f -ff ... sample
            Note over K: sem rede, ambiente mínimo,<br/>cwd = work/, timeout
            K-->>E: término (ou timeout, que mata a árvore inteira)
            E-->>R: ExecResult (comando, horários, timeout?)
            R->>P: lê evidence/trace.<pid>
            P-->>R: linhas estruturadas
            R->>DB: grava trace_lines e o status final
        end
    end
    R-->>CLI: Run
    CLI-->>U: RUN-001  completed  exit=2
```

### O que a política confere (antes de qualquer execução)

```mermaid
flowchart TD
    A["malverse run &lt;id&gt;"] --> B["cópia da amostra para a pasta da run"]
    B --> C{"SHA256 da cópia<br/>= SHA256 registrado?"}
    C -->|não| X1["REFUSED<br/>amostra adulterada"]
    C -->|sim| D{"hash está na<br/>lista permitida?"}
    D -->|não| X2["REFUSED<br/>fora do corpus"]
    D -->|sim| E{"unshare -Un e strace<br/>funcionam?"}
    E -->|não| X3["EXECUTOR_ERROR<br/>ambiente quebrado"]
    E -->|sim| F["executa com strace"]

    classDef bad fill:#fee,stroke:#a55
    classDef good fill:#efe,stroke:#575
    class X1,X2,X3 bad
    class F good
```

A lista permitida só contém o que o `corpus build` acabou de compilar a partir dos `.c` de `corpus/`. Não existe comando para liberar um binário qualquer. Por isso `/bin/ls`, ou uma amostra real, é sempre recusado.

### Como o status final é decidido

```mermaid
stateDiagram-v2
    [*] --> running: RUN-NNN criada
    running --> refused: política recusou
    running --> executor_error: pré-checagem falhou
    running --> executor_error: execve do binário falhou<br/>(noexec, formato, permissão)
    running --> executor_error: erro inesperado, Ctrl-C,<br/>SIGTERM ou SIGHUP
    running --> timeout: tempo esgotado<br/>(árvore inteira morta)
    running --> completed: o binário rodou e terminou
    refused --> [*]
    executor_error --> [*]
    timeout --> [*]
    completed --> [*]
```

A diferença entre `executor_error` e `completed` é central para a pesquisa (decisão D12): **falha do ambiente de análise não é comportamento do binário**. Se o `execve` falha, a run não "terminou com exit 1": ela nem começou.

O **código de saída** vem da linha `+++ exited with N +++` do processo raiz no trace, e não do retorno do strace.

## Como o isolamento funciona

```mermaid
flowchart TB
    subgraph HOST["Seu computador (mesmo usuário, mesmo sistema de arquivos)"]
        PY["malverse (Python)<br/>controla o timeout"]
        subgraph NS["namespace de rede próprio (unshare -Un): só 'lo', desligada"]
            ST["strace<br/>--kill-on-exit"]
            B1["sample (raiz)"]
            B2["filhos (fork, setsid...)"]
            ST -->|"ptrace"| B1
            B1 --> B2
            ST -.->|"ptrace"| B2
        end
        PY -->|"novo grupo de processos<br/>+ PDEATHSIG"| ST
    end
    NET(("Internet")) x--x NS
```

Quatro camadas garantem que **nada continue rodando** depois da execução:

| Situação | Quem mata a árvore |
|---|---|
| Tempo esgotado | O Python manda SIGKILL ao grupo do strace (`killpg`) |
| Filho que saiu do grupo com `setsid()` | O `--kill-on-exit` do strace: quando o strace morre, o kernel mata todos os processos traçados |
| Ctrl-C, SIGTERM ou SIGHUP no `malverse` | A CLI transforma o sinal em exceção, o executor mata a árvore e a run vira `executor_error` |
| SIGKILL no próprio `malverse` | `PR_SET_PDEATHSIG`: o kernel mata o strace quando o Python morre, e o `--kill-on-exit` leva o resto |

> **Importante:** isso **não é uma sandbox**. O `unshare -Un` corta só a rede IP. O binário roda com o seu usuário e enxerga os seus arquivos. Por isso só o nosso corpus benigno pode rodar, e nenhuma amostra real roda antes da VM. Detalhes no modelo de ameaça em [`mvp.md`](mvp.md).

## Onde cada coisa fica no disco

```
data/                                  ← fora do Git
├── malverse.db                        ← o banco SQLite
├── corpus/                            ← binários compilados pelo `corpus build`
│   ├── config_check
│   ├── net_probe
│   ├── fork_sleep
│   └── fork_setsid
├── env/                               ← "ambiente simulado", estável entre runs
│   └── config_check.conf              ← (você cria à mão entre RUN-001 e RUN-002)
├── samples/
│   └── fc6d613b…                      ← cópia somente leitura (nome = SHA256)
└── runs/
    └── fc6d613b193f/                  ← ID da amostra (12 primeiros caracteres do SHA256)
        ├── RUN-001/
        │   ├── sample                 ← a cópia que de fato rodou (hash conferido)
        │   ├── work/                  ← diretório de trabalho do binário (cwd)
        │   └── evidence/              ← as evidências, separadas do que o binário mexe
        │       ├── trace.1360727      ← um arquivo de trace por processo
        │       ├── stdout
        │       └── stderr
        └── RUN-002/ …
```

A separação entre `env/`, `work/` e `evidence/` é intencional:

- **`env/`** representa o ambiente que o binário procura. Ele **persiste entre runs**, e é por isso que criar `config_check.conf` muda o comportamento da RUN-002.
- **`work/`** é onde o binário trabalha. É novo a cada run.
- **`evidence/`** é o que o strace registra. O binário não roda dentro dessa pasta.

## O banco de dados

```mermaid
erDiagram
    samples ||--o{ runs : "tem"
    runs ||--o{ trace_lines : "contém"
    allowlist {
        text sha256 PK
        text source "corpus:config_check"
        text added_at
    }
    samples {
        text id PK "12 primeiros do sha256"
        text sha256 UK
        text original_name
        int size
        text stored_path
        text created_at
    }
    runs {
        int id PK
        text label "RUN-001"
        text sample_id FK
        int seq "UNIQUE com sample_id"
        text status "running, completed, timeout, executor_error, refused"
        int exit_code "do trace do processo raiz"
        text term_signal
        text error
        int root_pid
        text argv_json "comando exato"
        text env_json
        text executed_sha256 "hash da cópia que rodou"
        text strace_version
        text kernel
    }
    trace_lines {
        int id PK "identidade estável (MVP-1 aponta para cá)"
        int run_id FK
        text trace_file
        int line_no
        int pid
        real ts
        text kind "syscall, signal, exit, killed, unparsed"
        text name "openat, execve..."
        text args_raw
        text retval
        text errno "ENOENT..."
        text raw_line "texto original, sempre guardado"
        text parser_version
    }
```

A tabela `runs` tem mais colunas do que as do diagrama: horários, duração, caminhos, timeout e versões. São elas que permitem **reproduzir e auditar** qualquer execução.

Nenhuma linha do trace é descartada. O que o parser não entende fica como `unparsed`, com o texto bruto.

## Do trace bruto à linha no banco

O strace grava uma linha por evento. O parser transforma cada uma num registro:

```
1798517927.550399 openat(AT_FDCWD</…/work>, "/…/env/config_check.conf", O_RDONLY) = -1 ENOENT (No such file or directory)
└──── ts ───────┘ └ name ┘└──────────────────── args_raw ───────────────────────┘   └retval┘ └errno┘ └─── errno_desc ───┘
```

| Tipo de linha | Exemplo | `kind` |
|---|---|---|
| Syscall concluída | `openat(...) = 3` | `syscall` |
| Syscall com erro | `openat(...) = -1 ENOENT (...)` | `syscall` (com `errno`) |
| Syscall interrompida e retomada | `wait4(... <unfinished ...>` / `<... wait4 resumed>...` | `syscall` (`unfinished` / `resumed`) |
| Sinal recebido | `--- SIGCHLD {...} ---` | `signal` |
| Fim do processo | `+++ exited with 2 +++` | `exit` |
| Processo morto | `+++ killed by SIGKILL +++` | `killed` |
| Qualquer outra coisa | — | `unparsed` (nunca descartada) |

O **processo raiz** é descoberto pelo trace: é o único PID que não foi criado por `clone`, `fork` ou `vfork` de outro processo traçado.

## Exemplo completo: o binário "aprende" sobre o ambiente

Este é o roteiro de teste e também a semente do MVP-1.

```mermaid
sequenceDiagram
    actor U as Você
    participant M as malverse
    participant B as config_check
    participant FS as data/env/

    U->>M: run (RUN-001)
    M->>B: executa com strace
    B->>FS: openat("config_check.conf")
    FS-->>B: ENOENT (não existe)
    B-->>M: exit 2
    M-->>U: RUN-001 completed exit=2<br/>ENOENT: …/env/config_check.conf

    U->>FS: cria config_check.conf
    U->>M: run (RUN-002)
    M->>B: executa com strace
    B->>FS: openat("config_check.conf")
    FS-->>B: fd 3 (existe)
    B->>B: grava work/output.txt
    B-->>M: exit 0
    M-->>U: RUN-002 completed exit=0
```

Hoje é você quem lê o `ENOENT` da RUN-001 e cria o arquivo. No **MVP-1** isso vira dado:

- a RUN-001 gera o fato *"arquivo esperado, ausente (observado)"* no modelo de ambiente;
- a RUN-002 gera fatos novos e uma nova versão do modelo, guardada só por acréscimo.

## Como isso evolui

| Hoje (MVP-0) | Próximo passo |
|---|---|
| `trace_lines` com identidade estável | MVP-1: tabelas de evidências e de fatos do ambiente apontando para `trace_lines.id` |
| Você interpreta o `ENOENT` | MVP-1: o coletor de evidências transforma o trace em fatos com proveniência |
| `LocalStraceExecutor` no host | VM descartável atrás da mesma interface `Executor`, e só então amostras reais |
| Só o corpus sintético | Dataset (MalwareBazaar) depois da VM |
| Sem angr e sem LLM | Depois da leitura dos artigos, conforme [`modulos.md`](modulos.md) |
