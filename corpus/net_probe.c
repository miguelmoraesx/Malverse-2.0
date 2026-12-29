/* Tenta abrir uma conexão TCP para fora. Serve para provar que a execução não tem rede.
 * Sai com 0 se a conexão foi bloqueada (esperado), 1 se conectou, 4 se o socket falhou. */
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

int main(void) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) {
        return 4;
    }
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons(80);
    inet_pton(AF_INET, "192.0.2.1", &addr.sin_addr); /* TEST-NET-1, RFC 5737 */
    int rc = connect(fd, (struct sockaddr *)&addr, sizeof(addr));
    int err = errno;
    close(fd);
    if (rc == 0) {
        printf("net_probe: conectou\n");
        return 1;
    }
    printf("net_probe: bloqueado: %s\n", strerror(err));
    return 0;
}
