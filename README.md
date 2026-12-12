# Malverse-2.0

Pipeline que usa um LLM para interpretar o comportamento de um binário suspeito a partir de logs do `strace`, com aprofundamento por execução simbólica usando [angr](https://angr.io/).

> **Status:** projeto em fase inicial. O fluxo abaixo é a proposta e ainda pode mudar.

## Objetivo

Automatizar parte da análise de malware: executar o binário em ambiente isolado, coletar os logs, analisar com IA em iterações e gerar um relatório.

## Fluxo

```
1. Sandbox isolada     executa o binário com strace
2. Coleta              salva os logs brutos
3. Pré-processamento   filtra ruído e divide em blocos
4. Análise com LLM     analisa bloco a bloco, acumulando um resumo
5. Verificação         se estiver incompleto, roda de novo o que falta
6. Execução simbólica  angr investiga os pontos suspeitos
7. Relatório final     LLM consolida os resultados do strace e do angr
```

### Controle de contexto

Os logs são divididos em blocos antes do envio. Quando o contexto se aproxima do limite, o LLM fecha o relatório parcial e uma nova rodada começa levando o resumo acumulado.

### Critérios de completude

A análise é considerada completa quando:

- todos os blocos do log foram processados;
- o relatório cobre arquivos, processos, rede e persistência (mesmo que a resposta seja "nada observado");
- cada achado aponta a linha do log ou o resultado do angr que o sustenta.

Há um número máximo de iterações para evitar loops.

## Escopo

- Alvo inicial: binários Linux (ELF).

## Segurança

**O `strace` executa o binário de verdade.** Trate toda amostra como perigosa.

- Rode somente em uma VM descartável, com snapshot, restaurada após cada execução.
- Sem acesso à rede real. Container sozinho não é isolamento suficiente.
- Sem pastas compartilhadas ou credenciais dentro da VM.
- Não versione amostras de malware neste repositório.
- Trate os logs como dados não confiáveis: o malware pode plantar texto para enganar o LLM (*prompt injection*).

## Referências para estudo

### Análise de malware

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
- [ ] Definir o LLM e o formato do relatório
- [ ] Implementar o loop de análise e verificação
- [ ] Integrar o angr
