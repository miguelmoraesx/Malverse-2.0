# Planejamento de módulos

> **Status:** proposta inicial, registrada em 28/12/2026 como ponto de partida para o desenvolvimento. Ela pode mudar conforme a leitura dos artigos e o planejamento avançarem. Registre aqui as mudanças em vez de apagar o histórico (ver [Registro de alterações](#registro-de-alterações)).

Este documento divide a arquitetura descrita no [README](../README.md) em módulos de código. Os 9 componentes do README aparecem aqui separados nas partes que serão de fato implementadas, junto com os módulos de apoio que não aparecem no diagrama mas que a pipeline precisa para funcionar com segurança.

## Visão geral

São **16 módulos funcionais**, **2 de orquestração** e **5 transversais**.

| Componente do README | Módulos |
|---|---|
| 1. Gerenciador de amostras | `samples` |
| 2. Análise estática | `static` |
| 3. Modelo de ambiente | `envmodel` |
| 4. Execução nativa | `sandbox`, `monitors` |
| 5. Coletor de evidências | `evidence`, `attribution`, `context` |
| 6. Completar o ambiente | `llm`, `completion`, `artifact_policy` |
| 7. Exploração de caminhos | `llm`, `verify`, `symbolic` |
| 8. Refinamento e validação | `refine` |
| 9. Análise de comportamento e veredito | `behavior`, `report` |

> **Revisão de 30/12/2026, após a resposta do orientador:** a LLM passa a completar o ambiente (arquivos e bibliotecas que implementam a API esperada pelo binário), sem passo manual. A exploração com o angr só começa depois que a execução deixa de ser bloqueada pelo ambiente, e a LLM escreve o script de exploração. Tudo precisa ser seguro nos dois sentidos: seguro de rodar e com resultado confiável, ou seja, **revelamos comportamento, nunca o injetamos**. Detalhes no [README](../README.md#safety-in-two-senses).

## Base

Usados por todos os outros módulos.

| Módulo | Responsabilidade |
|---|---|
| `schemas` | Tipos de dados que circulam entre os módulos: `Sample`, `Run`, `Evidence`, `EnvFact` (com proveniência), `ModelVersion`, `GeneratedArtifact`, `CompletionProposal`, `ExplorationScript`, `SymbolicFinding`, `Report`. **É o primeiro a ser escrito**, porque define o contrato entre os módulos. |
| `storage` | Persistência. Metadados em SQLite e artefatos (amostras, logs, artefatos gerados) em disco, endereçados por hash. |
| `config` | Timeouts, limite de iterações, caminhos da VM, modelos de LLM e política de segurança. |

## Componentes da pipeline

| # | Módulo | Responsabilidade | Ferramentas candidatas |
|---|---|---|---|
| 1 | `samples` | Registrar a amostra (ID, SHA256, metadados), manter uma cópia somente leitura e o histórico de execuções. | `hashlib` |
| 2 | `static` | Arquitetura, tipo de ligação (estática ou dinâmica), `DT_NEEDED`, imports e exports, versões de símbolo, seções, strings, detecção de empacotador (UPX). É daqui que sai a interface que a LLM precisa completar. | LIEF, `pyelftools` |
| 3 | `envmodel` | Fatos com proveniência, versionamento, comparação entre versões e a consulta "o que ainda não foi resolvido?". | — |
| 4 | `sandbox` | **Gerenciador da VM:** restaurar o snapshot, iniciar e destruir a VM, isolar a rede. **Agente dentro da VM:** receber a amostra, executar com timeout, devolver os resultados. O transporte é por canal virtual (vsock), já que o README proíbe pastas compartilhadas. | libvirt/QEMU |
| 4b | `monitors` | Coletores dentro da VM: `strace -f -k -ttt` (pilha de chamadas de cada syscall), eBPF (uprobes nos símbolos das bibliotecas geradas), `auditd` e **cobertura** de instruções executadas. | strace, bpftrace, Intel PT / DynamoRIO / QEMU |
| 5 | `evidence` | Ler o strace e os erros do loader, extrair o código de saída, **diagnosticar** (falha do ambiente ou comportamento do binário; bloqueado pelo ambiente ou não) e montar o registro RUN-00X. | — |
| 5a | `attribution` | Atribuir cada operação observada ao módulo que a emitiu (binário, biblioteca do sistema ou artefato gerado), pela pilha de chamadas. Uma operação emitida por um artefato gerado por iniciativa própria invalida o artefato e não conta como comportamento do binário. | `strace -k`, eBPF |
| 5b | `context` | Juntar a desmontagem, a marcação `>>` de cobertura e as chamadas anotadas, ligadas às instruções pelo backtrace do `strace -k`. Também filtra funções sem candidatos e divide o contexto em segmentos com contagem de tokens. | angr/Capstone ou Ghidra, `tiktoken` |
| 6a | `llm` | Cliente com vários provedores (API e modelos locais), prompts versionados, conteúdo da amostra **delimitado como dado**, leitura de JSON, ensemble e registro de cada prompt e resposta para reprodutibilidade. Usado pelos componentes 6, 7 e 9. | SDK do provedor |
| 6b | `completion` | Transformar o diagnóstico "bloqueado pelo ambiente" num pedido para a LLM (lacuna, interface esperada, código chamador, tentativas anteriores), receber a proposta (arquivo, variável ou fonte de biblioteca), compilar a biblioteca com version script e SONAME num toolchain isolado, injetar na sandbox e registrar hash, fonte, prompt e modelo. Respeita um orçamento de tentativas por lacuna. | gcc, `ld` |
| 6c | `artifact_policy` | Verificar a proposta antes de compilar: exporta só os símbolos importados pelo binário; não faz rede, criação de processo, escrita fora da área permitida nem outra operação que o contrato da API não exija; operações exigidas pelo contrato só usam argumentos vindos do binário. | — |
| 7a | `verify` | Verificar os alvos do script de exploração: o endereço existe, é desvio condicional, foi executado e tem um sucessor não executado. Descarta os inválidos. | — |
| 7b | `symbolic` | Executar o script de exploração escrito pela LLM num executor restrito, com uma API fixa oferecida pelo framework (carregar o binário com o ambiente atual, escolher alvos, interceptar funções, orçamento de tempo e de estados) e extrair as condições que levam a caminhos escondidos. | angr, Claripy |
| 8 | `refine` | Comparar a execução nativa com a simbólica, atualizar o modelo, transformar uma condição de caminho escondido num novo pedido de completar o ambiente e aplicar os **critérios de parada**. | — |
| 9a | `behavior` | Classificar eventos (arquivos, processos, rede, persistência), identificar **caminhos maliciosos alcançáveis** com operações atribuídas ao binário, calcular o **veredito** e a confiança. | — |
| 9b | `report` | Síntese pela LLM em blocos com relatórios parciais, **verificador de citações**, lista dos artefatos gerados usados e saída em Markdown e JSON. | — |

## Orquestração

| Módulo | Responsabilidade |
|---|---|
| `orchestrator` | Máquina de estados da pipeline: fase A (fazer rodar: executar, diagnosticar, completar o ambiente, executar de novo) e fase B (explorar: script do angr, refinamento, novos pedidos de completar), o limite de iterações e a **retomada** depois de uma falha (cada etapa grava o próprio estado). |
| `cli` | Comandos como `malverse submit`, `run`, `status` e `report`. |

## Transversais

Não aparecem no diagrama, mas sem eles a pipeline não roda com segurança.

| Módulo | Por que é necessário |
|---|---|
| `policy` | Guardas de segurança no código: bloqueia a execução se a VM tiver rede, se um artefato gerado não tiver passado pelo `artifact_policy` ou se a amostra sair da área de quarentena. |
| `audit` | Registro rastreável de tudo: quem, quando, qual versão do modelo, qual prompt. Sustenta a regra "cada achado aponta sua evidência". |
| `corpus` (testes) | **Binários sintéticos benignos** que reproduzem cada cenário: lib ausente (`libexample.so`), lib ausente que esconde um caminho até receber um retorno funcional, `dlopen`/`dlsym`, checagem de arquivo, de variável de ambiente e de processo, e artefatos gerados "maliciosos" de propósito (para testar o `artifact_policy` e o `attribution`). Permitem desenvolver e testar **sem malware real**. Versionado como código-fonte + Makefile, nunca como binário. |
| `dataset` | Baixar amostras do MalwareBazaar direto para a quarentena (sempre compactadas e protegidas por senha) e filtrar por ELF, arquitetura e ligação dinâmica. |
| `infra` | Construir a imagem da VM (Packer ou script), o container de toolchain e a rede isolada. |

## Dependências entre módulos

```
schemas, storage, config, policy, audit                      <- base de tudo
   │
samples → static → envmodel ←───────────────────────────────────────┐
                      │                                             │
                      ▼                                             │
               sandbox + monitors → evidence → attribution          │
                                        │                           │
                 bloqueado pelo ambiente? ── sim → llm → completion │
                                        │          artifact_policy ─┘ (fase A)
                                        não
                                        ▼
                                     context → llm → verify → symbolic → refine ─┐
                                                                                 │ (fase B:
                                       behavior → report ←── quando parar ───────┘  nova condição
                                                                                    volta à fase A)
orchestrator coordena todos; corpus testa todos
```

## Ordem de desenvolvimento sugerida

Revista em 30/12/2026. Os passos 1 a 3 já estão cobertos, em parte, pelo MVP (corpus no host, sem VM).

1. **`schemas` + `storage` + `samples` + `static`.** Nada disso executa malware.
2. **`corpus`**, com os binários sintéticos de biblioteca ausente: um que só exige `libexample.so` e outro que esconde um caminho até a biblioteca responder de forma funcional.
3. **`sandbox` + `monitors` (só strace) + `evidence`.** Isso chega à RUN-001 com diagnóstico.
4. **`attribution` + `artifact_policy`.** As duas garantias do "resultado confiável" vêm antes de qualquer artefato gerado entrar numa execução.
5. **`completion` + `refine` + `orchestrator` com um propositor determinístico** (sem LLM) para o corpus. Fecha a fase A de ponta a ponta e cria a linha de base.
6. **`llm`** e o propositor da fase A pela LLM. Dá para comparar com o propositor determinístico, um experimento útil para o artigo.
7. **`context` + `verify` + `symbolic`** com o script de exploração escrito pela LLM (fase B).
8. **`behavior` + `report`**, com o veredito por caminho alcançável.
9. **`dataset`** e a VM, e só então amostras reais.

A fase A funciona **sem LLM** até o passo 5. Isso confirma que cada garantia de segurança é do código, não da LLM, e cria uma linha de base para medir quanto ela ajuda.

## Fase inicial (MVP): pontos em discussão

O MVP proposto cobre a estrutura do projeto, as dependências, o gerenciador de amostras e de execuções, o banco SQLite, o modelo de evidências, o modelo de ambiente e a execução com strace. angr, execução concólica e LLM ficam para depois da leitura dos artigos. Os pontos abaixo ainda estão **em aberto**:

1. **Execução no MVP:** rodar strace é executar o binário, e o README exige VM descartável. Proposta: só corpus sintético no host, com lista de hashes permitidos, sem rede (`unshare -Un`; `-rn` é bloqueado pelo AppArmor neste host), timeout e usuário sem privilégio, atrás de uma interface `Executor` que depois vira a VM. Nenhuma amostra real roda antes de a VM existir.
2. **Fonte dos dados:** strace real no corpus e dados simulados só para as fontes que ainda não existem (por exemplo, fatos vindos do angr), para exercitar todas as categorias de proveniência.
3. **Análise estática mínima:** validar se é ELF, arquitetura, tipo de ligação e `DT_NEEDED`, como primeira fonte de fatos.
4. **Divisão em etapas:** MVP-0 (ELF → strace → log bruto e parseado → SQLite) e MVP-1 (evidências estruturadas e modelo de ambiente com proveniência).
5. **Critério de sucesso:** RUN-001 registra um fato (por exemplo, arquivo ou lib ausente) → mudança manual no ambiente → RUN-002 produz fatos novos e uma nova versão do modelo.
6. **Desenho do modelo de ambiente:** só acréscimos. Cada fato registra o quê, o status, a proveniência, a run de origem e quando; nada é sobrescrito, e a versão do modelo é uma visão calculada. O enum de proveniência já nasce com as 4 categorias.
7. **Citação:** confirmar na leitura do MultiVerse (Botacin e Grégio) em que trecho aparece a ideia de começar sabendo pouco sobre o binário e adquirir informação ao longo das execuções.

## Registro de alterações

| Data | Mudança |
|---|---|
| 28/12/2026 | Versão inicial: módulos, dependências, ordem de desenvolvimento e pontos em aberto do MVP. |
| 30/12/2026 | Revisão após a resposta do orientador: `placeholder` (inerte) substituído por `completion` + `artifact_policy` (bibliotecas que completam a API, sem injetar comportamento); novo `attribution`; a LLM escreve o script do angr só depois da fase A; veredito por caminho malicioso alcançável. |
