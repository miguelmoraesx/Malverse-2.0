# MalVerse 2.0

Framework híbrido para analisar binários Linux suspeitos (ELF), combinando **execução nativa em ambiente isolado**, **execução simbólica com o [angr](https://angr.io/)** e um **modelo do ambiente Linux** que é refinado a cada iteração. Um LLM auxilia em pontos delimitados do fluxo: pré-selecionar os pontos de decisão que a execução simbólica deve investigar e redigir os relatórios. O LLM não altera o ambiente nem a execução, e toda saída dele é verificada por componentes determinísticos.

> **Status:** o MVP está implementado: execução com `strace` sem rede, registro em SQLite, evidências e modelo de ambiente com proveniência e versões, CLI e interface web. Ele roda **apenas um corpus sintético benigno**. A arquitetura completa, descrita a partir de [Objetivo](#objetivo), é a proposta da pesquisa e ainda pode mudar.

## MVP atual: como funciona e como rodar

O MVP prova o funcionamento essencial: **executar, observar, registrar com proveniência e ver o conhecimento sobre o ambiente evoluir a cada execução**. No começo não sabemos quase nada sobre o binário; cada run revela um pouco mais.

```
compilar corpus → registrar amostra → executar → coletar evidências → atualizar o modelo
                                          ↑                                   │
                                          └──── você muda o ambiente ←────────┘
```

O guia completo (conceitos, comandos, interface, banco, segurança, testes e solução de problemas) está em **[`docs/mvp-guia.md`](docs/mvp-guia.md)**.

### Comparar execuções e acompanhar o aprendizado

É possível testar o ciclo sem compilar ou executar um ELF. Os dois JSONs abaixo criam um cenário simulado separado das amostras nativas.

```bash
uv run malverse import-run corpus/traces/ausente.json
uv run malverse import-run corpus/traces/presente.json
uv run malverse metrics sim-config
uv run malverse history sim-config '<env>/config.conf' --attribute existência
uv run malverse compare sim-config RUN-001 RUN-002
```

O [guia de aprendizado](docs/aprendizado.md) explica as métricas, as contradições entre premissas e observações, o formato dos traces e a exportação em JSON.

### O que ele faz

1. **Registra** um ELF: SHA256 e cópia somente leitura. Registrar não executa.
2. **Executa** com `strace`, sem rede (`unshare -Un`), com timeout. A árvore de processos inteira morre no final, em qualquer situação. Só executa o que está na **lista permitida**, ou seja, o corpus compilado pela própria ferramenta.
3. **Guarda** a execução (RUN-001, RUN-002…) e cada linha do trace no SQLite, com o comando exato, o hash executado e as versões das ferramentas.
4. **Coleta evidências** do trace: arquivos procurados, lidos e escritos; bibliotecas; processos; conexões; consultas ao sistema. Cada evidência aponta para as linhas do trace de onde saiu.
5. **Atualiza o modelo de ambiente** com fatos e a proveniência de cada um: *observado*, *assumido*, *sugerido pela execução simbólica* (por enquanto simulado) e *desconhecido*. Uma nova **versão do modelo** só nasce quando algo é aprendido.
6. **Diagnostica** cada execução sem confundir falha do ambiente com comportamento do binário.
7. **Mostra tudo** pela CLI ou por uma interface web local (`malverse serve`), sobre o mesmo banco.

### Exemplo: o binário que "aprende" sobre o ambiente

| Passo | O que acontece | Modelo |
|---|---|---|
| — | Nada executado ainda | **v0**: vazio |
| RUN-001 | `config_check` procura `config_check.conf`, não acha e sai com 2 | **v1**: arquivo *ausente* (observado), conteúdo *desconhecido* |
| `env set` | O analista cria o arquivo | **v2**: arquivo *presente* (assumido) |
| RUN-002 | O binário lê o arquivo, grava `output.txt` e sai com 0 | **v3**: *presente* e *lido* (observado), `output.txt` escrito |
| RUN-003 | Mesmo comportamento | Nenhuma versão nova (um dos sinais de parada) |

### Requisitos

| Dependência | Uso | Testado com |
|---|---|---|
| Linux x86_64 | | Ubuntu, kernel 7.0 |
| Python ≥ 3.12 | o MalVerse | 3.14 |
| [`uv`](https://docs.astral.sh/uv/) | ambiente e dependências Python | 0.14 |
| `strace` com `--kill-on-exit` | registro das syscalls | 6.19 |
| `unshare` (util-linux) com *user namespaces* sem privilégio | execução sem rede | 2.41 |
| `cc` (gcc ou clang) e `make` | compilar o corpus | gcc 15, make 4.4 |

- **Em tempo de execução, não há dependências Python:** só a biblioteca padrão.
- **De desenvolvimento:** `pytest` e `ruff`, instalados pelo `uv sync`.
- **A interface web** é HTML, CSS e JavaScript puros, sem build.

### Instalação

```bash
sudo apt install strace util-linux build-essential python3   # Ubuntu/Debian
pipx install uv                                               # ou: curl -LsSf https://astral.sh/uv/install.sh | sh
git clone git@github.com:miguelmoraesx/Malverse-2.0.git && cd Malverse-2.0
uv sync
unshare -Un true && echo "isolamento de rede OK"
```

### Como rodar

```bash
uv run malverse corpus build                                   # compila o corpus e libera os hashes
ID=$(uv run malverse submit data/corpus/config_check | cut -d' ' -f1)
uv run malverse run $ID                                        # RUN-001  completed  exit=2
uv run malverse show $ID RUN-001                               # diagnóstico e versão do modelo
uv run malverse model $ID                                      # o que já sabemos (v1)
uv run malverse env set config_check.conf --text "modo=teste"  # muda o ambiente (v2)
uv run malverse run $ID                                        # RUN-002  completed  exit=0  (v3)
uv run malverse model $ID --version 1                          # versões antigas continuam consultáveis
uv run malverse simulate $ID                                   # fatos simulados da execução simbólica
uv run malverse serve                                          # interface web em http://127.0.0.1:8765
uv run pytest -q
```

Os dados ficam em `./data/` (ou em `$MALVERSE_HOME`), fora do Git.

### Comandos

| Comando | O que faz |
|---|---|
| `malverse corpus build` | compila `corpus/*.c` e substitui a lista permitida |
| `malverse submit <arquivo>` | registra uma amostra (não executa) |
| `malverse run <id> [--timeout S]` | executa, coleta evidências e atualiza o modelo |
| `malverse show <id> [RUN-NNN]` | mostra a amostra e as runs, ou os detalhes de uma run |
| `malverse model <id> [--version N] [--noise] [--real]` | mostra o modelo de ambiente e o que é novo em cada versão |
| `malverse env set/rm/ls` | gerencia o ambiente simulado (`data/env/`) |
| `malverse import-run <arquivo.json>` | importa uma execução virtual, sem executar um ELF |
| `malverse metrics <id> [RUN-NNN]` | calcula novos fatos, confirmações, alterações, contradições, lacunas e evidências |
| `malverse history <id> <sujeito>` | mostra cada afirmação e as linhas de origem |
| `malverse compare <id> RUN-A RUN-B` | compara as evidências de duas execuções da mesma amostra |
| `malverse simulate <id>` | carrega os fatos simulados de `corpus/simulado/` |
| `malverse serve [--port N]` | abre a interface web local |

### Segurança

> **O executor local não é sandbox.** O `unshare -Un` corta só a rede; o binário roda com o seu usuário e enxerga os seus arquivos.

Por isso, só o corpus sintético benigno executa, e **nenhuma amostra real roda antes de a VM existir**. Um ELF enviado pela interface é registrado, mas a execução é recusada.

A interface web escuta só em `127.0.0.1`, exige um token por sessão e mostra a saída dos binários como texto, nunca como HTML.

### Documentação do MVP

| Documento | Conteúdo |
|---|---|
| [`docs/mvp-guia.md`](docs/mvp-guia.md) | guia completo: instalação, conceitos, comandos, interface, banco, testes, solução de problemas |
| [`docs/mvp0-arquitetura.md`](docs/mvp0-arquitetura.md) | arquitetura e pipeline da execução, com diagramas |
| [`docs/mvp1-modelo.md`](docs/mvp1-modelo.md) | evidências, fatos, proveniência e versões, com diagramas |
| [`docs/mvp.md`](docs/mvp.md) | decisões, modelo de ameaça, revisões e limites conhecidos |
| [`docs/modulos.md`](docs/modulos.md) | plano de todos os módulos do framework completo |

O MVP ainda **não tem** análise estática, angr de verdade, bibliotecas placeholder, ciclo automático, LLM nem VM. Esses são os próximos passos da arquitetura descrita abaixo.

## Objetivo

Entender o que um binário ELF **precisa** para executar, **como se comporta** e **o que pressupõe** sobre o ambiente em que roda: bibliotecas, arquivos, processos, serviços e configurações do sistema. Os achados são documentados em um relatório rastreável, em que cada afirmação aponta a evidência que a sustenta.

O MalVerse 2.0 não é um detector nem um classificador de malware. Decidir se uma amostra é maliciosa não é o objetivo. O objetivo é identificar seus requisitos de execução, suas premissas sobre o ambiente e suas atividades suspeitas.

## Contexto

O projeto parte das questões de pesquisa discutidas no artigo [Malware MultiVerse](https://arxiv.org/abs/2109.06127), que descreve o MalVerse original. O artigo é utilizado exclusivamente como referência científica.

O MalVerse 2.0 será uma implementação independente, desenvolvida do zero com tecnologias atuais. O repositório e o código da implementação original não serão usados como base de desenvolvimento, pois suas dependências e decisões de implementação estão desatualizadas.

## Visão geral

O framework combina três abordagens que **trocam informações entre si**, em vez de operar como ferramentas independentes:

1. **Execução nativa:** observa o que o programa realmente faz em uma VM Linux isolada.
2. **Execução simbólica:** usa o angr para examinar a lógica do programa, suas condições e dependências de dados.
3. **Modelo de ambiente:** mantém uma representação do ambiente Linux que o programa espera e registra o que é conhecido, o que falta e o que é incerto.

A característica central é ser **iterativo**. Os resultados da execução nativa orientam a análise simbólica, os dois atualizam o modelo de ambiente, e o modelo atualizado prepara a próxima execução controlada.

Um LLM atua como **apoio** entre essas abordagens (ver [Papel do LLM](#papel-do-llm)). Ele prioriza onde a execução simbólica deve olhar, o que reduz a explosão de caminhos, e ajuda a redigir os relatórios. Quem decide e valida são sempre os componentes determinísticos.

## Arquitetura

```
BINÁRIO ELF
    |
    v
1. Gerenciador de amostras    ID, SHA256, metadados, histórico de execuções
    |
    v
2. Análise estática           formato ELF, símbolos, dependências, seções, strings
    |
    v
3. Modelo de ambiente  <---------------------------------------------+
    |                                                                |
    v                                                                |
4. Execução nativa            VM isolada: syscalls, arquivos,        |
    |                         processos, rede, erros                 |
    v                                                                |
5. Coletor de evidências      logs, erros, comportamento, saída,     |
    |                         cobertura do código executado          |
    v                                                                |
6. Execução simbólica (angr)  [LLM] pré-seleção de alvos;            |
    |                         caminhos, condições de desvio,         |
    v                         dependências de dados, checagens       |
                              de ambiente                            |
7. Refinamento do modelo      compara achados, identifica lacunas,   |
    |                         versiona o modelo                      |
    v                                                                |
   Validação  --- mais análise necessária? --- SIM ------------------+
    |
   NÃO
    v
8. Análise de comportamento   atos suspeitos, estágios, confiança
    |                         [LLM] síntese e redação do relatório
    v
RELATÓRIO FINAL
```

Os pontos marcados com **[LLM]** são os únicos em que um modelo de linguagem participa. Ele não é um componente à parte: atua **dentro** de dois componentes já existentes, e em ambos a saída é verificada por código determinístico.

### Componentes

1. **Gerenciador de amostras:** atribui um ID único, calcula o SHA256, registra os metadados do arquivo e mantém o histórico de execuções da amostra. A amostra original nunca é alterada.
2. **Análise estática:** examina o binário sem executá-lo, com ferramentas como LIEF, `readelf`, `objdump` e `strings`. Identifica arquitetura e formato, símbolos importados e exportados, bibliotecas compartilhadas exigidas (`DT_NEEDED`), seções ELF e strings relevantes. Essa etapa produz o modelo de ambiente inicial.
3. **Modelo de ambiente:** representação versionada do ambiente que o programa espera (detalhada na seção [Modelo de ambiente](#modelo-de-ambiente)).
4. **Execução nativa:** executa o binário em uma VM Linux descartável e fortemente isolada. O monitoramento parte do `strace` e pode ser complementado por eBPF e `auditd`. Registra chamadas de sistema, acesso a arquivos, criação de processos, tentativas de comunicação de rede, erros de execução e informações de término. Também registra a **cobertura** (quais instruções foram executadas), que delimita onde podem estar os pontos de decisão.
5. **Coletor de evidências:** organiza o que foi observado em registros estruturados por execução. Exemplo:

   ```
   EXECUÇÃO: RUN-001
   Amostra:  sample_001

   Observado:
     - O executável iniciou.
     - O loader dinâmico reportou uma dependência ausente.
     - O processo terminou com erro.

   Evidências: trace de syscalls, erro do loader, código de saída
   Status:     execução incompleta; dependência ausente identificada
   ```

   Essa etapa faz o **diagnóstico da execução**. Ela verifica arquitetura, dependências, disponibilidade de bibliotecas compartilhadas (`.so`), incompatibilidades com o ambiente, falhas de inicialização e *crashes*, e distingue limitações do ambiente de análise dos comportamentos efetivamente apresentados pelo binário. Execuções incompletas e evidências que não puderam ser coletadas são registradas, sem transformar ausência de observação em ausência de comportamento.
6. **Execução simbólica:** usa o angr e o Claripy nos trechos de código ligados às dependências e condições não resolvidas pela execução nativa. Ela não percorre o programa inteiro, o que também limita a explosão de caminhos. Funciona em dois passos:
   - **Pré-seleção de alvos (assistida por LLM):** um *ponto de decisão* é um desvio condicional executado que tem um caminho não executado e que pode estar escondendo comportamento (por exemplo, `if (dlopen(...) == NULL) exit(1)`). Um passo determinístico monta um contexto unificado: código desmontado, endereços executados marcados e cada syscall/chamada de biblioteca com seus argumentos e retorno ao lado da instrução que a originou. O LLM devolve pontos de decisão candidatos ranqueados. Uma verificação determinística descarta ou corrige os inválidos (detalhes em [Papel do LLM](#papel-do-llm)).
   - **Análise com o angr:** os candidatos verificados são analisados em ordem de prioridade. O angr analisa funções relevantes, condições de desvio, dependências de dados, uso de valores de retorno e checagens envolvendo arquivos, variáveis de ambiente e propriedades do sistema.
   Os achados simbólicos são **evidência analítica**. Eles não provam que um comportamento ocorreria na execução nativa.
7. **Refinamento e validação do modelo:** compara as observações nativas com os achados simbólicos, identifica o que permanece desconhecido, atualiza as premissas e gera uma nova versão do modelo. A validação confronta o modelo atualizado com novas observações. Exemplo:
   - *execução nativa:* uma dependência foi reportada como ausente;
   - *análise estática:* o executável importa funções dessa dependência;
   - *execução simbólica:* o código chamador usa o valor de retorno em uma condição;
   - *modelo de ambiente:* a dependência está ausente e sua semântica é desconhecida;
   - *resultado:* a dependência e seu comportamento desconhecido são registrados como requisito do ambiente.
8. **Análise de comportamento:** consolida as evidências em uma análise compreensível. Cobre comportamento de execução, atividade em arquivos, processos e rede, dependências de ambiente, operações suspeitas e **diferenças entre o comportamento observado e o previsto**. Atribui um nível de confiança a cada achado. O LLM redige a síntese e o relatório, e um verificador determinístico confere as citações. Sugestões do LLM sobre como ativar comportamentos ainda escondidos entram no relatório como **recomendações para o analista**, sem aplicação automática.

## Modelo de ambiente

O modelo de ambiente é um dos componentes centrais da pesquisa. Ele representa o ambiente Linux que o programa pode esperar:

```
MODELO DE AMBIENTE
|
+-- Bibliotecas
|     +-- disponíveis / ausentes
|     +-- funções importadas
|     +-- semântica de funções desconhecida
|
+-- Sistema de arquivos
|     +-- arquivos existentes / esperados
|     +-- arquivos de configuração
|
+-- Processos
|     +-- em execução / condições esperadas
|
+-- Serviços
|     +-- disponíveis / esperados
|
+-- Propriedades do sistema
      +-- variáveis de ambiente
      +-- informações do kernel
      +-- configuração do sistema
```

Cada fato do modelo registra sua **proveniência**, distinguindo:

- o que foi **observado** na execução nativa;
- o que a **execução simbólica sugere**;
- o que foi **assumido**;
- o que permanece **desconhecido**.

O modelo é versionado. Cada execução registra a versão do modelo que usou.

## Fluxo

```
INÍCIO
  |
  v
Calcular hash e registrar a amostra
  |
  v
Análise estática
  |
  v
Criar o modelo de ambiente inicial
  |
  v
Iniciar a VM isolada (a partir do snapshot)
  |
  v
Execução nativa  <-------------------------------------------+
  |                                                          |
  v                                                          |
Coletar evidências e diagnosticar a execução                 |
  |                                                          |
  v                                                          |
A execução terminou normalmente?                             |
  |-- SIM --> analisar término e evidências coletadas --+    |
  |                                                     |    |
  |-- NÃO / INCOMPLETA                                  |    |
  v                                                     |    |
Identificar dependências e condições não resolvidas     |    |
  |                                                     |    |
  v                                                     |    |
Analisar o código relevante com o angr                  |    |
  ([LLM] pré-seleciona os alvos; verificação            |    |
   determinística filtra e corrige)                     |    |
  |                                                     |    |
  v                                                     |    |
Comparar achados simbólicos com observações nativas     |    |
  |                                                     |    |
  v                                                     |    |
Atualizar e validar o modelo de ambiente                |    |
  |                                                     |    |
  v                                                     |    |
Mais análise necessária? -- SIM -----------------------------+
  |                                                     |
  NÃO                                                   |
  v                                                     |
Consolidar as evidências  <-----------------------------+
  |
  v
Análise de comportamento e relatório final
([LLM] redige; citações verificadas)
  |
  v
FIM
```

## Exemplo: biblioteca ausente

Considere um executável hipotético `sample_001`, que depende de uma biblioteca fictícia `libexample.so`.

1. **Análise estática:** o binário exige `libexample.so`, que não existe no ambiente de análise. A dependência ausente é registrada.
2. **Primeira execução (RUN-001):** a execução falha porque o loader dinâmico não encontra `libexample.so`. Status: falha no carregamento de bibliotecas.
3. **Placeholder instrumentado:** o framework gera uma biblioteca mínima que:
   - oferece a interface exigida (nome da biblioteca e símbolos);
   - registra quais funções exportadas são invocadas e com quais argumentos;
   - tem comportamento **inerte e *fail-closed***;
   - **não implementa** a funcionalidade da biblioteca original.

   O placeholder é compilado como artefato de teste, e sua versão (e hash) é registrada.
4. **Segunda execução (RUN-002):** o executável alcança a interface da biblioteca. A instrumentação registra a chamada a `example_init()` e seus argumentos. A função responde de forma inerte.
5. **Análise com o angr:** o LLM recebe o código chamador com as instruções executadas marcadas e a chamada a `example_init()` anotada, e aponta o desvio que depende do retorno como ponto de decisão candidato. Depois da verificação, o framework examina esse trecho com o angr. Ele verifica onde a função é chamada, como os argumentos são construídos, onde o retorno é armazenado e quais desvios dependem dele. Achado simbólico: *o retorno de `example_init()` influencia um desvio condicional; a semântica real da função é desconhecida.* O framework **não presume** a implementação correta nem o valor de retorno pretendido.
6. **Atualização:** o placeholder e o modelo são atualizados com a nova informação de interface. O placeholder continua inerte, e a relação simbólica entre o retorno e o fluxo de controle é registrada.
7. **Repetição:** o ciclo continua na sequência execução nativa → coleta de evidências → análise simbólica → atualização do modelo → placeholder instrumentado → próxima execução controlada.
8. **Relatório de dependência:**

   ```
   AMOSTRA:    sample_001
   BIBLIOTECA: libexample.so

   FUNÇÕES DESCOBERTAS:
     1. example_init()
        - invocação observada; argumentos registrados
        - retorno usado pelo chamador; dependências do retorno identificadas
        - semântica real desconhecida
     2. environment_check()
        - interface identificada; status de invocação registrado
        - relações com o chamador em análise

   FONTES DE EVIDÊNCIA: análise estática, execução nativa,
                        placeholder instrumentado, execução simbólica

   STATUS FINAL: interface da biblioteca parcialmente compreendida;
                 funcionalidade desconhecida requer análise adicional
   ```

### Contribuição da pesquisa

A contribuição principal é o **processo iterativo de descoberta**. A cada iteração, o framework aprende progressivamente:

- quais bibliotecas o executável exige;
- quais funções espera que essas bibliotecas forneçam;
- quais funções são efetivamente invocadas e com quais argumentos;
- como os valores de retorno influenciam a lógica do programa;
- quais condições de fluxo de controle dependem do comportamento das bibliotecas;
- quais partes da interface permanecem desconhecidas.

Os requisitos de dependência do executável são aprendidos por observação repetida e análise simbólica, sem pressupor que o ambiente Linux necessário seja conhecido de antemão.

## Papel do LLM

O uso do LLM segue o [LUMEN](https://fabianmonrose.github.io/papers/Lumen26.pdf) (Valakuzhy et al.) e o estudo anterior do mesmo grupo, [Understanding LLMs Ability to Aid Malware Analysts in Bypassing Evasion Techniques](https://blough.ece.gatech.edu/research/papers/icmi24.pdf) (Yong Wong et al., ICMI 2024). Os dois trabalhos mostram que:

- usado de forma ingênua, um LLM erra ao localizar o código que esconde comportamento. No exemplo do LUMEN, foram 83 respostas sem acerto, várias apontando instruções que nem são desvios ou que nunca foram executadas;
- o desempenho melhora muito quando **ferramentas determinísticas preparam o contexto e verificam a saída**, e quando o papel do LLM é **estreito e não agêntico**;
- o LLM lida melhor que o angr com laços, propagação de dados por arquivos ou pelo SO e valores que dependem de conhecimento externo, pontos em que a execução simbólica tem dificuldade. No benchmark de *logic bombs* de Xu et al., o GPT-4o acionou 29 de 56 e o angr, 20 de 56. Em compensação, o LLM inventa premissas, e por isso a resposta precisa ser validada por execução.

O LUMEN usa o LLM **no lugar** da exploração de caminhos. O MalVerse 2.0 usa o LLM **para direcionar** a execução simbólica. O LLM prioriza os pontos de decisão, e o angr analisa com precisão só esses pontos.

### Princípios

Adaptados dos cinco princípios do LUMEN:

1. **Ferramentas de domínio primeiro:** desmontagem, traces e cobertura vêm de ferramentas determinísticas, e o LLM nunca analisa o binário bruto.
2. **Contexto curado:** o LLM recebe só o que é relevante para a tarefa, com as fontes já cruzadas.
3. **Saídas diversas:** vários modelos e várias respostas reduzem o impacto de alucinações.
4. **Escopo reduzido e não agêntico:** o fluxo é fixo. O LLM não escolhe ferramentas nem decide os próximos passos da análise.
5. **Verificação em camadas:** primeiro a consistência da resposta com a entrada, depois a confirmação por reexecução.

### Onde o LLM entra, fase por fase

| Fase | LLM? | Função do LLM | Controle determinístico |
|---|---|---|---|
| 1. Gerenciador de amostras | Não | — | Tudo |
| 2. Análise estática | Não | — | Tudo |
| 3. Modelo de ambiente | Não | — | Tudo |
| 4. Execução nativa | Não | — | Tudo |
| 5. Coletor de evidências | Não | — | Coleta, diagnóstico e **síntese do contexto** para o componente 6 |
| 6. Execução simbólica: pré-seleção | **Sim** | Ranquear pontos de decisão candidatos e justificar | Verificar, corrigir ou descartar os candidatos |
| 6. Execução simbólica: angr | Não | — | Analisa os candidatos verificados |
| 7. Refinamento e validação | Não | — | Atualização do modelo, placeholder, reexecução e critérios de parada |
| 8. Análise de comportamento e relatório | **Sim** | Sintetizar, redigir e recomendar ativações ao analista | Verificar se toda citação existe e corresponde ao achado |

### Componente 6: pré-seleção de alvos do angr

**Entrada:** um contexto unificado, no estilo da Listing 1 do LUMEN, montado pelo coletor de evidências:

```
>>0040119a: call   dlopen
    CALL: dlopen("libexample.so", RTLD_NOW)  RETURN: NULL
>>004011a0: test   rax, rax
>>004011a3: je     0x4011c0          <- executado; caminho não executado
  004011a5: call   example_init       (nunca executado)
>>004011c0: mov    edi, 1
>>004011c5: call   exit
```

- `>>` marca as instruções que foram executadas na execução nativa.
- Cada syscall ou chamada de biblioteca aparece com argumentos e retorno logo depois da instrução que a originou. A ligação é feita pelo endereço de retorno na pilha, por exemplo com `strace -k`.
- Funções sem nenhum desvio candidato (executado e com um caminho não executado) são descartadas para economizar tokens. No LUMEN isso reduziu o uso de tokens em cerca de 90%.
- Se o contexto não couber, as funções são agrupadas em segmentos (*bin packing first-fit*), cada segmento vira uma consulta, e os resultados são agregados pela confiança.

**Prompt:** o prompt de sistema traz as instruções fixas, com persona de analista e raciocínio passo a passo. A mensagem do usuário traz o contexto do segmento. Temperatura 0.

**Saída:** JSON com quatro campos por candidato:

```json
{ "endereco": "0x4011a3",
  "proposito": "aborta se libexample.so não carregar",
  "confianca": 9,
  "justificativa": "o retorno de dlopen é testado e o caminho falso chama exit" }
```

**Verificação determinística:**
- O endereço precisa existir na entrada.
- Se apontar para uma instrução que não é desvio, é corrigido para o desvio condicional no fim do mesmo bloco básico.
- O desvio precisa ter sido **executado** e ter um sucessor **não executado**.
- Candidatos que não passam são descartados.
- Os que passam viram alvos do angr, na ordem de confiança.
- O candidato em si **não entra no modelo de ambiente**. Só o resultado do angr entra, como "sugerido pela execução simbólica". Assim o modelo mantém as quatro categorias de proveniência, e o palpite do LLM nunca se mistura com evidência.

### Componente 8: síntese e relatório

O LLM resume as evidências, explica as relações entre os achados e redige os relatórios parciais e o final. Todo achado precisa apontar a evidência que o sustenta: linha do log, registro da execução, resultado do angr ou fato do modelo. Um verificador determinístico confere se cada citação existe.

O relatório também pode trazer **recomendações de ativação para o analista**: o que mudar no ambiente para revelar um comportamento que continua escondido, como criar um arquivo esperado ou passar um argumento. Elas aparecem separadas dos achados, marcadas como hipótese do LLM, e **nunca são aplicadas automaticamente**. As mudanças no ambiente do ciclo continuam vindo só do refinamento determinístico (placeholder e achados do angr).

O LUMEN relata dois riscos que essas recomendações devem considerar:
- **Forçar o desvio sem tratar a causa** faz a execução avançar e falhar logo depois. Isso acontece, por exemplo, quando a causa real é uma dependência ausente.
- **Vários pontos de decisão em sequência** que exigem mudanças independentes no ambiente tornam a ativação difícil. É mais um motivo para o ciclo iterativo do MalVerse, que trata uma condição por vez.

### Controle de contexto

Os logs são pré-processados (remoção de ruído) e divididos em blocos antes do envio ao LLM. Quando o contexto se aproxima do limite, o LLM fecha o relatório parcial e uma nova rodada começa levando o resumo acumulado.

### Escolha dos modelos

O LUMEN comparou 12 modelos. A combinação dos três melhores acionou comportamento em 15 de 22 amostras. O melhor modelo sozinho acionou 11. Modelos de pesos abertos (por exemplo, Qwen3 Coder) também tiveram bom desempenho e podem rodar localmente, o que evita enviar dados de amostras para terceiros. A definição dos modelos do MalVerse está em aberto.

## Critérios de parada e completude

O ciclo de análise termina quando ocorre uma destas condições:

- a execução nativa terminou e não há dependências ou condições não resolvidas a investigar;
- uma iteração não produziu fatos novos no modelo de ambiente;
- o número máximo de iterações foi atingido (para evitar loops).

O relatório é considerado completo quando:

- todas as evidências coletadas foram processadas;
- o relatório cobre arquivos, processos, rede e persistência (mesmo que a resposta seja "nada observado");
- o diagnóstico, as limitações e as interrupções da execução foram registrados;
- os requisitos de ambiente descobertos e os pontos que permanecem desconhecidos estão documentados;
- cada achado aponta a evidência que o sustenta.

A completude se refere ao processamento e à documentação das evidências disponíveis, não à garantia de que todos os comportamentos possíveis do binário foram observados.

## Escopo

- Alvo inicial: binários Linux (ELF).

## Dataset

O [MalwareBazaar](https://bazaar.abuse.ch/) é uma possível fonte de amostras para os experimentos. Nesta fase inicial, serão considerados binários Linux no formato ELF.

Os critérios de seleção devem levar em conta o tipo de ligação dos binários. Parte relevante do malware para Linux é ligada estaticamente, e nesses binários o cenário de biblioteca ausente não ocorre. Para avaliar a contribuição principal, o dataset precisa incluir amostras ligadas dinamicamente ou que carreguem bibliotecas em tempo de execução (`dlopen`).

A quantidade de amostras, as famílias de malware e os critérios definitivos de seleção ainda serão definidos durante o desenvolvimento da pesquisa.

## Segurança

**A execução nativa roda o binário de verdade.** Trate toda amostra como perigosa.

- Rode somente em uma VM descartável, com snapshot, restaurada após cada execução.
- Sem acesso à rede real. Container sozinho não é isolamento suficiente.
- Sem pastas compartilhadas ou credenciais dentro da VM.
- Não versione amostras de malware neste repositório.
- A amostra original nunca é modificada. Toda execução usa uma cópia.
- **Comportamento desconhecido permanece modelado como desconhecido ou inerte.** O framework não gera substitutos funcionais de bibliotecas nem qualquer artefato que habilite capacidades adicionais do malware. Placeholders apenas expõem a interface, registram chamadas e respondem de forma inerte.
- Trate os logs, as strings e o código desmontado como dados não confiáveis: o malware pode plantar texto para enganar o LLM (*prompt injection*). Por isso:
  - o conteúdo vindo da amostra entra no prompt delimitado e marcado como dado, nunca como instrução;
  - toda saída do LLM é **candidata** e passa por verificação determinística;
  - o LLM nunca executa comandos nem altera o ambiente; recomendações de ativação vão só para o relatório.

## Questões em aberto

- **Resposta inerte do placeholder:** qual valor as funções retornam (por exemplo, 0, -1 ou `NULL`) e se esse valor é fixo ou pode variar entre iterações para observar outros caminhos.
- **Captura de chamadas:** dentro do placeholder ou por fora do processo (por exemplo, uprobes via eBPF), o que é mais resistente a interferência da amostra.
- **Arquiteturas e formatos:** se a primeira versão cobre apenas x86-64 com ligação dinâmica ou também binários estáticos, ARM/MIPS e empacotados (UPX).
- **Formato dos dados:** esquema das evidências, dos fatos do modelo de ambiente e dos artefatos placeholder.
- **Cobertura de instruções executadas no Linux:** o LUMEN usa um "LBR por software" com breakpoints no Windows. No Linux, as opções incluem Intel PT (`perf`), DynamoRIO (`drcov`), modo usuário do QEMU ou breakpoints via `ptrace`. A escolha afeta o custo e a detectabilidade.
- **Forçar desvios:** o LUMEN pode forçar o caminho oposto num ponto de decisão com um depurador. Falta decidir se o MalVerse permite isso, que não trata a causa e pode liberar comportamento que o ambiente não liberaria.
- **Modelos e ensemble:** quais LLMs usar, quantos combinar e se haverá modelos de pesos abertos rodando localmente.
- **Desmontagem para o contexto:** angr, Ghidra ou outra ferramenta, e se o contexto vai incluir código descompilado, que ajudou o LLM no estudo do ICMI'24.
- **Formato do relatório.**

## Referências para estudo

### Análise de malware

- [Malware MultiVerse](https://arxiv.org/abs/2109.06127) (Botacin e Grégio, 2021): artigo original do MalVerse e referência científica para este projeto.
- [A Survey on Automated Dynamic Malware-Analysis Techniques and Tools](https://sites.cs.ucsb.edu/~chris/research/doc/acmsurvey12_dynamic.pdf) (Egele et al., 2012): panorama da análise dinâmica.
- [Understanding Linux Malware](https://www.s3.eurecom.fr/docs/oakland18_cozzi.pdf) (Cozzi et al., 2018): estudo em larga escala de malware para Linux. **Sugestão de primeira leitura.**

### Syscalls e strace

- [A Sense of Self for Unix Processes](https://people.scs.carleton.ca/~soma/pubs/forrest-ieeesp96.pdf) (Forrest et al., 1996): sequências de syscalls como assinatura de comportamento.
- [System Calls for Malware Detection and Classification](https://arxiv.org/abs/2506.01412) (Gond e Mohapatra, 2025): revisão do uso de syscalls em detecção de malware.

### Sandboxes e evasão

- [Malware Dynamic Analysis Evasion Techniques: A Survey](https://arxiv.org/pdf/1811.01190) (Afianian et al., 2018): técnicas de evasão da análise dinâmica.
- [Comparing Malware Evasion Theory with Practice](https://usenix.org/system/files/soups2024-yong-wong.pdf) (Yong Wong et al., 2024): pesquisa sobre evasão comparada à prática dos analistas.

### Execução simbólica e angr

- [A Survey of Symbolic Execution Techniques](https://arxiv.org/pdf/1610.00502) (Baldoni et al., 2018): conceitos e limitações.
- [(State of) The Art of War: Offensive Techniques in Binary Analysis](https://sites.cs.ucsb.edu/%7Evigna/publications/2016_SP_angrSoK.pdf) (Shoshitaishvili et al., 2016): artigo que apresenta o angr.

### LLMs aplicados

- [LUMEN: A Systems Approach to LLM-Guided Activation of Hidden Behaviors in Malware](https://fabianmonrose.github.io/papers/Lumen26.pdf) (Valakuzhy et al.): LLM com contexto curado e verificação em camadas para localizar pontos de decisão e ativar comportamento escondido. **Base do papel do LLM neste projeto.** Código: [lumen-sandbox](https://github.com/kvalakuzhy-gatech/lumen-sandbox).
- [Understanding LLMs Ability to Aid Malware Analysts in Bypassing Evasion Techniques](https://blough.ece.gatech.edu/research/papers/icmi24.pdf) (Yong Wong et al., ICMI 2024): primeira comparação entre LLM e angr para contornar evasões.

- [MaLAware](https://arxiv.org/html/2504.01145v1) (2025): LLMs para explicar o comportamento de malware a partir de relatórios do Cuckoo Sandbox.
- [Context Contamination in LLM Analysis of Network Security Logs](https://arxiv.org/pdf/2607.14493) (2026, preprint): *prompt injection* em análise de logs com LLM.

## Próximos passos

O planejamento dos módulos de código, das dependências entre eles e da ordem de desenvolvimento está em [`docs/modulos.md`](docs/modulos.md).

- [ ] Estudar artigos que formam a base da pesquisa (em paralelo com a montagem do ambiente):
  - análise de malware, estática e dinâmica;
  - chamadas de sistema do Linux e `strace`;
  - sandboxes e técnicas de evasão de malware;
  - execução simbólica e angr, incluindo limitações como a explosão de caminhos;
  - ligação dinâmica no Linux (loader, `DT_NEEDED`, versionamento de símbolos, `dlopen`);
  - uso de LLMs em análise de malware e de logs, incluindo alucinação e *prompt injection*.
- [x] MVP: execução com `strace` sem rede, SQLite, evidências e modelo de ambiente com proveniência e versões, CLI e interface web (ver [MVP atual](#mvp-atual-como-funciona-e-como-rodar))
- [ ] Definir o esquema de dados. Evidências e fatos do modelo de ambiente: feito no MVP. Artefatos placeholder: falta.
- [x] Implementar o gerenciador de amostras
- [ ] Implementar a análise estática
- [ ] Montar a sandbox
- [x] Coletar os primeiros logs com `strace` (corpus sintético)
- [ ] Definir os critérios de seleção do dataset
- [x] Implementar o coletor de evidências e o diagnóstico da execução (primeira versão, sobre `strace`)
- [ ] Implementar o gerador de placeholders instrumentados
- [ ] Implementar a síntese de contexto (desmontagem + cobertura + syscalls/chamadas ligadas às instruções)
- [ ] Implementar a pré-seleção de alvos do angr com LLM e a verificação determinística
- [ ] Integrar o angr à análise das dependências não resolvidas
- [ ] Implementar o refinamento e a validação do modelo de ambiente
- [ ] Definir o LLM e o formato do relatório
