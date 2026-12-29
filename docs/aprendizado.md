# Aprendizado entre execuções

O MalVerse guarda as linhas do trace, as evidências extraídas e as afirmações feitas a partir delas. O modelo acumula conhecimento. Cada execução preserva o que foi visto naquela ocasião, inclusive quando apenas confirma uma versão anterior.

## Experimento sem ELF

Na raiz do repositório, depois de instalar o projeto, importe as duas entradas do cenário `config`. Execute a segunda importação mais uma vez para ver o efeito de uma confirmação. Os rótulos abaixo pressupõem um cenário novo.

```bash
uv run malverse import-run corpus/traces/ausente.json
uv run malverse import-run corpus/traces/presente.json
uv run malverse import-run corpus/traces/presente.json

uv run malverse metrics sim-config
uv run malverse history sim-config '<env>/config.conf' --attribute existência
uv run malverse compare sim-config RUN-001 RUN-002
uv run malverse compare sim-config RUN-002 RUN-003 --json
```

| Run | Entrada | Resultado esperado |
|---|---|---|
| RUN-001 | Arquivo ausente | A v1 registra a ausência e deixa o conteúdo esperado em aberto. |
| RUN-002 | Leitura de 2 bytes e escrita de 2 bytes | A v2 registra três fatos novos e uma mudança de valor. |
| RUN-003 | Mesma entrada | Quatro fatos confirmados, sem nova versão. O histórico conserva as referências da terceira execução. |

Na interface web, selecione a execução para consultar as métricas e comparar com outra. No modelo, expanda **Histórico e linhas do trace** para ver as fontes até a versão selecionada. A consulta de histórico alcança inclusive as linhas que ficaram fora da prévia de 5.000 eventos.

### Formato da importação

Use os dois [exemplos JSON](../corpus/traces) como referência. O arquivo pode ter até 4 MiB.

- `scenario` identifica uma série de experimentos. Use de 1 a 48 letras minúsculas ASCII, números, hífens ou sublinhados, começando com uma letra ou número. Repetir o identificador acrescenta uma execução.
- `run_dir` e `env_dir` são caminhos absolutos separados, usados apenas para normalização. O importador não abre esses caminhos.
- `traces` associa cada PID decimal à lista de linhas brutas daquele processo, no formato do strace com timestamps absolutos. O processo raiz deve começar com um `execve` bem-sucedido e terminar com um código de saída ou sinal.
- `exit_code` é opcional. Se informado, precisa corresponder à saída no trace. As evidências são recalculadas com o mesmo coletor usado no corpus.
- O importador cria um registro virtual `sim-<scenario>` em uma transação. O campo de identidade `samples.sha256` guarda uma chave reservada `scenario:sim-<scenario>` para esse registro. O SHA256 do JSON importado fica em `runs.env_json`. Nenhum hash entra na lista permitida e nenhum binário é executado.
- A execução virtual usa o executor identificado como `trace-import`. Os fatos têm `simulated=1`. Uma observação nesse cenário significa que o evento aparece no trace fornecido. O filtro `--real` os oculta. Mudanças no ambiente local não criam fatos no cenário.
- O comando preexistente `simulate` continua carregando sugestões manuais do corpus de forma independente.

## Como interpretar as métricas

`metrics <id> [RUN-NNN]` compara a última afirmação de cada chave da execução com a versão que estava em vigor no início. A chave combina domínio, sujeito e atributo. O cálculo ignora ruído. A saída em JSON contém uma lista, mesmo quando se pede uma única execução.

| Campo | Significado |
|---|---|
| `new` | Valor conhecido para uma chave antes ausente ou desconhecida. |
| `confirmed` | A observação coincide com o valor anterior, inclusive quando ele era apenas assumido. |
| `contradicted` | A observação diverge de uma premissa assumida. O campo `contradictions` liga os dois fatos às fontes. |
| `changed` | Outra alteração de valor, como passar de ausente observado a presente observado. Uma mudança entre experimentos pode ser esperada. |
| `unknown` | Total de chaves cujo valor continua desconhecido no modelo após essa execução. Esse total é acumulado e não deve ser somado às quatro contagens acima. |
| `evidence` e `evidence_total` | Evidências úteis e total coletado. A primeira contagem exclui ruído e chamadas incompletas. O término do processo conta como evidência. |

Uma confirmação pode gerar uma versão quando muda a proveniência de assumido para observado. Exemplo de contradição seria preparar um arquivo como presente e receber `ENOENT` na consulta feita pela amostra. O histórico guarda ambas as afirmações e suas fontes.

A cobertura da coleta é `partial` quando há timeout, término por sinal, linhas sem interpretação ou chamadas incompletas. Falhas na coleta ou no executor, recusas e execuções sem coleta utilizável têm cobertura `unavailable` e contagens nulas. A cobertura `complete` se refere ao tratamento do trace disponível. O coletor cobre um subconjunto de chamadas do Linux.

## Histórico e comparação

- `history <id> <sujeito> [--domain D] [--attribute A]` recupera as afirmações em ordem de registro. Uma confirmação sem versão nova conserva o número da versão usada e o rótulo da run que a confirmou. Os IDs das linhas são internos ao banco. Para conferir no trace, use o nome do arquivo e o número da linha.
- `compare <id> RUN-A RUN-B [--noise]` mostra evidências exclusivas de cada execução e a quantidade em comum. A igualdade usa domínio, sujeito normalizado, tipo e detalhe. Referências de arquivo, PID e horário ficam fora da chave. O resultado inclui código de saída, sinal e comparação dos manifestos iniciais, quando disponíveis. Uma mudança de manifesto não estabelece causalidade.
- Os três comandos de consulta aceitam `--json`. Na API local, as métricas estão em `GET /api/samples/<id>/runs/<run>`. As demais consultas usam `GET /api/samples/<id>/history?subject=...&attribute=...&domain=...` e `GET /api/samples/<id>/compare/<run-a>/<run-b>`. O cabeçalho de autenticação é o mesmo das outras rotas.

## Precisão das evidências

O coletor v2 registra abertura separadamente de transferência. Soma os bytes efetivamente retornados em leituras e escritas vinculadas a arquivos. Quando só há uma leitura de zero bytes, registra esse resultado. Uma leitura de fim de arquivo posterior a dados válidos mantém a evidência positiva. Os totais ficam nos detalhes da execução, fora do cálculo de versão. Uma diferença na quantidade de bytes pode aparecer na comparação sem gerar versão.

O coletor usa os caminhos anotados por `strace -y` e acompanha aberturas, fechamento e duplicação de descritores por PID. Sem caminho ou associação conhecida, não infere o arquivo a partir do conteúdo transferido. Chamadas divididas preservam as duas linhas quando o PID e o nome correspondem. `EINPROGRESS` indica uma conexão pendente. Acesso negado a uma biblioteca e biblioteca ausente são resultados distintos.

O manifesto registra a mudança durante a execução. A participação da amostra em uma escrita exige uma transferência correspondente no trace. Sem essa evidência, a autoria permanece indeterminada. Só uma execução nativa fica ativa por workspace.

As evidências antigas continuam com a versão original do coletor. A comparação sinaliza regras diferentes. Para repetir o experimento com as regras novas, gere novas execuções do corpus benigno.
