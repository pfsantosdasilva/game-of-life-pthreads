/*
 * life_seq.c - Sequential Game of Life program.
 *
 * Usage: life_seq input.txt
 * Reads the world and generation count from the input file, evolves it for
 * N_GEN generations using two grids that swap roles each generation, and
 * prints the final world to stdout in the input format.
 * If the environment variable LIFE_TIMING is "1", the time of the generation
 * loop alone (CLOCK_MONOTONIC, excluding input and output) is printed to
 * stderr as "time_s=SECONDS"; stdout is unchanged.
 */
#define _POSIX_C_SOURCE 200809L

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "life.h"

static double now_s(void) {
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

int main(int argc, char **argv) {
    grid cur, next;
    long long n_gen;

    if (argc != 2) {
        fprintf(stderr, "usage: %s input.txt\n", argv[0]);
        return 2;
    }
    if (life_load(argv[1], &cur, &n_gen) != 0) {
        return 1;
    }
    if (grid_alloc(&next, cur.rows, cur.cols) != 0) {
        fprintf(stderr, "error: cannot allocate the second grid\n");
        grid_free(&cur);
        return 1;
    }

    const char *timing = getenv("LIFE_TIMING");
    int show_time = timing != NULL && strcmp(timing, "1") == 0;
    double t0 = now_s();
    for (long long g = 0; g < n_gen; g++) {
        life_step(&cur, &next);
        grid tmp = cur;
        cur = next;
        next = tmp;
    }
    double elapsed = now_s() - t0;
    if (show_time) {
        fprintf(stderr, "time_s=%.6f\n", elapsed);
    }

    int rc = 0;
    if (life_write(stdout, &cur, n_gen) != 0 || fflush(stdout) != 0) {
        fprintf(stderr, "error: failed to write output\n");
        rc = 1;
    }
    grid_free(&cur);
    grid_free(&next);
    return rc;
}
