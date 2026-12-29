/* Cria um filho que sai do grupo de processos com setsid() e dorme.
 * Um kill só no grupo não alcança esse filho; o timeout precisa matá-lo mesmo assim. */
#include <unistd.h>

int main(void) {
    pid_t pid = fork();
    if (pid < 0) {
        return 1;
    }
    if (pid == 0) {
        setsid();
    }
    sleep(60);
    return 0;
}
