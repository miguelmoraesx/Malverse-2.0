# MVP: registro de decisões

> **Status:** em construção, por meio de um "grill híbrido". As perguntas que os documentos do projeto já respondem foram respondidas com a fonte citada. As que nenhum documento responde são decididas com a equipe, uma por vez. Este registro é a base para escrever o código do MVP.

> **Atualização do MVP-1.1** — As decisões abaixo registram o histórico do projeto. O [guia de aprendizado](aprendizado.md) descreve o coletor v2 e os novos comandos. Agora cada workspace reserva uma execução nativa por vez e a atribuição de uma escrita à amostra depende do trace.

## Objetivo do MVP

Provar o funcionamento essencial do sistema com o mínimo de código: receber um ELF, executá-lo com `strace`, registrar amostra, execução e logs em SQLite, e organizar o que foi observado no modelo de evidências e no modelo de ambiente. A ideia central é que no início se sabe quase nada sobre o binário e as informações vão sendo adquiridas a cada execução.

**Fora do escopo:** angr, execução concólica e LLM. Eles ficam para depois da leitura dos artigos.

## Decisões já respondidas pelos documentos

| # | Pergunta | Decisão | Fonte |
|---|---|---|---|
| D1 | Linguagem? | Python. | Pedido da equipe |
| D2 | O que fica fora do MVP? | angr, execução concólica e LLM. | Pedido da equipe |
| D3 | Banco de dados? | SQLite. | Pedido da equipe |
| D4 | Monitor da execução? | `strace`. | Pedido da equipe; README, componente 4 |
| D5 | O que o gerenciador de amostras registra? | ID único, SHA256, metadados do arquivo e histórico de execuções. | README, componente 1 |
| D6 | A amostra original pode ser alterada? | Não. O gerenciador guarda uma cópia somente leitura, e toda execução usa uma cópia. | README, componente 1 e Segurança |
| D7 | Amostras e banco entram no Git? | Não. A pasta de dados (banco, amostras, logs) fica no `.gitignore`. | README, Segurança |
| D8 | Categorias de proveniência de um fato? | `observado`, `sugerido_simbolico`, `assumido`, `desconhecido`. Todas existem no schema desde o início, mesmo que o MVP só gere algumas. | README, Modelo de ambiente |
| D9 | O modelo de ambiente é versionado? | Sim. Cada execução registra a versão do modelo que usou. | README, Modelo de ambiente |
| D10 | Domínios do modelo de ambiente? | Bibliotecas, sistema de arquivos, processos, serviços e propriedades do sistema. | README, Modelo de ambiente |
| D11 | O que o registro de evidências de uma execução contém? | ID da execução (RUN-00X), amostra, lista do que foi observado, referências às evidências brutas (trace, erro do loader, código de saída) e status. | README, componente 5 |
| D12 | O diagnóstico separa o quê? | Falhas e limitações do ambiente de análise de comportamentos do binário. Ausência de observação não é registrada como ausência de comportamento. | README, componente 5 |
| D13 | Como tratar o conteúdo dos logs? | Como dado não confiável: guardado bruto, nunca interpretado como comando. | README, Segurança |
| D14 | Binários de teste entram no Git? | Só o código-fonte e o Makefile, nunca os binários compilados. | docs/modulos.md, `corpus` |

## Perguntas em aberto

Decididas uma por vez com a equipe. Cada uma tem uma recomendação, e a decisão final vem preenchida quando a equipe responder.

