# MalVerse 2.0

Framework híbrido para analisar binários Linux suspeitos (ELF), combinando **execução nativa em ambiente isolado**, **execução simbólica com o [angr](https://angr.io/)** e um **modelo do ambiente Linux** que é refinado a cada iteração. Um LLM apoia a síntese e a redação dos relatórios.

> **Status:** projeto em fase inicial. A arquitetura abaixo é a proposta e ainda pode mudar.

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
5. Coletor de evidências      logs, erros, comportamento, saída      |
    |                                                                |
    v                                                                |
6. Execução simbólica (angr)  caminhos, condições de desvio,         |
    |                         dependências de dados, checagens       |
    v                         de ambiente                            |
7. Refinamento do modelo      compara achados, identifica lacunas,   |
    |                         versiona o modelo                      |
    v                                                                |
   Validação  --- mais análise necessária? --- SIM ------------------+
    |
   NÃO
    v
8. Análise de comportamento   atos suspeitos, estágios, confiança
    |
    v
RELATÓRIO FINAL
```

### Componentes

1. **Gerenciador de amostras:** atribui um ID único, calcula o SHA256, registra os metadados do arquivo e mantém o histórico de execuções da amostra. A amostra original nunca é alterada.
2. **Análise estática:** examina o binário sem executá-lo, com ferramentas como LIEF, `readelf`, `objdump` e `strings`. Identifica arquitetura e formato, símbolos importados e exportados, bibliotecas compartilhadas exigidas (`DT_NEEDED`), seções ELF e strings relevantes. Essa etapa produz o modelo de ambiente inicial.
3. **Modelo de ambiente:** representação versionada do ambiente que o programa espera (detalhada na seção [Modelo de ambiente](#modelo-de-ambiente)).
4. **Execução nativa:** executa o binário em uma VM Linux descartável e fortemente isolada. O monitoramento parte do `strace` e pode ser complementado por eBPF e `auditd`. Registra chamadas de sistema, acesso a arquivos, criação de processos, tentativas de comunicação de rede, erros de execução e informações de término.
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
6. **Execução simbólica:** usa o angr e o Claripy nos trechos de código ligados às dependências e condições não resolvidas pela execução nativa. Ela não percorre o programa inteiro, o que também limita a explosão de caminhos. Analisa funções relevantes, condições de desvio, dependências de dados, uso de valores de retorno e checagens envolvendo arquivos, variáveis de ambiente e propriedades do sistema.
   Os achados simbólicos são **evidência analítica**. Eles não provam que um comportamento ocorreria na execução nativa.
7. **Refinamento e validação do modelo:** compara as observações nativas com os achados simbólicos, identifica o que permanece desconhecido, atualiza as premissas e gera uma nova versão do modelo. A validação confronta o modelo atualizado com novas observações. Exemplo:
   - *execução nativa:* uma dependência foi reportada como ausente;
   - *análise estática:* o executável importa funções dessa dependência;
   - *execução simbólica:* o código chamador usa o valor de retorno em uma condição;
   - *modelo de ambiente:* a dependência está ausente e sua semântica é desconhecida;
   - *resultado:* a dependência e seu comportamento desconhecido são registrados como requisito do ambiente.
8. **Análise de comportamento:** consolida as evidências em uma análise compreensível. Cobre comportamento de execução, atividade em arquivos, processos e rede, dependências de ambiente, operações suspeitas e **diferenças entre o comportamento observado e o previsto**. Atribui um nível de confiança a cada achado.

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
5. **Análise com o angr:** o framework examina o código chamador. Ele verifica onde a função é chamada, como os argumentos são construídos, onde o retorno é armazenado e quais desvios dependem dele. Achado simbólico: *o retorno de `example_init()` influencia um desvio condicional; a semântica real da função é desconhecida.* O framework **não presume** a implementação correta nem o valor de retorno pretendido.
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

Componentes **determinísticos** do framework controlam a execução e as decisões de análise: quando executar, o que analisar com o angr, como atualizar o modelo e quando parar. O LLM não controla a execução nativa nem a simbólica.

O LLM atua na **síntese**. Ele resume evidências, explica relações entre achados e redige os relatórios parciais e o final. Todo achado do relatório deve apontar a evidência que o sustenta (linha do log, registro da execução ou resultado do angr).

### Controle de contexto

Os logs são pré-processados (remoção de ruído) e divididos em blocos antes do envio ao LLM. Quando o contexto se aproxima do limite, o LLM fecha o relatório parcial e uma nova rodada começa levando o resumo acumulado.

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
- Trate os logs como dados não confiáveis: o malware pode plantar texto para enganar o LLM (*prompt injection*). Por isso o LLM não toma decisões de execução.

## Questões em aberto

- **Resposta inerte do placeholder:** qual valor as funções retornam (por exemplo, 0, -1 ou `NULL`) e se esse valor é fixo ou pode variar entre iterações para observar outros caminhos.
- **Captura de chamadas:** dentro do placeholder ou por fora do processo (por exemplo, uprobes via eBPF), o que é mais resistente a interferência da amostra.
- **Arquiteturas e formatos:** se a primeira versão cobre apenas x86-64 com ligação dinâmica ou também binários estáticos, ARM/MIPS e empacotados (UPX).
- **Formato dos dados:** esquema das evidências, dos fatos do modelo de ambiente e dos artefatos placeholder.
- **LLM e formato do relatório.**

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

- [MaLAware](https://arxiv.org/html/2504.01145v1) (2025): LLMs para explicar o comportamento de malware a partir de relatórios do Cuckoo Sandbox.
- [Context Contamination in LLM Analysis of Network Security Logs](https://arxiv.org/pdf/2607.14493) (2026, preprint): *prompt injection* em análise de logs com LLM.

## Próximos passos

- [ ] Estudar artigos que formam a base da pesquisa (em paralelo com a montagem do ambiente):
  - análise de malware, estática e dinâmica;
  - chamadas de sistema do Linux e `strace`;
  - sandboxes e técnicas de evasão de malware;
  - execução simbólica e angr, incluindo limitações como a explosão de caminhos;
  - ligação dinâmica no Linux (loader, `DT_NEEDED`, versionamento de símbolos, `dlopen`);
  - uso de LLMs em análise de malware e de logs, incluindo alucinação e *prompt injection*.
- [ ] Definir o esquema de dados (evidências, fatos do modelo de ambiente, artefatos placeholder)
- [ ] Implementar o gerenciador de amostras e a análise estática
- [ ] Montar a sandbox
- [ ] Coletar os primeiros logs com `strace`
- [ ] Definir os critérios de seleção do dataset
- [ ] Implementar o coletor de evidências e o diagnóstico da execução
- [ ] Implementar o gerador de placeholders instrumentados
- [ ] Integrar o angr à análise das dependências não resolvidas
- [ ] Implementar o refinamento e a validação do modelo de ambiente
- [ ] Definir o LLM e o formato do relatório
