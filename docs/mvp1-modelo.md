# MVP-1: evidências e modelo de ambiente

> Este documento explica como o MVP-1 transforma uma execução em conhecimento. A base (amostras, runs, strace, SQLite) está em [`mvp0-arquitetura.md`](mvp0-arquitetura.md). As decisões e o porquê de cada uma estão em [`mvp.md`](mvp.md).

Veja também [Aprendizado entre execuções](aprendizado.md) para consultar o histórico dos fatos e comparar os traces.

## Em uma frase

Cada execução gera **evidências** ligadas às linhas do trace. As evidências geram **fatos** sobre o ambiente que o binário espera, e cada fato tem sua **proveniência**. Os fatos se acumulam numa sequência de **versões do modelo**: a v0 é vazia ("ainda não sabemos quase nada"), e uma nova versão só nasce quando aprendemos algo.

## Da linha do trace à versão do modelo

```mermaid
flowchart LR
    TL["trace_lines<br/>(MVP-0)"] -->|"coletor<br/>evidence.py"| EV["evidence<br/>+ evidence_lines"]
    EV -->|"facts_for()"| FA[("facts<br/>só acréscimo")]
    ENV["data/env/<br/>mudanças"] -->|"environment.py"| CH["env_changes"]
    CH -->|"assumido"| FA
    SIM["corpus/simulado/*.json"] -->|"malverse simulate"| FA
    FA -->|"visão mudou?"| MV["model_versions<br/>v0, v1, v2…"]
    EV -->|"diagnose()"| DG["runs.diagnosis"]

    classDef store fill:#eef,stroke:#557
    class FA,MV,CH,EV store
```

| Etapa | O que faz | Onde |
|---|---|---|
| Coletor | Lê as `trace_lines` de uma run e agrupa em evidências. Toda evidência guarda os ids das linhas que a sustentam | `evidence.py` |
| Fatos | Cada evidência vira 1 ou 2 fatos `observado`, e às vezes um `desconhecido` junto | `evidence.facts_for` |
| Ambiente | A preparação gera premissas. O manifesto posterior registra o estado observado com autoria verificada à parte | `environment.py`, `model.apply_env_change` |
| Simulado | Fatos `sugerido_simbolico` escritos à mão, no lugar do angr | `model.load_simulated` |
| Versão | Recalcula a visão. Se o conjunto de fatos (sem ruído) mudou, cria a versão N+1 | `model._maybe_version` |
| Diagnóstico | Uma frase determinística sobre a run. Nunca diz "nenhum comportamento" | `evidence.diagnose` |

## O que é um fato

Um fato é uma **asserção**: `(domínio, sujeito, atributo) = valor`, com uma proveniência.

```
sistema_arquivos  <env>/config_check.conf  existência = ausente      [observado, RUN-001, linha 33]
sistema_arquivos  <env>/config_check.conf  conteúdo esperado = ?     [desconhecido, RUN-001]
servicos          AF_INET 192.0.2.1:80     conexão = bloqueada pelo ambiente de análise (ENETUNREACH)  [observado]
processos         árvore de processos      processos filhos criados = 1                                [observado]
```

- **Domínios:** os ramos da árvore do README (bibliotecas, sistema de arquivos, processos, serviços e rede, propriedades do sistema).
- **Proveniência:** as 4 do README.

| Proveniência | Significa | Exemplo |
|---|---|---|
| `observado` | Visto na execução nativa. Aponta para linhas do trace | `config_check.conf` ausente (ENOENT) |
| `assumido` | Premissa: o ambiente foi preparado assim | o analista criou `config_check.conf` |
| `sugerido_simbolico` | O que a execução simbólica sugere. No MVP-1 é **simulado** | "se o `fopen` falhar, sai com 2" |
| `desconhecido` | Sabemos que existe, mas não o que é | o formato esperado do `.conf` |

**Regras que mantêm o modelo honesto:**
- **Só acréscimo:** a tabela `facts` só recebe INSERT. Triggers do banco abortam qualquer UPDATE ou DELETE. "Mudar" um fato é acrescentar uma asserção nova para a mesma chave.
- **A visão é a última asserção de cada chave.** Por isso o histórico nunca se perde.
- **Sujeitos determinísticos:** nunca levam pid, descritor de arquivo ou horário. Caminhos da run viram `<run>/…` e os do ambiente viram `<env>/…`. Assim, runs diferentes produzem as mesmas chaves e o modelo pode convergir.
- **O simulado não pode usar o vocabulário observado** (`existência`, `acesso`, `conexão`…). Um palpite nunca esconde uma observação.
- **Ruído do loader** (`ld.so.preload`, `ld.so.cache`, buscas de biblioteca…) é guardado e marcado por uma lista versionada (`noise.py`). Ele fica fora do cálculo da versão.

## Como as versões evoluem: o ciclo do Q5

```mermaid
sequenceDiagram
    actor A as Analista
    participant M as malverse
    participant B as config_check
    participant DB as modelo

    Note over DB: v0: vazio
    A->>M: run (RUN-001, com a v0)
    M->>B: executa
    B-->>M: ENOENT em <env>/config_check.conf, exit 2
    M->>DB: existência = ausente (observado)<br/>conteúdo esperado = ? (desconhecido)
    Note over DB: v1 (RUN-001)

    A->>M: env set config_check.conf
    M->>DB: existência = presente (assumido)<br/>conteúdo = fdd9e9… (assumido)
    Note over DB: v2 (ambiente)

    A->>M: run (RUN-002, com a v2)
    M->>B: executa
    B-->>M: lê o .conf, grava output.txt, exit 0
    M->>DB: existência = presente (observado)<br/>acesso = lido · output.txt escrito
    Note over DB: v3 (RUN-002)

    A->>M: run (RUN-003, com a v3)
    B-->>M: mesmo comportamento
    Note over DB: sem fatos novos:<br/>nenhuma versão (um dos sinais de parada)
```