| # | Pergunta | Recomendação | Decisão |
|---|---|---|---|
| Q1 | Onde o MVP executa os binários? | Só o corpus sintético, no host, com lista de hashes permitidos, sem rede (`unshare -Un`), timeout e usuário sem privilégio, atrás de uma interface `Executor` que depois vira a VM. | **Aceita.** Nenhuma amostra real roda antes de a VM existir. |
| Q2 | Strace real ou dados simulados? | Real para o que o strace produz; simulado só para o que viria do angr. | **Aceita.** |
| Q3 | Entra uma análise estática mínima? | Sim: validar ELF, arquitetura, tipo de ligação e `DT_NEEDED`. | **Recusada.** Sem análise estática no MVP: todo fato vem do strace. A lista de hashes permitidos já impede que algo fora do corpus rode. |
| Q4 | Uma etapa ou duas? | Duas: MVP-0 (ELF → strace → SQLite) e MVP-1 (evidências e modelo de ambiente). | **Aceita.** |
| Q5 | Critério de sucesso? | RUN-001 registra um fato → mudança manual no ambiente → RUN-002 gera fatos novos e uma nova versão do modelo. | **Aceita**, com um arquivo ausente (não uma lib). |
| Q6 | Como os fatos são guardados? | Só acréscimos: nada é sobrescrito, e a versão do modelo é uma visão calculada. | **Aceita.** |
| Q7 | Interface e ferramentas? | CLI mínima, `uv`, `pytest`, `ruff`, `sqlite3` da biblioteca padrão. | **Aceita.** CLI `malverse submit / run / show`, Python 3.12+, `dataclasses`, sem ORM. |
| Q8 | MVP-1: quando nasce uma nova versão do modelo? | Só quando o conjunto de fatos muda. A v0 é o modelo vazio. | **Aceita.** Uma run sem novidade não cria versão: é o sinal do critério de parada "a iteração não produziu fatos novos". |
| Q9 | MVP-1: uma mudança feita à mão em `data/env/` entra no modelo? | Sim, como fato `assumido` (preparado pelo analista). | **Aceita.** Vale para a interface, para a CLI e para mudanças feitas pelo shell, detectadas no início da run seguinte. |
| Q10 | MVP-1: como simular os fatos que viriam do angr? | Arquivo JSON versionado por amostra do corpus, carregado por comando. | **Aceita.** Os fatos entram como `sugerido_simbolico` e ficam marcados como simulados em toda tela. |
| Q11 | MVP-1: o que fazer com o ruído do loader (`ld.so.preload`, `ld.so.cache`…)? | Guardar como evidência e marcar como ruído por uma lista explícita e versionada. | **Aceita.** O ruído fica escondido por padrão, com opção de mostrar. |

## MVP-0: implementação

Como a arquitetura e a pipeline do MVP-0 funcionam, com diagramas: [`mvp0-arquitetura.md`](mvp0-arquitetura.md).

### Como rodar

```bash
uv sync                                   # instala pytest e ruff
uv run malverse corpus build              # compila corpus/ e registra os hashes na lista permitida
uv run malverse submit data/corpus/config_check
uv run malverse run <id>                  # RUN-001
uv run malverse show <id> RUN-001         # status, exit code, syscalls, arquivos com ENOENT
uv run pytest                             # suíte completa (os testes de integração rodam o corpus)
```

Os dados ficam em `./data` (ou em `$MALVERSE_HOME`), fora do Git.

### Interface web (opcional)

```bash
uv run malverse serve                     # abre http://127.0.0.1:8765 no navegador
uv run malverse serve --port 9000 --no-browser
```

A interface faz o mesmo que a CLI, sobre o mesmo banco: compilar o corpus, registrar amostras (do corpus ou enviando um ELF), executar, ver a linha do tempo do trace com filtros, stdout, stderr e proveniência, e criar ou editar arquivos do ambiente simulado (`data/env/`). Ela também mostra o que mudou entre uma run e a anterior. Os dois modos podem ser usados juntos.

- **A política não muda.** Enviar um ELF só registra. Executar passa pela mesma lista permitida, então um ELF de fora do corpus é recusado e nada roda.
- **Só localhost.** O servidor escuta apenas em `127.0.0.1`, confere o cabeçalho `Host` (contra DNS rebinding) e exige em toda rota `/api/` um token aleatório, gerado a cada inicialização e embutido na página.
- **Saída do binário é dado.** Nomes, stdout, stderr e argumentos do trace entram na página como texto, nunca como HTML. A página tem uma Content-Security-Policy que só aceita scripts dela mesma.
- Sem dependências novas: biblioteca padrão do Python (`http.server`) e HTML, CSS e JavaScript puros, em `src/malverse/web/`.

### Modelo de ameaça do MVP-0

O executor local **não é sandbox**. Ele existe para provar o fluxo ELF → strace → SQLite com binários que nós mesmos escrevemos.

