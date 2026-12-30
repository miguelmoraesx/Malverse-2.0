# Guia do MVP do MalVerse 2.0

> Como o MVP atual funciona, como instalar, como rodar e como interpretar o resultado.
> Detalhes de arquitetura com diagramas: [`mvp0-arquitetura.md`](mvp0-arquitetura.md) (execução) e [`mvp1-modelo.md`](mvp1-modelo.md) (evidências e modelo).
> Decisões e revisões: [`mvp.md`](mvp.md). Plano completo de módulos: [`modulos.md`](modulos.md).

Veja também o [guia de aprendizado entre execuções](aprendizado.md), com o experimento offline, métricas, histórico, contradições e comparação.

## Sumário

1. [A ideia em uma frase](#1-a-ideia-em-uma-frase)
2. [O que o MVP faz e o que não faz](#2-o-que-o-mvp-faz-e-o-que-não-faz)
3. [Requisitos e dependências](#3-requisitos-e-dependências)
4. [Instalação](#4-instalação)
5. [Primeiros passos: o ciclo completo](#5-primeiros-passos-o-ciclo-completo)
6. [Como funciona, passo a passo](#6-como-funciona-passo-a-passo)
7. [Conceitos: evidência, fato, proveniência e versão](#7-conceitos-evidência-fato-proveniência-e-versão)
8. [Referência dos comandos](#8-referência-dos-comandos)
9. [Interface web](#9-interface-web)
10. [O corpus sintético](#10-o-corpus-sintético)
11. [Onde ficam os dados](#11-onde-ficam-os-dados)
12. [Módulos do código](#12-módulos-do-código)
13. [Regras que mantêm o modelo honesto](#13-regras-que-mantêm-o-modelo-honesto)
14. [Segurança e modelo de ameaça](#14-segurança-e-modelo-de-ameaça)
15. [Testes](#15-testes)
16. [Solução de problemas](#16-solução-de-problemas)
17. [Limites conhecidos e próximos passos](#17-limites-conhecidos-e-próximos-passos)

---

## 1. A ideia em uma frase

Pegamos um binário, rodamos ele num ambiente controlado, observamos tudo o que ele faz e transformamos isso em **conhecimento organizado** sobre o ambiente que ele espera encontrar. A cada execução, esse conhecimento cresce.

A inspiração é a ideia de que **no começo não sabemos quase nada sobre o binário** e vamos aprendendo run a run.

```
compilar corpus → registrar amostra → executar → coletar evidências → atualizar o modelo
                                          ↑                                   │
                                          └──── você muda o ambiente ←────────┘
```

## 2. O que o MVP faz e o que não faz

| Faz | Ainda não faz |
|---|---|
| Registra binários ELF (SHA256, cópia somente leitura) | Rodar amostras reais: **não é sandbox**, só roda o corpus benigno |
| Executa com `strace`, sem rede, com timeout, e mata toda a árvore de processos no final | Análise estática (LIEF, `readelf`) |
| Guarda execuções e cada linha do trace no SQLite | Execução simbólica com angr: as sugestões simbólicas são **simuladas** |
| Transforma o trace em evidências ligadas às linhas de origem | Bibliotecas placeholder (o coletor já detecta biblioteca ausente) |
| Mantém um modelo de ambiente com fatos, proveniência e versões | Ciclo automático: quem muda o ambiente entre runs é o analista |
| Registra mudanças do ambiente e a evidência de escrita quando disponível | LLM |
| Diagnóstico determinístico de cada execução | VM descartável |
| CLI e interface web local, sobre o mesmo banco | |

O MVP foi feito em duas etapas:
- **MVP-0:** ELF → strace → SQLite.
- **MVP-1:** evidências, modelo de ambiente, proveniência e versões.

## 3. Requisitos e dependências

### Sistema operacional

Linux x86_64. O MVP foi testado no Ubuntu com kernel 7.0.

### Ferramentas do sistema

| Ferramenta | Para quê | Versão testada | Observação |
|---|---|---|---|
| `strace` | Registra as syscalls do binário | 6.19 | Precisa da opção `--kill-on-exit` |
| `unshare` (util-linux) | Corta a rede da execução (`unshare -Un`) | 2.41.3 | O kernel precisa permitir *user namespaces* sem privilégio (teste: `unshare -Un true`) |
| `cc` (gcc ou clang) | Compila o corpus sintético | gcc 15.2 | |
| `make` | Roda o `corpus/Makefile` | GNU Make 4.4 | |
| Python | Roda o MalVerse | 3.14 (mínimo 3.12) | |
| `uv` | Gerencia o ambiente Python e as dependências | 0.14 | |
| Navegador | Só para a interface web | qualquer navegador recente | |

### Dependências Python

- **Em tempo de execução: nenhuma.** O MalVerse usa só a biblioteca padrão: `sqlite3`, `http.server`, `subprocess`, `ctypes`, `hashlib` e `argparse`.
- **De desenvolvimento** (grupo `dev` no `pyproject.toml`, instaladas pelo `uv sync`):
  - `pytest` ≥ 8, para os testes;
  - `ruff` ≥ 0.6, para lint e formatação.

A interface web também não tem dependências: é HTML, CSS e JavaScript puros, sem build e sem framework.

## 4. Instalação

```bash
# 1. Ferramentas do sistema (Ubuntu/Debian)
sudo apt install strace util-linux build-essential python3

# 2. uv (escolha uma forma)
pipx install uv
# ou: curl -LsSf https://astral.sh/uv/install.sh | sh

# 3. Projeto
git clone git@github.com:miguelmoraesx/Malverse-2.0.git
cd Malverse-2.0
uv sync                      # cria .venv e instala pytest e ruff

# 4. Conferir o isolamento
unshare -Un true && echo "isolamento de rede OK"
```

Se o passo 4 falhar, as execuções terminam como `executor_error` (ver [Solução de problemas](#16-solução-de-problemas)).

## 5. Primeiros passos: o ciclo completo

Rode da raiz do repositório. Os dados vão para `./data/`, que fica fora do Git.

```bash
uv run malverse corpus build                                   # compila o corpus e libera os hashes
ID=$(uv run malverse submit data/corpus/config_check | cut -d' ' -f1)

uv run malverse run $ID                                        # RUN-001  completed  exit=2
uv run malverse show $ID RUN-001                               # diagnóstico, ENOENT, "rodou com a v0; gerou a v1"
uv run malverse model $ID                                      # v1: config_check.conf ausente (observado)

uv run malverse env set config_check.conf --text "mode=test"   # v2: present (assumido)
uv run malverse run $ID                                        # RUN-002  completed  exit=0  → v3
uv run malverse run $ID                                        # RUN-003: sem fatos novos
uv run malverse model $ID --version 1                          # a v1 continua consultável

uv run malverse simulate $ID                                   # v4: fatos SIMULADOS do "angr"
uv run malverse serve                                          # tudo isso no navegador
```

O que esse exemplo mostra:

| Passo | O que acontece | Modelo |
|---|---|---|
| — | Nada executado ainda | **v0**: vazio |
| RUN-001 | O `config_check` procura `config_check.conf`, não acha e sai com 2 | **v1**: arquivo *ausente* (observado); conteúdo esperado *desconhecido* |
| `env set` | Você cria o arquivo | **v2**: arquivo *presente* (assumido) |
| RUN-002 | O binário lê o arquivo, grava `output.txt` e sai com 0 | **v3**: *presente* e *lido* (observado); `output.txt` *escrito* |
| RUN-003 | Mesmo comportamento | Nenhuma versão nova: um dos sinais de parada |

O binário mostrou um comportamento que estava **escondido** (gravar `output.txt`) só porque o ambiente mudou. É exatamente o que a pesquisa quer automatizar.

## 6. Como funciona, passo a passo

### 6.1 Compilar o corpus: `malverse corpus build`

- Compila `corpus/*.c` com o `corpus/Makefile` numa pasta temporária e move os binários para `data/corpus/`.
- O hash de cada binário vai para a **lista permitida** (`allowlist`), que é substituída a cada build. Só o que está nela pode executar.
- O caminho do ambiente simulado (`data/env/`) é embutido na compilação (`ENV_ROOT`). Assim, os programas procuram os arquivos sempre no mesmo lugar, entre runs diferentes.

### 6.2 Registrar a amostra: `malverse submit`

- Calcula o SHA256. O ID da amostra são os 12 primeiros caracteres dele.
- Guarda uma cópia somente leitura em `data/samples/<sha256>`.
- **Não executa nada.** Registrar a mesma amostra de novo não cria duplicata.

### 6.3 Executar: `malverse run`

Para cada execução nasce uma run (RUN-001, RUN-002…). A ordem:

1. **Pasta da run:** `sample` (a cópia que vai rodar), `work/` (diretório de trabalho do binário) e `evidence/` (trace, stdout, stderr).
2. **Política:** recalcula o hash **da cópia que vai rodar**. Se ele não bater com o registrado (amostra adulterada) ou não estiver na lista permitida, a run vira `refused` e nada roda.
3. **Ambiente antes:** sincroniza `data/env/`. O que mudou por fora (pelo shell, por exemplo) vira fato *assumido*. A run registra com qual **versão do modelo** vai rodar.
4. **Pré-checagem:** testa `unshare -Un` e `strace`. Se algo falhar, a run vira `executor_error` e nada roda.
5. **Execução:** roda o comando abaixo, com ambiente mínimo (`PATH` e `LANG`), sem stdin e com timeout (30 s por padrão):
   ```
   unshare -Un strace --kill-on-exit -f -ff -ttt -y -s 256 -o evidence/trace sample
   ```
6. **Fim garantido:** a árvore de processos inteira morre em qualquer saída:
   - **timeout:** `killpg` no grupo de processos;
   - **filhos que fizeram `setsid`:** o `--kill-on-exit` do strace;
   - **Ctrl-C, SIGTERM ou SIGHUP:** a CLI converte o sinal e o executor mata a árvore;
   - **SIGKILL no próprio MalVerse:** o `PR_SET_PDEATHSIG` faz o kernel matar o strace.
7. **Ambiente depois:** sincroniza `data/env/` de novo. Mudanças nesse intervalo conservam a origem `run`. A confirmação de escrita pela amostra depende do trace.
8. **Trace:** cada arquivo `trace.<pid>` é interpretado linha a linha e gravado em `trace_lines`. Linhas que o parser não entende ficam como `unparsed`, com o texto bruto.
9. **Status:** o código de saída e o sinal vêm do trace do processo raiz, não do retorno do strace. Se o próprio `execve` do binário falhou, a falha é do ambiente (`executor_error`), não do binário.

| Status | Significa |
|---|---|
| `completed` | O binário rodou e terminou (com qualquer código de saída) |
| `timeout` | O tempo acabou e a árvore inteira foi morta |
| `executor_error` | Falha do ambiente de análise: nada se conclui sobre o binário |
| `refused` | A política recusou: nada rodou |

### 6.4 Coletar evidências (automático, no fim da run)

O coletor (`evidence.py`) lê as `trace_lines` e agrupa em evidências. Cada evidência guarda os ids das linhas do trace que a sustentam.

| Evidência | Vem de |
|---|---|
| `file_missing`, `file_opened`, `file_present`, `file_error` | `open*`, `stat*`, `access*`, `readlink*` |
| `file_read`, `file_written`, `io_empty`, `io_error` | leitura ou escrita, com resultado e referência ao descritor |
| `library_opened`, `library_present`, `library_error`, `library_missing` | aberturas e consultas a arquivos `*.so` |
| `process_spawned`, `thread_spawned`, `session_created`, `program_executed` | `clone`, `fork`, `setsid`, `execve` |
| `connect_attempt` | `connect` (endereço, porta, resultado) |
| `system_query` | `uname`, `sysinfo` |
| `execution_end` | `exited with N` ou `killed by SIG…` do processo raiz |

A run também ganha um **diagnóstico** de uma linha, por exemplo:
- "terminated with an error (exit 2); possible cause: expected file missing from the simulated environment: `<env>/config_check.conf`";
- "stopped by timeout: the observed behavior may be incomplete".

(A CLI e o núcleo falam inglês; na interface web em português, o servidor traduz esses textos.)

### 6.5 Atualizar o modelo de ambiente

Cada evidência vira fatos. Se o conjunto de fatos mudou, nasce uma nova versão (seção 7).

## 7. Conceitos: evidência, fato, proveniência e versão

**Evidência:** um registro do que foi visto numa run, sempre ligado às linhas do trace. Exemplo: "procurou `<env>/config_check.conf` e recebeu ENOENT (linha 33)".

**Fato:** uma afirmação sobre o ambiente que o binário espera, no formato `(domínio, sujeito, atributo) = valor`:

```
filesystem  <env>/config_check.conf  existence = absent                       [observado]
filesystem  <env>/config_check.conf  expected content = ?                     [desconhecido]
services    AF_INET 192.0.2.1:80     connection = blocked by the analysis environment (ENETUNREACH) [observado]
processes   process tree             child processes created = 1              [observado]
```

**Domínios:** bibliotecas, sistema de arquivos, processos, serviços e rede, propriedades do sistema. São os ramos da árvore do modelo de ambiente do README.

**Proveniência:** de onde veio cada fato.

| Proveniência | Quer dizer | Exemplo |
|---|---|---|
| **observado** | O strace viu; aponta para linhas do trace | `config_check.conf` ausente |
| **assumido** | O ambiente foi preparado assim | Você criou `config_check.conf` |
| **sugerido (simbólico)** | O que a execução simbólica sugere. No MVP, **simulado** | "Se o `fopen` falhar, sai com 2" |
| **desconhecido** | Sabemos que existe, mas não o que é | O formato esperado do `.conf` |

**Versão do modelo:**
- A **v0** é vazia.
- Depois de cada evento (run coletada, mudança no ambiente, fatos simulados carregados), o modelo recalcula o conjunto de fatos. Se ele mudou, nasce a versão seguinte; se não mudou, nenhuma versão nasce.
- Cada run registra a versão **com que rodou** e, quando for o caso, qual versão **gerou**.
- As versões antigas continuam consultáveis.

**Caminhos normalizados:** a pasta da run vira `<run>/` e a do ambiente vira `<env>/`. Assim, `<run>/work/output.txt` da RUN-002 e o da RUN-003 são o mesmo fato.

**Ruído:** o loader e a libc fazem sempre as mesmas coisas, como procurar `/etc/ld.so.preload` e ler `/etc/ld.so.cache`.
- Isso continua sendo evidência, mas fica marcado como ruído por uma lista versionada (`noise.py`).
- O ruído fica escondido por padrão e não conta para criar versões.

## 8. Referência dos comandos

Todos os comandos aceitam `--workspace <pasta>`. O padrão é `$MALVERSE_HOME`, ou `./data` se a variável não estiver definida.

| Comando | O que faz |
|---|---|
| `malverse corpus build [--source DIR]` | Compila o corpus e substitui a lista permitida |
| `malverse submit <arquivo>` | Registra uma amostra, sem executar |
| `malverse run <id> [--timeout S]` | Executa e coleta. Sai com 0 (`completed`/`timeout`), 2 (`refused`) ou 3 (`executor_error`) |
| `malverse show <id>` | Mostra a amostra e as suas runs |
| `malverse show <id> RUN-NNN` | Mostra uma run: status, exit, processos, syscalls, diagnóstico, versão do modelo, arquivos com ENOENT |
| `malverse model <id> [--version N] [--noise] [--real]` | Mostra o modelo: as versões, os fatos por domínio e o que é novo ("+") |
| `malverse env set <nome> --text T` ou `--file F` | Cria ou altera um arquivo em `data/env/` (vira fato assumido) |
| `malverse env rm <nome>` | Apaga um arquivo do ambiente |
| `malverse env ls` | Lista o ambiente e as últimas mudanças, com a origem |
| `malverse import-run <arquivo.json>` | Importa uma execução virtual com trace por PID |
| `malverse metrics <id> [RUN-NNN] [--json]` | Calcula o aprendizado por execução |
| `malverse history <id> <sujeito> [--attribute A] [--domain D] [--json]` | Consulta o histórico e as linhas de origem |
| `malverse compare <id> RUN-A RUN-B [--noise] [--json]` | Compara evidências |
| `malverse simulate <id>` | Carrega `corpus/simulado/<nome>.json` como `sugerido_simbolico` |
| `malverse serve [--port 8765] [--no-browser]` | Abre a interface web em `http://127.0.0.1:8765` |

## 9. Interface web

```bash
uv run malverse serve            # abre o navegador em http://127.0.0.1:8765
```

**Idioma:** a interface abre em inglês e tem o botão **English/Português** na barra superior. A escolha fica salva no navegador. Em português, o servidor também traduz o que vem do núcleo (diagnósticos, fatos, erros), via `src/malverse/i18n.py`; um texto sem tradução aparece em inglês.

**Barra lateral, em 4 passos:**
1. **Corpus:** compilar e registrar.
2. **Enviar ELF:** arrastar ou escolher um arquivo. Só registra; fora do corpus, a execução é recusada.
3. **Amostras:** a lista, com o status da última run.
4. **Ambiente simulado:** criar, editar e apagar arquivos, com as últimas mudanças e a origem de cada uma.

**Painel da amostra, visão "Execuções":**
- a tabela de runs com status, exit, duração, modelo e diagnóstico;
- o botão ▶ Executar.

**Painel da run:**
- o diagnóstico e a linha "Rodou com o modelo vN; gerou a vM";
- cartões com exit, sinal, duração, processos, syscalls e quantas syscalls deram erro;
- os arquivos com ENOENT, com o botão "Criar no ambiente";
- as métricas de aprendizado e a comparação com uma execução da mesma amostra escolhida pelo analista;
- abas: linha do tempo do trace (busca, "só com erro", filtro por PID), stdout, stderr e proveniência (comando exato, hash executado, versões).

**Visão "Modelo do ambiente · vN":**
- a linha do tempo das versões; clique numa versão para vê-la;
- os fatos por domínio, com selo de proveniência e o selo **SIMULADO**;
- as marcas **novo** e **mudou** (com o valor anterior riscado);
- a origem de cada fato: run e linhas do trace, mudança no ambiente ou simulado;
- os filtros "mostrar ruído do loader" e "esconder simulados", e o botão "Carregar fatos simulados".

**Segurança da interface:**
- escuta só em `127.0.0.1` e confere o cabeçalho `Host`;
- toda rota `/api/` exige um token aleatório, gerado a cada inicialização;
- tudo que vem do binário entra na página como texto, nunca como HTML;
- a Content-Security-Policy só aceita scripts da própria página.

## 10. O corpus sintético

São programas benignos escritos por nós. Só eles executam no MVP.

| Programa | O que faz | Para que serve |
|---|---|---|
| `config_check` | Procura `<env>/config_check.conf`. Ausente: sai com 2. Presente: lê o arquivo, grava `output.txt` e sai com 0 | O ciclo central: mudar o ambiente revela um comportamento escondido |
| `net_probe` | Tenta conectar em `192.0.2.1:80` (endereço de documentação). Sai com 0 se foi bloqueado | Prova que a execução não tem rede |
| `fork_sleep` | Cria um filho; os dois dormem 60 s | Prova que o timeout mata a árvore inteira |
| `fork_setsid` | Cria um filho que sai do grupo com `setsid`; os dois dormem 60 s | Prova que até um filho que "foge" do grupo morre |

Os fatos simulados de `config_check` e `net_probe` ficam em `corpus/simulado/*.json`, escritos à mão a partir do código-fonte.

## 11. Onde ficam os dados

```
data/                          ← fora do Git (ou $MALVERSE_HOME)
├── malverse.db                ← SQLite (schema v2)
├── corpus/                    ← binários compilados pelo corpus build
├── env/                       ← ambiente simulado: persiste entre runs
├── samples/<sha256>           ← cópias somente leitura
└── runs/<id>/RUN-NNN/
    ├── sample                 ← a cópia que de fato rodou
    ├── work/                  ← diretório de trabalho do binário (novo a cada run)
    └── evidence/              ← trace.<pid>, stdout, stderr
```

**Tabelas do banco:**

| Tabela | Conteúdo |
|---|---|
| `samples` | amostras registradas |
| `allowlist` | hashes liberados para execução |
| `runs` | cada execução: status, exit, proveniência (comando, hash, versões), versão do modelo, diagnóstico |
| `trace_lines` | cada linha do trace, sempre com o texto bruto |
| `evidence` + `evidence_lines` | evidências e as linhas que as sustentam |
| `facts` | asserções do modelo (só acréscimo) |
| `model_versions` | versões do modelo e a causa de cada uma |
| `env_changes` | mudanças em `data/env/` e a origem: `interface`, `detectado`, `run` ou `baseline` |

## 12. Módulos do código

Todos ficam em `src/malverse/`:

| Módulo | Papel |
|---|---|
| `config.py` | pastas do workspace |
| `schemas.py` | tipos de dados (status da run, linha do trace…) |
| `db.py`, `schema.sql`, `schema_v2.sql` | conexão, schema e migração (v1 → v2, só acréscimos) |
| `samples.py` | registro de amostras e SHA256 |
| `corpus.py` | compila o corpus e mantém a lista permitida |
| `executor.py` | roda o binário com `unshare` e `strace` e mata a árvore no final |
| `strace_parser.py` | texto do strace → linhas estruturadas; descobre o processo raiz |
| `runs.py` | **o maestro:** política, ambiente, execução, gravação e coleta |
| `evidence.py` | trace → evidências → fatos, e o diagnóstico |
| `noise.py` | lista versionada do que é ruído do loader e da libc |
| `model.py` | fatos, versões, diferença entre versões, fatos simulados |
| `environment.py` | manifesto e sincronização do ambiente |
| `learning.py` | histórico, métricas de aquisição, contradições e comparação |
| `replay.py` | importação de execuções simuladas em JSON |
| `cli.py` | comandos do terminal |
| `web/server.py`, `web/static/` | interface web: API local, HTML, CSS e JavaScript |

## 13. Regras que mantêm o modelo honesto

1. **Nada é apagado.** Os fatos só se acumulam, e triggers do banco recusam UPDATE e DELETE. Por isso dá para ver qualquer versão antiga.
2. **Falha da ferramenta não é comportamento do binário.** `executor_error` e `refused` não geram fatos.
3. **Não ter visto não significa não existir.** O diagnóstico nunca diz "nenhum comportamento"; um timeout é "possivelmente incompleto".
4. **Palpite não esconde observação.** Sugestões manuais do comando `simulate` não podem usar os atributos do coletor (`existence`, `access`, `connection`…).
5. **A autoria exige evidência.** O manifesto registra o estado final. A CLI e a web recusam mudanças durante uma execução nativa. Mudanças externas sem escrita correspondente no trace ficam com autoria indeterminada.
6. **Os fatos são determinísticos.** Nada de pid, descritor ou horário no sujeito ou no valor. Assim, runs iguais dão fatos iguais e o modelo converge.
7. **Links simbólicos em `data/env/` nunca são seguidos.** Eles são registrados, mas nunca lidos.

## 14. Segurança e modelo de ameaça

> **O executor local não é sandbox.** O `unshare -Un` corta só a rede IP. O binário roda com o seu usuário e enxerga os seus arquivos.

Por isso:
- **só o corpus benigno executa:** a lista permitida contém apenas o que a ferramenta acabou de compilar a partir de `corpus/*.c`, e não existe comando para liberar outro binário;
- **nenhuma amostra real roda antes de a VM existir:** a VM descartável, sem rede real e sem pastas compartilhadas, é um passo futuro;
- **não versione amostras de malware** neste repositório;
- **trate logs e saídas de binários como dados não confiáveis**, inclusive contra *prompt injection* quando o LLM entrar.

O modelo de ameaça completo está em [`mvp.md`](mvp.md#modelo-de-ameaça-do-mvp-0).

## 15. Testes

```bash
uv run pytest -q          # 126 testes
uv run ruff check src tests
uv run ruff format src tests
```

| Arquivo | Cobre |
|---|---|
| `test_samples.py` | registro, hash, cópia somente leitura |
| `test_strace_parser.py` | parser, incluindo um trace real |
| `test_policy.py` | binário fora do corpus recusado, cópia adulterada recusada, isolamento quebrado |
| `test_executor.py` | rede bloqueada, exit code, timeout que mata a árvore (inclusive com `setsid`) |
| `test_hardening.py` | regressões das revisões: sinais, SIGKILL no controle, execve que falha, erros comuns |
| `test_cli_e2e.py` | a CLI de ponta a ponta |
| `test_evidence.py` | coletor, normalização de caminhos, ruído, diagnóstico |
| `test_model.py` | schema v2, só acréscimo, versões, ambiente, simulado, **aceite do ciclo completo**, convergência |
| `test_learning.py` | histórico, métricas, contradições, importação offline e comparação |
| `test_web.py` | API, token, Host, upload recusado na execução, modelo pela web |

Os testes de integração rodam o corpus de verdade com `strace` e `unshare`. Se essas ferramentas faltarem, esses testes são pulados (`skip`).

## 16. Solução de problemas

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| Toda run vira `executor_error` e a pré-checagem falha | `unshare -Un` bloqueado pelo kernel ou pelo AppArmor | Teste `unshare -Un true`. No Ubuntu, a variante `-r` costuma ser bloqueada por `kernel.apparmor_restrict_unprivileged_userns=1`; o MalVerse usa `-Un` justamente por isso |
| `strace: unrecognized option '--kill-on-exit'` | strace antigo | Atualize o strace (testado com 6.19) |
| `corpus build` falha | Falta `cc` ou `make` | `sudo apt install build-essential` |
| `reason: not in the allowlist` | O binário não é do corpus | É o esperado. Só o corpus executa no MVP |
| `error: database has schema vN` | Banco de uma versão mais nova da ferramenta | Use outro `--workspace` ou atualize o código |
| Modelo sem as runs antigas | Banco criado no MVP-0: runs antigas não são coletadas | Recomece com um `data/` novo (`rm -rf data`) |
| `a run is in progress` ao mudar o ambiente | Outra run está rodando (ou morreu sem registrar o fim) | Espere a run terminar. Uma run órfã deixa de bloquear sozinha após timeout + 2 min |
| `error: could not open port 8765` | Porta ocupada | `malverse serve --port 9000` |

## 17. Limites conhecidos e próximos passos

**Limites atuais:**
- O coletor não cobre `sendto` (DNS/UDP), `unlink`/`rename` nem variáveis de ambiente (o strace não mostra o `getenv`).
- Um fato *assumido* só entra no modelo das amostras que já citaram aquele caminho.
- Cada workspace aceita uma execução nativa de cada vez.
- Nomes de arquivo fora de `[A-Za-z0-9._-]` em `data/env/` são registrados, mas não podem ser editados pela CLI ou pela web.

**Próximos passos** (conforme o README e [`modulos.md`](modulos.md)):
1. Leitura dos artigos de base.
2. VM descartável atrás da mesma interface `Executor`. Só então, amostras reais (MalwareBazaar).
3. Análise estática (LIEF, `readelf`) para o modelo inicial.
4. angr de verdade no lugar dos fatos simulados.
5. Placeholders instrumentados para bibliotecas ausentes.
6. Ciclo automático de refinamento, com critérios de parada.
7. LLM para pré-selecionar alvos do angr e redigir o relatório, sempre verificado por código determinístico.