Cada run registra a **versão com que rodou** (`runs.model_version`) e, quando for o caso, qual versão **gerou**. A v1 continua consultável depois da v3 (`malverse model <id> --version 1`).

## Quem mudou o ambiente?

O `data/env/` é sincronizado **antes e depois** de cada run. O que mudou é registrado em `env_changes` com a origem.

```mermaid
flowchart TD
    C{"quando a mudança<br/>foi vista?"}
    C -->|"primeira vez que o<br/>ambiente é lido"| BL["baseline<br/>(nenhum fato)"]
    C -->|"malverse env set /<br/>interface web"| IF["interface → assumido<br/>'preparado pelo analista'"]
    C -->|"antes da run, feita<br/>por fora (shell)"| DT["detectado → assumido<br/>'feita fora da ferramenta'"]
    C -->|"durante a run"| RN["run → estado observado<br/>autoria depende do trace"]

    classDef ok fill:#efe,stroke:#575
    classDef as fill:#fff4e6,stroke:#d9480f
    class RN ok
    class IF,DT as
```

Links simbólicos em `data/env/` são registrados com o hash do **texto do alvo** (`link:<sha256>`), nunca seguidos: nem o manifesto nem a interface leem o arquivo para onde apontam. Enquanto uma run está em andamento, nada é registrado como "detectado" e `env set/rm` são recusados.

O último caso da figura evita uma proveniência falsa. Se a amostra escreve em `data/env/`, isso **nunca** vira "preparado pelo analista".

Um fato `assumido` só entra no modelo das amostras que já citaram aquele caminho. Se o arquivo foi criado antes da primeira run, a run o observa direto, e o fato ganha a nota "preparado no ambiente antes da run".

## Diagnóstico da execução

Cada run ganha uma frase determinística (componente 5 do README):

| Situação | Diagnóstico |
|---|---|
| exit 0 | execução completa (exit 0) |
| exit ≠ 0 com arquivo ausente em `<env>/` | terminou com erro (exit 2); possível causa: arquivo esperado ausente no ambiente simulado: … |
| timeout | encerrada por timeout: o comportamento observado pode estar incompleto |
| rede bloqueada | N destino(s) de rede bloqueado(s) pelo ambiente de análise |
| linhas não interpretadas | N linha(s) do trace não interpretadas: cobertura parcial |
| `executor_error` | falha do ambiente de análise: nada se conclui sobre o binário (sem fatos) |
| `refused` | não executada: recusada pela política (sem fatos) |

## Como usar

```bash
uv run malverse run <id>                         # coleta automática ao final
uv run malverse show <id> RUN-001                # inclui diagnóstico e "rodou com vN; gerou vM"
uv run malverse model <id>                       # versão mais recente; "+" marca o que é novo
uv run malverse model <id> --version 1 --noise   # versão antiga, com ruído
uv run malverse env set config_check.conf --text "modo=teste"
uv run malverse env ls                           # arquivos e últimas mudanças, com a origem
uv run malverse simulate <id>                    # carrega corpus/simulado/<nome>.json
```

Na interface (`malverse serve`), cada amostra tem a visão **"Modelo do ambiente · vN"**:
- a linha do tempo das versões, em que dá para clicar em qualquer uma;
- os fatos agrupados por domínio, com selo de proveniência e o selo **SIMULADO**;
- as marcas **novo** e **mudou** (com o valor anterior riscado);
- a origem de cada fato (run e linhas do trace, mudança de ambiente ou simulado);
- os filtros "mostrar ruído" e "esconder simulados".

## Banco de dados (schema v2)

```mermaid
erDiagram
    runs ||--o{ evidence : "gera"
    evidence ||--o{ evidence_lines : "sustentada por"
    trace_lines ||--o{ evidence_lines : ""
    samples ||--o{ facts : "modelo de"
    evidence ||--o{ facts : "sustenta"
    env_changes ||--o{ facts : "sustenta"
    samples ||--o{ model_versions : "versões"
    runs {
        int model_version "versão em vigor no início"
        text diagnosis
        text env_before "digest de data/env antes"
        text env_after "e depois"
    }
    facts {
        text domain
        text subject
        text attribute
        text value "NULL = desconhecido"
        text provenance
        int noise
        int simulated
        text source_kind "run, env_change, simulated"
    }
    model_versions {
        int version
        text cause_kind "inicial, run, env_change, simulated"
        int last_fact_id "a visão da versão"
        text digest "da visão sem ruído"
    }
    env_changes {
        text name
        text action "created, modified, deleted"
        text origin "interface, detectado, run, baseline"
    }
```

Um banco do MVP-0 (schema v1) é migrado automaticamente, só com acréscimos. As runs antigas **não** são coletadas retroativamente, porque isso bagunçaria a ordem dos fatos. Para ter o modelo completo, recomece com um `data/` novo.

## O que ainda não existe

- **angr de verdade:** os fatos `sugerido_simbolico` são simulados (Q10).
- **Placeholders de bibliotecas:** o coletor já detecta `library_missing`, mas nenhum placeholder é gerado.
- **Ciclo automático:** quem muda o ambiente entre as runs ainda é o analista. "Sem fatos novos" é só um dos sinais de parada do README.
- **Rede além de `connect`** (`sendto`, DNS) e **variáveis de ambiente**: o strace não mostra o `getenv`.