- A lista permitida evita **acidentes**, como submeter e rodar uma amostra real. Ela não protege contra um usuário que tenha acesso de escrita a `data/` ou `corpus/`: esse usuário pode editar o banco ou acrescentar um `.c` ao corpus.
- `unshare -Un` corta **só a rede IP**. O processo continua com o uid real do usuário, enxerga o sistema de arquivos e o `$HOME`, e alcança sockets Unix por caminho (por exemplo, D-Bus e Docker). O `nobody` que aparece dentro do namespace é cosmético.
- O ambiente do processo é mínimo (`PATH` e `LANG`): sem `HOME`, tokens, `SSH_AUTH_SOCK` ou D-Bus da sessão. O `stdin` é `/dev/null`.
- O "usuário sem privilégio" da Q1 está atendido só em parte. O isolamento real vem com a VM, e **nenhuma amostra real roda antes dela**.

### Decisões tomadas na contestação do plano

O plano aprovado passou por uma revisão adversarial (`architecture-reviewer`), com veredito "aprovado com ressalvas". Os achados foram incorporados assim:

| Achado | Decisão |
|---|---|
| Falha do isolamento virava "binário saiu com 1" | Pré-checagem antes de cada run (`unshare -Un true` e `strace -V`). Status distintos: `completed`, `timeout`, `executor_error` e `refused`. O código de saída vem do `+++ exited with N +++` do processo raiz no trace, não do retorno do strace. |
| Erro do loader não tinha onde ficar | `stdout` e `stderr` do binário vão para arquivos na pasta da run, nunca para um pipe. |
| `killpg` não alcança filhos que chamam `setsid()` | `strace --kill-on-exit` (o kernel mata todo processo traçado quando o strace morre), mais o `killpg` como segunda camada. O corpus ganhou o `fork_setsid`. Um teste de mutação confirmou que, sem `--kill-on-exit`, o filho sobrevive e o teste falha. |
| Linhas do trace sem identidade estável | Tabela `trace_lines` (no lugar de `syscalls`) com `id`, `trace_file`, `line_no`, `kind` e `parser_version`. Linhas não parseáveis ficam guardadas como `unparsed`. `runs` tem `UNIQUE(sample_id, seq)`. |
| Run não era reprodutível | `runs` guarda comando exato, ambiente, cwd, timeout, hash da cópia executada, executor, versão da ferramenta, versão do strace e kernel. |
| Arquivo criado à mão não seria visto pela run seguinte (critério Q5) | O corpus é compilado com `ENV_ROOT` apontando para `data/env`, uma raiz de ambiente estável entre runs. A pasta de cada run é efêmera. |
| Amostra adulterada depois do submit | O hash é recalculado na cópia que vai rodar, imediatamente antes da execução. Se divergir do registrado, a run é recusada. |
| Fixtures do parser escritas à mão | Além dos casos sintéticos, um trace real do strace 6.19 (com os caminhos locais trocados) é parseado sem sobras. |

Outras decisões:
- O ID da amostra é o prefixo de 12 caracteres do SHA256: estável e idempotente.
- A cópia guardada da amostra tem modo `0o440`; a cópia de cada run, `0o500`.
- `malverse corpus build` é um quarto comando, além de `submit`, `run` e `show` da Q7.
- O strace roda com `-y`, que anota o caminho de cada descritor de arquivo. Isso alimenta os fatos de sistema de arquivos do MVP-1.

### Decisões tomadas na contestação do diff

O código passou por uma revisão adversarial (`code-reviewer`), que **rejeitou** a primeira versão. Cada achado ganhou um teste de regressão escrito antes da correção e confirmado falhando (em `tests/test_hardening.py`):

