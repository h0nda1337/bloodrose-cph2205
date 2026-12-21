/* SPDX-License-Identifier: BSD-2-Clause
 * Linux lab only. No Android images, devices, USB, power control or firmware. */
#define _GNU_SOURCE
#include <stdlib.h>
#include "handoff/supervisor.h"

static volatile sig_atomic_t interrupts;
static void interrupt_wait(int signo)
{
    if (signo == SIGUSR1)
        interrupts++;
}
static int guest(void *arg)
{
    unsigned seconds = *(const unsigned *)arg;
    struct timespec left = {.tv_sec=seconds};
    while (nanosleep(&left, &left) && errno == EINTR) {}
    return 41;
}
int main(int argc, char **argv)
{
    if (argc != 2 || (strcmp(argv[1], "3") && strcmp(argv[1], "405")))
        return 10;
    unsigned seconds = (unsigned)strtoul(argv[1], NULL, 10);
    struct sigaction sa = {.sa_handler=interrupt_wait};
    if (sigemptyset(&sa.sa_mask) || sigaction(SIGUSR1, &sa, NULL)) return 11;
    pid_t parent = getpid();
    pid_t poke = fork();
    if (poke < 0) return 12;
    if (!poke) {
        usleep(900000);
        _exit(kill(parent, SIGUSR1) == 0 ? 0 : 1);
    }
    /* Invalid policy fd makes the real observer retire on its first poll.
     * A disconnected/retired observer must not lead to an Android timeout. */
    uint64_t start = brcad_now();
    struct handoff_report result = supervise_android(guest, &seconds);
    uint64_t elapsed_ms = (brcad_now() - start) / 1000000;
    int status = -1;
    int done = waitpid(poke, &status, 0) == poke;
    printf("{\"duration_ms\":%" PRIu64 ",\"requested_s\":%u,\"observer_stopped\":%d,"
           "\"interrupts\":%d,\"child_status\":%d,\"reason\":%d,\"problem\":%d,\"reaped\":%d}\n",
           elapsed_ms, seconds, brcad.stopped, (int)interrupts, WEXITSTATUS(result.status),
           result.reason, result.problem, result.reaped);
    return !(done && status == 0 && interrupts == 1 && brcad.stopped == 1 && elapsed_ms >= 1000*seconds &&
             result.reason == HANDOFF_EXITED && result.problem == 0 && result.reaped &&
             WIFEXITED(result.status) && WEXITSTATUS(result.status) == 41);
}
