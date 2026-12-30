"""Tradução para português dos textos que o núcleo produz em inglês (usada só pela interface web).

O núcleo, o banco e a CLI falam inglês. Quando a interface está em PT, o servidor passa cada
texto conhecido por to_pt(); o que não estiver aqui aparece em inglês, sem inventar tradução.
"""

from __future__ import annotations

import re

_EXACT = {
    # atributos do coletor e do ambiente
    "existence": "existência",
    "access": "acesso",
    "expected content": "conteúdo esperado",
    "content": "conteúdo",
    "availability": "disponibilidade",
    "semantics": "semântica",
    "child processes created": "processos filhos criados",
    "threads created": "threads criadas",
    "new session (setsid)": "nova sessão (setsid)",
    "executed": "executado",
    "connection": "conexão",
    "expected response": "resposta esperada",
    "queried": "consultado",
    # atributos dos fatos simulados
    "branch condition": "condição de desvio",
    "content constraint": "restrição sobre o conteúdo",
    "reachable path": "caminho alcançável",
    "data sent": "dados enviados",
    # valores
    "absent": "ausente",
    "present": "presente",
    "read": "lido",
    "written": "escrito",
    "read and written": "lido e escrito",
    "available": "disponível",
    "yes": "sim",
    "established": "estabelecida",
    "none (file deleted)": "nenhum (arquivo apagado)",
    "symbolic link (not followed)": "link simbólico (não seguido)",
    # sujeitos
    "process tree": "árvore de processos",
    "root process": "processo raiz",
    "unparsed address": "endereço não interpretado",
    # notas
    "the binary looked for the file; its format is not observed": (
        "o binário procurou o arquivo; o formato não é visto"
    ),
    "functions and behavior expected from the library": (
        "funções e comportamento esperados da biblioteca"
    ),
    "the network is cut by the executor (unshare -Un): nothing can be concluded about the service": (
        "a rede é cortada pelo executor (unshare -Un): nada se conclui do serviço"
    ),
    "what the binary would do with the response was not observed": (
        "o que o binário faria com a resposta não foi visto"
    ),
    "prepared by the analyst (interface)": "preparado pelo analista (interface)",
    "change made outside the tool, detected before the run: treated as preparation": (
        "mudança feita fora da ferramenta, detectada antes da run: tratada como preparação"
    ),
    "the file was prepared in the environment before the run": (
        "o arquivo foi preparado no ambiente antes da run"
    ),
    # fatos simulados (corpus/simulado/*.json)
    "if opening the file fails, the program exits with code 2 without running the rest": (
        "se a abertura do arquivo falhar, o programa sai com código 2 sem executar o resto"
    ),
    "none: any readable content (up to 255 bytes) leads to the same path": (
        "nenhuma: qualquer conteúdo legível (até 255 bytes) leva ao mesmo caminho"
    ),
    "written only when the configuration exists; if creating it fails, exits with 3": (
        "gravado só quando a configuração existe; se a criação falhar, sai com 3"
    ),
    "simulated: branch on the return value of fopen()": "simulado: desvio sobre o retorno de fopen()",
    "simulated: the content read is not used in any condition": (
        "simulado: o conteúdo lido não é usado em nenhuma condição"
    ),
    "simulated: path not yet observed in RUN-001": "simulado: caminho ainda não observado na RUN-001",
    "if the connection is established, prints 'connected' and exits with 1; otherwise exits with 0": (
        "se a conexão for estabelecida, imprime 'connected' e sai com 1; senão sai com 0"
    ),
    "simulated: branch on the return value of connect(); the 'connected' path stays hidden"
    " without network": (
        "simulado: desvio sobre o retorno de connect(); o caminho 'connected' fica escondido sem rede"
    ),
    "none: the program neither sends nor reads data after connecting": (
        "nenhum: o programa não envia nem lê dados depois de conectar"
    ),
    "simulated": "simulado",
    # causas de versão e diagnósticos
    "empty model: we still know almost nothing about the binary": (
        "modelo vazio: ainda não sabemos quase nada sobre o binário"
    ),
    "run complete (exit 0)": "execução completa (exit 0)",
    "stopped by timeout: the observed behavior may be incomplete": (
        "encerrada por timeout: o comportamento observado pode estar incompleto"
    ),
    "not executed: refused by the policy (nothing ran)": (
        "não executada: recusada pela política (nada rodou)"
    ),
    "analysis environment failure: nothing can be concluded about the binary": (
        "falha do ambiente de análise: nada se conclui sobre o binário"
    ),
    "interrupted: analysis environment failure, nothing can be concluded about the binary": (
        "interrompida: falha do ambiente de análise, nada se conclui sobre o binário"
    ),
    "run without a recorded end": "execução sem término registrado",
    # coletor v2 e aprendizado entre execuções
    "incomplete call": "chamada incompleta",
    "incomplete call in the trace: partial coverage": "chamada incompleta no trace: cobertura parcial",
    "0-byte read": "leitura de 0 bytes",
    "pending": "pendente",
    "completion of the connection not yet observed": "conclusão da conexão ainda não observada",
    "the library was found at another path": "a biblioteca foi encontrada em outro caminho",
    "a run is already in progress in this workspace": "há uma execução em andamento neste workspace",
    "simulated scenario has no executable": "cenário simulado sem executável",
    "simulated scenario has no executable, use import-run": (
        "cenário simulado não possui executável, use import-run"
    ),
    "file too large to edit in full": "arquivo grande demais para edição integral",
    "file is not valid UTF-8 text for editing": "arquivo não é texto UTF-8 válido para edição",
    "provide the subject of the fact": "informe o sujeito do fato",
    "select two different runs": "selecione duas execuções diferentes",
    "missing the virtual environment path": "falta o caminho do ambiente virtual",
    # erros comuns
    "hash of the executed copy differs from the registered one: tampered sample?": (
        "hash da cópia executada difere do registrado: amostra adulterada?"
    ),
    "not in the allowlist: the MVP only runs the corpus compiled by the tool": (
        "fora da lista permitida: o MVP só roda o corpus compilado pela ferramenta"
    ),
    "simulated facts only exist for corpus samples": (
        "fatos simulados só existem para amostras do corpus"
    ),
    "file too large": "arquivo grande demais",
    "missing or invalid token": "token ausente ou inválido",
    "host not allowed": "host não permitido",
    "not found": "não encontrado",
    "too large": "grande demais",
    "empty file": "arquivo vazio",
    "route not found": "rota não encontrada",
    "timeout must be between 0.1 and 600 s": "o timeout deve ficar entre 0.1 e 600 s",
}

