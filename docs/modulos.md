# Planejamento de módulos

> **Status:** proposta inicial, registrada em 28/12/2026 como ponto de partida para o desenvolvimento. Ela pode mudar conforme a leitura dos artigos e o planejamento avançarem. Registre aqui as mudanças em vez de apagar o histórico (ver [Registro de alterações](#registro-de-alterações)).

Este documento divide a arquitetura descrita no [README](../README.md) em módulos de código. Os 8 componentes do README aparecem aqui separados nas partes que serão de fato implementadas, junto com os módulos de apoio que não aparecem no diagrama mas que a pipeline precisa para funcionar com segurança.

## Visão geral

São **15 módulos funcionais**, **2 de orquestração** e **5 transversais**.

| Componente do README | Módulos |
|---|---|
| 1. Gerenciador de amostras | `samples` |
| 2. Análise estática | `static` |
| 3. Modelo de ambiente | `envmodel` |
| 4. Execução nativa | `sandbox`, `monitors`, `placeholder` |
| 5. Coletor de evidências | `evidence`, `context` |
| 6. Execução simbólica | `llm`, `verify`, `symbolic` |
| 7. Refinamento e validação | `refine` |
| 8. Análise de comportamento | `behavior`, `report` |

## Base

Usados por todos os outros módulos.

| Módulo | Responsabilidade |
|---|---|
| `schemas` | Tipos de dados que circulam entre os módulos: `Sample`, `Run`, `Evidence`, `EnvFact` (com proveniência), `ModelVersion`, `PlaceholderArtifact`, `DecisionCandidate`, `SymbolicFinding`, `Report`. **É o primeiro a ser escrito**, porque define o contrato entre os módulos. |
| `storage` | Persistência. Metadados em SQLite e artefatos (amostras, logs, placeholders) em disco, endereçados por hash. |
| `config` | Timeouts, limite de iterações, caminhos da VM, modelos de LLM e política de segurança. |

## Componentes da pipeline

| # | Módulo | Responsabilidade | Ferramentas candidatas |
|---|---|---|---|
| 1 | `samples` | Registrar a amostra (ID, SHA256, metadados), manter uma cópia somente leitura e o histórico de execuções. | `hashlib` |
| 2 | `static` | Arquitetura, tipo de ligação (estática ou dinâmica), `DT_NEEDED`, imports e exports, versões de símbolo, seções, strings, detecção de empacotador (UPX). | LIEF, `pyelftools` |
| 3 | `envmodel` | Fatos com proveniência, versionamento, comparação entre versões e a consulta "o que ainda não foi resolvido?". | — |
| 4 | `sandbox` | **Gerenciador da VM:** restaurar o snapshot, iniciar e destruir a VM, isolar a rede. **Agente dentro da VM:** receber a amostra, executar com timeout, devolver os resultados. O transporte é por canal virtual (vsock), já que o README proíbe pastas compartilhadas. | libvirt/QEMU |
| 4b | `monitors` | Coletores dentro da VM: `strace -f -k -ttt`, eBPF (uprobes nos símbolos do placeholder), `auditd` e **cobertura** de instruções executadas. | strace, bpftrace, Intel PT / DynamoRIO / QEMU |
| 4c | `placeholder` | Gerar o código C a partir dos símbolos, com version script e SONAME. Compilar num container de toolchain, registrar o hash e aplicar a política de retorno inerte. | gcc, `ld` |
| 5 | `evidence` | Ler o strace e os erros do loader, extrair o código de saída, **diagnosticar** (falha do ambiente ou comportamento do binário) e montar o registro RUN-00X. | — |
| 5b | `context` | Juntar a desmontagem, a marcação `>>` de cobertura e as chamadas anotadas, ligadas às instruções pelo backtrace do `strace -k`. Também filtra funções sem candidatos e divide o contexto em segmentos com contagem de tokens. | angr/Capstone ou Ghidra, `tiktoken` |
| 6a | `llm` | Cliente com vários provedores (API e modelos locais), prompts versionados, conteúdo da amostra **delimitado como dado**, leitura de JSON, ensemble e registro de cada prompt e resposta para reprodutibilidade. | SDK do provedor |
| 6b | `verify` | Verificar os candidatos a ponto de decisão: o endereço existe, é desvio condicional, foi executado e tem um sucessor não executado. Corrige para o fim do bloco ou descarta. | — |
| 6c | `symbolic` | Carregar o angr com os placeholders e SimProcedures, explorar a partir dos candidatos verificados, extrair as restrições, verificar se o retorno de uma função controla um desvio e respeitar um orçamento de tempo e de estados. | angr, Claripy |
| 7 | `refine` | Comparar a execução nativa com a simbólica, atualizar o modelo, planejar a próxima execução (novo placeholder) e aplicar os **critérios de parada**. | — |
| 8a | `behavior` | Classificar eventos (arquivos, processos, rede, persistência), comparar o observado com o previsto e calcular a confiança. | — |
| 8b | `report` | Síntese pelo LLM em blocos com relatórios parciais, **verificador de citações**, recomendações para o analista e saída em Markdown e JSON. | — |

## Orquestração

| Módulo | Responsabilidade |
|---|---|
| `orchestrator` | Máquina de estados da pipeline: a ordem das etapas, o ciclo iterativo, o limite de iterações e a **retomada** depois de uma falha (cada etapa grava o próprio estado). |
| `cli` | Comandos como `malverse submit`, `run`, `status` e `report`. |

## Transversais

Não aparecem no diagrama, mas sem eles a pipeline não roda com segurança.

| Módulo | Por que é necessário |
|---|---|
| `policy` | Guardas de segurança no código: bloqueia a execução se a VM tiver rede, se o placeholder não for inerte ou se a amostra sair da área de quarentena. |
| `audit` | Registro rastreável de tudo: quem, quando, qual versão do modelo, qual prompt. Sustenta a regra "cada achado aponta sua evidência". |
| `corpus` (testes) | **Binários sintéticos benignos** que reproduzem cada cenário: lib ausente (`libexample.so`), `dlopen`/`dlsym`, checagem de arquivo, de variável de ambiente e de processo. Permitem desenvolver e testar **sem malware real**. Versionado como código-fonte + Makefile, nunca como binário. |
| `dataset` | Baixar amostras do MalwareBazaar direto para a quarentena (sempre compactadas e protegidas por senha) e filtrar por ELF, arquitetura e ligação dinâmica. |
| `infra` | Construir a imagem da VM (Packer ou script), o container de toolchain e a rede isolada. |

## Dependências entre módulos

```
schemas, storage, config, policy, audit           <- base de tudo
   │
samples → static → envmodel ←──────────────────────────┐
                      │                                │
          placeholder ┤                                │
                      ▼                                │
               sandbox + monitors → evidence → context │
                                                 │     │
                                   llm → verify → symbolic → refine
                                                              │
                                       behavior → report ←────┘ (quando parar)

orchestrator coordena todos; corpus testa todos
```

## Ordem de desenvolvimento sugerida

1. **`schemas` + `storage` + `samples` + `static`.** Nada disso executa malware.
2. **`corpus`**, com o primeiro binário sintético: um programa que exige `libexample.so`.
3. **`sandbox` + `monitors` (só strace) + `evidence`.** Isso chega à RUN-001 com diagnóstico.
4. **`envmodel` + `placeholder`.** Isso chega à RUN-002, com a chamada a `example_init()` registrada.
5. **`symbolic`**, ainda sem LLM, com alvos escolhidos de forma determinística (por exemplo, desvios logo depois de chamadas ao placeholder).
6. **`refine` + `orchestrator`.** Fecha o ciclo completo de ponta a ponta no corpus sintético.
7. **`context` + `llm` + `verify`**, com a pré-seleção pelo LLM. Dá para comparar com e sem LLM, um experimento útil para o artigo.
8. **`behavior` + `report`.**
9. **`dataset`**, e só então amostras reais.

O ciclo inteiro funciona **sem LLM** até o passo 6. Isso confirma que o LLM é apoio, não dependência, e cria uma linha de base para medir quanto ele ajuda.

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
