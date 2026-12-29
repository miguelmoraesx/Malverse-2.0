"""Lista explícita e versionada do que é ruído do loader e da libc (Q11).

Ruído continua sendo evidência e fato; só fica marcado (noise=1), escondido por padrão e fora
do digest da versão. Mudar esta lista exige subir NOISE_VERSION.
"""

from __future__ import annotations

NOISE_VERSION = "1"

_EXACT = {
    "/etc/ld.so.preload": "o loader dinâmico sempre procura este arquivo",
    "/etc/ld.so.cache": "cache de bibliotecas lido pelo loader dinâmico",
    "/etc/localtime": "fuso horário lido pela libc",
}
_CONTAINS = {
    "/glibc-hwcaps/": "busca do loader por variantes da biblioteca otimizadas para a CPU",
}
_PREFIX = {
    "/usr/lib/locale/": "dados de localização da libc",
    "/usr/share/locale/": "dados de localização da libc",
    "/usr/lib/x86_64-linux-gnu/gconv/": "conversão de caracteres da libc",
}


def reason(path: str) -> str | None:
    """Motivo pelo qual o caminho é ruído, ou None."""
    if path in _EXACT:
        return _EXACT[path]
    for part, why in _CONTAINS.items():
        if part in path:
            return why
    for prefix, why in _PREFIX.items():
        if path.startswith(prefix):
            return why
    return None