_ACTIONS = {"created": "criado", "modified": "alterado", "deleted": "apagado"}

_PATTERNS: list[tuple[re.Pattern, str | callable]] = [
    (re.compile(r"^failed: (.+)$"), r"falhou: \1"),
    (re.compile(r"^failed \((.+)\)$"), r"falhou (\1)"),
    (
        re.compile(r"^blocked by the analysis environment \((.+)\)$"),
        r"bloqueada pelo ambiente de análise (\1)",
    ),
    (re.compile(r"^terminated by signal (\S+)$"), r"terminou pelo sinal \1"),
    (re.compile(r"^terminated with an error \(exit (-?\d+)\)$"), r"terminou com erro (exit \1)"),
    (
        re.compile(r"^possible cause: expected file missing from the simulated environment: (.+)$"),
        r"possível causa: arquivo esperado ausente no ambiente simulado: \1",
    ),
    (
        re.compile(r"^possible cause: missing library: (.+)$"),
        r"possível causa: biblioteca ausente: \1",
    ),
    (
        re.compile(r"^(\d+) network destination\(s\) blocked by the analysis environment$"),
        r"\1 destino(s) de rede bloqueado(s) pelo ambiente de análise",
    ),
    (
        re.compile(r"^(\d+) trace line\(s\) not interpreted: partial coverage$"),
        r"\1 linha(s) do trace não interpretadas: cobertura parcial",
    ),
    (re.compile(r"^evidence collection failed: (.+)$"), r"coleta de evidências falhou: \1"),
    (
        re.compile(r"^environment: (.+) (created|modified|deleted)$"),
        lambda m: f"ambiente: {m.group(1)} {_ACTIONS[m.group(2)]}",
    ),
    (re.compile(r"^simulated facts: (.+)$"), r"fatos simulados: \1"),
    (re.compile(r"^SIMULATED · (.+)$"), lambda m: "SIMULADO · " + to_pt(m.group(1))),
    (
        re.compile(r"^(created|modified|deleted) during (RUN-\d+)\. (.+)$"),
        lambda m: (
            f"{_ACTIONS[m.group(1)]} durante a {m.group(2)}. "
            + {
                "Write by the sample confirmed. The manifest shows the final state.": (
                    "Escrita da amostra confirmada. O manifesto mostra o estado final."
                ),
                "Authorship undetermined.": "Autoria indeterminada.",
            }.get(m.group(3), m.group(3))
        ),
    ),
    (re.compile(r"^(RUN-\d+) has no usable collection$"), r"\1 não possui coleta utilizável"),
    (
        re.compile(r"^(created|modified|deleted) by the sample itself during (RUN-\d+)$"),
        lambda m: f"{_ACTIONS[m.group(1)]} pela própria amostra durante a {m.group(2)}",
    ),
    (re.compile(r"^exec of the binary failed: (.+)$"), r"o exec do binário falhou: \1"),
    (
        re.compile(r"^trace has no end for the root process \(strace exited with (-?\d+)\)$"),
        r"trace sem término do processo raiz (strace saiu com \1)",
    ),
    (re.compile(r"^interrupted \((.+)\)$"), r"interrompida (\1)"),
    (re.compile(r"^preflight check failed (.+)$"), r"pré-checagem falhou \1"),
    (re.compile(r"^sample not found: (.+)$"), r"amostra não encontrada: \1"),
    (re.compile(r"^run not found: (.+)$"), r"execução não encontrada: \1"),
    (re.compile(r"^model version does not exist: (.+)$"), r"versão do modelo não existe: \1"),
    (re.compile(r"^no simulated facts for (.+)$"), r"não há fatos simulados para \1"),
    (re.compile(r"^corpus binary not found: (.+)$"), r"binário do corpus não encontrado: \1"),
    (
        re.compile(r"^invalid file name(?: for the environment)?: (.+)$"),
        r"nome de arquivo inválido: \1",
    ),
    (
        re.compile(r"^file does not exist in the environment: (.+)$"),
        r"arquivo não existe no ambiente: \1",
    ),
    (
        re.compile(r"^(.+) is not a regular file(.*): not read$"),
        r"\1 não é um arquivo regular\2: não é lido",
    ),
    (
        re.compile(r"^a run is in progress \((RUN-\d+), started at ([^)]+)\): .*$"),
        r"há uma execução em andamento (\1, iniciada em \2): espere terminar para mudar o ambiente."
        r" Se o processo morreu sem registrar o fim, o bloqueio expira sozinho em timeout + 2 min.",
    ),
]