| Achado | Correção |
|---|---|
| **Bloqueador:** qualquer executável deixado em `data/corpus/` entrava na lista permitida (um binário de fora do corpus chegou a rodar) | O corpus é compilado do zero (`make -B`) numa pasta temporária nova. Só os alvos que correspondem a um `.c` de `corpus/` são liberados. |
| **Bloqueador:** um `execve` que falha (`noexec`, formato, permissão) virava `completed` com exit 1 | Se o primeiro `execve` do processo raiz não retorna 0, a run é `executor_error`, sem código de saída. |
| Runs ficavam presas em `running` em caminhos de erro | Depois de criada, a run termina num status final: um erro vira `executor_error`; Ctrl-C, SIGTERM e SIGHUP também, antes de a CLI sair. A exceção é um SIGKILL no próprio `malverse`: aí a run fica em `running`, mas a árvore morre (ver abaixo). |
| Ctrl-C, SIGTERM e SIGHUP deixavam strace e amostra vivos no host | O executor mata a árvore quando o controle sai por exceção (Ctrl-C ou SIGTERM/SIGHUP, convertidos pela CLI). Para o caso sem chance de limpeza (SIGKILL no `malverse`), o strace nasce com `PR_SET_PDEATHSIG(SIGKILL)`: o kernel o mata quando o processo de controle morre, e o `--kill-on-exit` leva junto todos os processos traçados. Um teste de mutação confirmou que, sem o `PDEATHSIG`, a árvore sobrevive. |
| O binário rodava na mesma pasta das evidências | Layout da run: `sample` (cópia executada), `work/` (cwd do binário) e `evidence/` (traces, stdout e stderr). Só arquivos `trace.<dígitos>` são lidos. |
| Nenhum teste provava que o código de saída vem do trace | Teste com executor falso em que o retorno do strace (0) difere do trace (7). Um teste de mutação confirmou que ele falha se o código vier do strace. |
| Nenhum teste da raiz de ambiente estável | RUN-001 sai com 2; cria-se `data/env/config_check.conf`; a RUN-002 sai com 0 e grava `output.txt` em `work/`. É a base do critério Q5. |
| Erros comuns (pasta de run que sobrou, submit de uma pasta, `.tmp` de registro interrompido, conflito de banco) davam traceback ou travavam | Tratados; a CLI mostra a mensagem sem traceback. |
| Hashes de versões antigas do corpus continuavam liberados para sempre | Cada `corpus build` substitui as entradas `corpus:*` da lista permitida pelas recém-compiladas. |

Limites conhecidos que ficam para depois:
- O binário roda com o mesmo uid e ainda pode escrever em `evidence/` por caminho absoluto. A integridade das evidências só fica garantida com a VM.
- As mensagens do próprio strace (`strace: ...`) vão para o mesmo `stderr` do binário.
- Se o timeout cortar o processo raiz no meio de um `clone`, o `root_pid` pode ficar indefinido. A run já fica marcada como `timeout`.
- Um SIGKILL no `malverse` deixa a run em `running` no banco (a árvore morre mesmo assim). Duas runs simultâneas da mesma amostra: a segunda falha com erro de banco.
- Um `data/` criado antes destas correções pode ter hashes estranhos na lista permitida. Rode `malverse corpus build` de novo (que substitui a lista) ou apague o `data/` antigo.

## MVP-1: implementação

Evidências, fatos com proveniência e versões do modelo. Como funciona, com diagramas: [`mvp1-modelo.md`](mvp1-modelo.md).

### Critério de aceite (Q5), automatizado

`tests/test_model.py::test_q5_acceptance` roda o corpus real e confere:
- a RUN-001 roda com a v0 e gera a v1, com o fato `existência = ausente (observado)` apontando para a linha do ENOENT, e `conteúdo esperado = desconhecido`;
- `env set` gera a v2 (causa: ambiente), com `existência = presente (assumido)` e o hash do conteúdo;
- a RUN-002 roda com a v2 e gera a v3, com `presente (observado)`, `acesso = lido` e `<run>/work/output.txt` escrito; o `desconhecido` continua;
- a RUN-003 não cria versão;
- a v1 continua reconstruível.

### Decisões tomadas na contestação do plano

O `architecture-reviewer` deu **aprovado com ressalvas**. Todas as ressalvas foram incorporadas antes do código.

