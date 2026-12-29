/* Binário canário FORA do corpus: se ele rodar, cria o arquivo passado em argv[1]
 * ou, sem argumento, o caminho fixo abaixo. Os testes verificam que ele NUNCA roda. */
#include <stdio.h>

#ifndef CANARY_PATH
#define CANARY_PATH "/tmp/malverse-canary-ran"
#endif

int main(void) {
    FILE *f = fopen(CANARY_PATH, "w");
    if (f != NULL) {
        fputs("o canário rodou\n", f);
        fclose(f);
    }
    return 0;
}