def to_pt(text: str) -> str:
    """Texto do núcleo em português, quando conhecido. Diagnósticos são frases separadas por '; '."""
    if not text:
        return text
    if text.startswith("SIMULATED · "):
        return "SIMULADO · " + to_pt(text[len("SIMULATED · ") :])
    if "; " in text and text not in _EXACT:
        return "; ".join(to_pt(part) for part in text.split("; "))
    if text in _EXACT:
        return _EXACT[text]
    for pattern, repl in _PATTERNS:
        m = pattern.match(text)
        if m:
            return repl(m) if callable(repl) else m.expand(repl)
    return text


# Campos das respostas da API cujo texto vem do núcleo.
TRANSLATED_KEYS = {
    "attribute",
    "value",
    "note",
    "cause",
    "diagnosis",
    "error",
    "subject",
    "before",
    "after",
    "previous_value",
}


def localize(obj, lang: str):
    """Percorre a resposta da API e traduz os campos de TRANSLATED_KEYS para o idioma pedido."""
    if lang != "pt":
        return obj
    if isinstance(obj, dict):
        out, raw = {}, {}
        for k, v in obj.items():
            if k in TRANSLATED_KEYS and isinstance(v, str):
                out[k] = to_pt(v)
                if out[k] != v:
                    raw[k] = v
            else:
                out[k] = localize(v, lang)
        if raw:
            # Os originais continuam disponíveis: o front os usa como identificadores
            # em consultas seguintes (por exemplo, /history), nunca para exibição.
            out["_raw"] = raw
        return out
    if isinstance(obj, list):
        return [localize(v, lang) for v in obj]
    return obj
