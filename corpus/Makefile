# Corpus sintético BENIGNO do MalVerse 2.0.
# Compilado só pela própria ferramenta (`malverse corpus build`), que registra os hashes
# na lista permitida. Os binários nunca são versionados.
BUILD_DIR ?= build
# Raiz estável do ambiente simulado, fora da pasta efêmera de cada run (ver docs/mvp.md).
ENV_ROOT ?= /tmp/malverse-env
CC ?= cc
CFLAGS ?= -O0 -g -Wall -Wextra

PROGS := config_check net_probe fork_sleep fork_setsid

all: $(addprefix $(BUILD_DIR)/,$(PROGS))

$(BUILD_DIR):
	mkdir -p $@

$(BUILD_DIR)/%: %.c | $(BUILD_DIR)
	$(CC) $(CFLAGS) -DENV_ROOT='"$(ENV_ROOT)"' -o $@ $<

clean:
	rm -rf $(BUILD_DIR)

.PHONY: all clean