| Achado | Decisão |
|---|---|
| A1: sujeitos com pid, fd ou horário impediriam "sem novidade" | Sujeitos e valores determinísticos: processos são contados ("processos filhos criados = 1"); caminhos viram `<run>/` e `<env>/`. Um teste roda cada amostra do corpus três vezes: a primeira gera a v1 e as duas seguintes não criam versão. Uma mutação feita à mão (pid no sujeito) quebrou esse teste. |
| A2: escrita da amostra em `data/env/` viraria "preparado pelo analista" | `data/env/` é sincronizado antes e depois da run. O que muda durante a run tem origem `run` e vira fato `observado` da amostra. A run guarda o digest do ambiente antes e depois. Uma mutação feita à mão (tratar a escrita como "detectado") quebrou o teste. |
| A3: "critério de parada" diria mais do que o dado | A tela e a CLI dizem "sem fatos novos nesta run (um dos sinais de parada)". |
| A4: um fato simulado mais novo esconderia um observado | O simulado é rejeitado se usar um atributo do vocabulário observado (`OBSERVED_ATTRIBUTES`). A visão tem o filtro "só real". |
| M1: "só acréscimo" não era garantido pelo banco | Triggers `BEFORE UPDATE/DELETE` com `RAISE(ABORT)` em `facts`, `model_versions`, `env_changes`, `evidence` e `evidence_lines`. |
| M2: corrida entre CLI e interface web | Sincronização, fatos e versões rodam em `BEGIN IMMEDIATE`. |
| M3: editar um arquivo não aparecia no modelo | Fato `conteúdo = <sha256>` (assumido); editar só muda o conteúdo. |
| M4: arquivo criado antes da primeira run sumia do modelo | O fato observado ganha a nota "preparado no ambiente antes da run". |
| M5: ruído criaria versões espúrias | Ruído fica fora do digest. As versões gravam `collector_version` e `noise_version`. |
| M6: o teste de aceite não provava o Q5 por inteiro | O teste confere a causa da v2, a linha do trace, o `desconhecido` na v3 e a reconstrução da v1. |
| B1: normalização de caminhos frágil | Comparação por componente inteiro (`/data/env2` não casa com `/data/env`), `normpath` sem seguir links; um teste cobre `<run>/work/output.txt`. |
| B2: diagnóstico culparia qualquer ENOENT | Só culpa arquivos de `<env>/` e bibliotecas ausentes; conta linhas não interpretadas; rede bloqueada é atribuída ao ambiente de análise. |
| B3: primeira sincronização indefinida | Ela grava uma linha de base (`baseline`), sem fato assumido. |

### Decisões tomadas na contestação do diff

O primeiro veredito do `code-reviewer` foi **mudanças solicitadas**, com 4 bloqueadores demonstrados por experimentos. Para cada achado, um teste de regressão foi escrito antes da correção e visto falhando (11 testes). A re-verificação, com os mesmos experimentos, deu **aprovado com nits**.

| Achado | Decisão |
|---|---|
| Biblioteca ausente virava ruído quando a busca do loader passava por `glibc-hwcaps` | Uma evidência só é ruído se **todos** os seus caminhos forem ruído. |
| Concorrência quebrava o A2: outro cliente sincronizava `data/env/` como "detectado" durante uma run | Sem sincronização "detectado" enquanto outra run está em andamento; `env set/rm` (CLI e web) recusam; ler o estado (`GET /api/state`, `env ls`) não escreve mais no banco. Linhas `running` órfãs deixam de bloquear após timeout + 2 min. |
| `executor_error` gerava fatos observados (contra a D12), absorvidos pela versão da run seguinte | A mudança de ambiente feita durante a run é registrada, mas os fatos dela só nascem na coleta, para runs `completed`/`timeout`, na mesma transação da versão. |
| A leitura de `data/env/` seguia links simbólicos | Links entram no manifesto como `link:<sha256 do texto do alvo>` e nunca são seguidos; a leitura usa `O_NOFOLLOW` e exige arquivo regular. |
| Menores | Erros de "não encontrado" viram 404 na web; Ctrl-C grava diagnóstico; o vocabulário do simulado é comparado sem diferenciar maiúsculas; `db.immediate` recusa transação pendente em vez de commitar escondido; escrita seguida de leitura vira `acesso = lido e escrito`; caminhos com escapes do strace (`\"`, acentos em octal) são decodificados. |
| Teste instável do MVP-0 (achado durante a correção) | `test_sigkill_of_controller_still_kills_tree` falhava ~1 vez em 60: o helper não tratava `ESRCH` ao ler `/proc/<pid>/status` de um processo morrendo. Corrigido no teste; 0 falhas em 100 rodadas. |

