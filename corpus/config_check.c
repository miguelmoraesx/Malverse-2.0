/* Procura um arquivo de configuração na raiz do ambiente.
 * Ausente: avisa no stderr e sai com 2 (o "comportamento escondido" não acontece).
 * Presente: lê o arquivo, grava output.txt no diretório atual e sai com 0. */
#include <stdio.h>
#include <stdlib.h>

#ifndef ENV_ROOT
#define ENV_ROOT "/tmp/malverse-env"
#endif

int main(void) {
    const char *path = ENV_ROOT "/config_check.conf";
    FILE *cfg = fopen(path, "r");
    if (cfg == NULL) {
        fprintf(stderr, "config_check: missing configuration: %s\n", path);
        return 2;
    }
    char buf[256] = {0};
    size_t n = fread(buf, 1, sizeof(buf) - 1, cfg);
    fclose(cfg);

    FILE *out = fopen("output.txt", "w");
    if (out == NULL) {
        return 3;
    }
    fprintf(out, "config read (%zu bytes)\n", n);
    fclose(out);
    return 0;
}
