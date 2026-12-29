/* Cria um filho e os dois dormem. Serve para testar se o timeout mata a árvore inteira. */
#include <unistd.h>

int main(void) {
    if (fork() < 0) {
        return 1;
    }
    sleep(60);
    return 0;
}
