"""Lista explícita e versionada do que é ruído do loader e da libc (Q11).

Ruído continua sendo evidência e fato; só fica marcado (noise=1), escondido por padrão e fora
do digest da versão. Mudar esta lista exige subir NOISE_VERSION.
"""

from __future__ import annotations

NOISE_VERSION = "2"  # 2: motivos em inglês

_EXACT = {
    "/etc/ld.so.preload": "the dynamic loader always looks for this file",
    "/etc/ld.so.cache": "library cache read by the dynamic loader",
    "/etc/localtime": "time zone read by libc",
}
_CONTAINS = {
    "/glibc-hwcaps/": "loader search for CPU-optimized library variants",
}
_PREFIX = {
    "/usr/lib/locale/": "libc locale data",
    "/usr/share/locale/": "libc locale data",
    "/usr/lib/x86_64-linux-gnu/gconv/": "libc character set conversion",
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