### Limites conhecidos do MVP-1

- Os fatos `sugerido_simbolico` são simulados (`corpus/simulado/*.json`), não vêm do angr.
- Um fato assumido só entra no modelo das amostras que já citaram o caminho. Mudanças feitas por uma amostra em `data/env/` só entram no modelo dela.
- Runs de um banco do MVP-0 não são coletadas retroativamente.
- A autoria de mudanças externas sem evidência correspondente no trace permanece indeterminada.
- Nomes com caracteres fora de `[A-Za-z0-9._-]` em `data/env/` são registrados, mas não podem ser editados ou apagados pela CLI/web.
- O coletor cobre `open*`/`stat*`/`access*`, `clone`/`fork`, `setsid`, `execve`, `connect`, `uname`/`sysinfo`. Fica de fora: `sendto` (DNS/UDP), `unlink`/`rename`, variáveis de ambiente.

## Decisões do orientador (30/12/2026)

Respostas às dúvidas sobre o papel da LLM. Elas mudam o desenho da arquitetura completa, não o MVP já implementado. O README e o [`modulos.md`](modulos.md) foram atualizados de acordo.

| # | Decisão | O que muda |
|---|---|---|
| O1 | A LLM **completa o que falta** no ambiente, sem passo manual: se falta uma biblioteca, sugere a API, o framework compila, injeta na sandbox e a execução segue. | Sai o placeholder inerte e a regra "sugestões só para o relatório". Entram a fase A (fazer rodar) e os módulos `completion` e `artifact_policy`. |
| O2 | A LLM também prioriza caminhos, **escrevendo o script do angr**, mas só **depois** de a execução estar corrigida. | A exploração simbólica vira a fase B. A LLM deixa de só ranquear pontos de decisão. |
| O3 | Tudo precisa ser **seguro nos dois sentidos**: seguro de rodar e com resultado confiável. | VM descartável sem rede para qualquer execução com artefatos gerados; regras verificáveis para não atribuir ao binário algo que não está nele. |
| O4 | Hipótese: se existe um caminho malicioso alcançável no binário, **o binário é malicioso**, mesmo que o caminho não seja o padrão. O comportamento precisa já estar no binário: nós só o revelamos e **não injetamos maliciosidade** pelas bibliotecas criadas. O binário traz os argumentos; nós só concluímos a implementação do que ele já queria fazer. | Veredito por caminho alcançável. Novo módulo `attribution`: cada operação é ligada ao módulo que a emitiu, e uma operação emitida por um artefato gerado por iniciativa própria o invalida. |

**Em aberto a partir daqui:** o que conta como operação maliciosa para o veredito; de onde vem o contrato da API que a LLM implementa; como a política expressa as operações que um contrato legitimamente exige; e qual técnica de atribuição usar (`strace -k`, eBPF).

## Notas técnicas verificadas

- **Isolamento de rede sem root:** neste Ubuntu, `kernel.apparmor_restrict_unprivileged_userns = 1` bloqueia `unshare -rn` (escrita no `uid_map`). `unshare -Un` funciona: o processo roda num namespace de rede só com `lo` (desligada), e uma conexão externa falha com `Network is unreachable`. O strace funciona dentro do namespace. O processo aparece como `nobody` lá dentro.
- **Versões no ambiente de desenvolvimento:** Python 3.14, strace 6.19, gcc e make disponíveis.

## Registro de alterações

| Data | Mudança |
|---|---|
| 28/12/2026 | Grill híbrido concluído: D1–D14 respondidas pelos documentos, Q1–Q7 decididas pela equipe. |
| 29/12/2026 | MVP-0 implementado: guia de uso, modelo de ameaça e decisões da contestação do plano. |
| 29/12/2026 | Correções da contestação do diff: lista permitida, execve que falha, limpeza de runs, Ctrl-C e layout da run. |
| 30/12/2026 | Decisões do orientador O1–O4: LLM completa o ambiente (fase A) e escreve o script do angr (fase B); segurança nos dois sentidos; veredito por caminho alcançável. |
