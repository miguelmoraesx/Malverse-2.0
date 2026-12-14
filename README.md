# MalVerse 2.0

Pipeline para identificar, interpretar e documentar o comportamento de binários suspeitos a partir de evidências coletadas pelo `strace` e pelo [angr](https://angr.io/), com apoio de um LLM na correlação e síntese dos resultados.

> **Status:** projeto em fase inicial. O fluxo abaixo é a proposta e ainda pode mudar.

## Objetivo

Automatizar parte da análise comportamental de binários Linux no formato ELF: executar o binário em ambiente isolado, coletar evidências, interpretá-las em iterações e documentar os comportamentos observados em um relatório rastreável.

O MalVerse 2.0 não é um detector nem um classificador de malware. Seu objetivo é identificar e interpretar comportamentos apresentados pelo binário, sempre fundamentando os achados nas evidências produzidas pelas ferramentas de análise.

## Contexto

O projeto parte das questões de pesquisa discutidas no artigo [Malware MultiVerse](https://arxiv.org/abs/2109.06127), que descreve o MalVerse original. O artigo é utilizado exclusivamente como referência científica.

O MalVerse 2.0 será uma implementação independente, desenvolvida do zero com tecnologias atuais. O repositório e o código da implementação original não serão usados como base de desenvolvimento, pois suas dependências e decisões de implementação estão desatualizadas.

## Fluxo

```
1. Sandbox isolada     executa o binário com strace
2. Diagnóstico         verifica arquitetura, dependências e condições da execução
3. Coleta              salva os logs brutos e registra limitações
4. Pré-processamento   filtra ruído e divide os logs em blocos
5. Análise com LLM     interpreta os blocos e acumula um resumo fundamentado
6. Verificação         avalia a completude e identifica lacunas nas evidências
7. Execução simbólica  angr produz evidências complementares
8. Relatório final     LLM correlaciona e sintetiza os resultados do strace e do angr
```

### Diagnóstico da execução

Antes da interpretação comportamental, a execução passa por um diagnóstico inicial. Essa etapa verifica a arquitetura do binário, suas dependências, a disponibilidade de bibliotecas compartilhadas (`.so`), possíveis incompatibilidades com o ambiente e ocorrências como falhas de inicialização ou *crashes*.

O diagnóstico deve distinguir limitações ou falhas do ambiente de análise dos comportamentos efetivamente apresentados pelo binário. Execuções incompletas e evidências que não puderam ser coletadas devem ser registradas no relatório, sem transformar ausência de observação em ausência de comportamento.

### Responsabilidades dos componentes

- **Ambiente isolado:** oferece as condições para a execução segura dos binários.
- **`strace`:** realiza a coleta inicial de chamadas de sistema e produz as evidências da análise dinâmica.
- **angr:** realiza a execução simbólica e produz evidências complementares.
- **LLM:** interpreta, correlaciona e sintetiza os logs e os resultados produzidos pelo `strace` e pelo angr.

O LLM não controla diretamente a execução simbólica. Sua atuação se restringe à interpretação das evidências produzidas pelas ferramentas e à elaboração dos relatórios parciais e final.

### Controle de contexto

Os logs são divididos em blocos antes do envio. Quando o contexto se aproxima do limite, o LLM fecha o relatório parcial e uma nova rodada começa levando o resumo acumulado.

### Critérios de completude

A análise é considerada completa quando:

- todos os blocos do log foram processados;
- o relatório cobre arquivos, processos, rede e persistência (mesmo que a resposta seja "nada observado");
- o diagnóstico e as eventuais limitações ou interrupções da execução foram registrados;
- cada achado aponta a linha do log ou o resultado do angr que o sustenta.

Há um número máximo de iterações para evitar loops. A completude se refere ao processamento e à documentação das evidências disponíveis, não à garantia de que todos os comportamentos possíveis do binário foram observados.

## Escopo

- Alvo inicial: binários Linux (ELF).

## Dataset

O [MalwareBazaar](https://bazaar.abuse.ch/) é uma possível fonte de amostras para os experimentos. Nesta fase inicial, serão considerados binários Linux no formato ELF.

A quantidade de amostras, as famílias de malware e os critérios definitivos de seleção ainda serão definidos durante o desenvolvimento da pesquisa.

## Segurança

**O `strace` executa o binário de verdade.** Trate toda amostra como perigosa.

- Rode somente em uma VM descartável, com snapshot, restaurada após cada execução.
- Sem acesso à rede real. Container sozinho não é isolamento suficiente.
- Sem pastas compartilhadas ou credenciais dentro da VM.
- Não versione amostras de malware neste repositório.
- Trate os logs como dados não confiáveis: o malware pode plantar texto para enganar o LLM (*prompt injection*).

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
  - uso de LLMs em análise de malware e de logs, incluindo alucinação e *prompt injection*.
- [ ] Montar a sandbox
- [ ] Coletar os primeiros logs com `strace`
- [ ] Definir os critérios de seleção do dataset
- [ ] Definir o LLM e o formato do relatório
- [ ] Implementar o loop de análise e verificação
- [ ] Integrar o angr
