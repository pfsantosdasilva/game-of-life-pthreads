/*
 * life_seq.c - Sequential Game of Life program.
 *
 * Usage: life_seq input.txt
 * Reads the world and generation count from the input file, evolves it for
 * N_GEN generations using two grids that swap roles each generation, and
 * prints the final world to stdout in the input format.
 */
#include <stdio.h>

#include "life.h"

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

    for (long long g = 0; g < n_gen; g++) {
        life_step(&cur, &next);
        grid tmp = cur;
        cur = next;
        next = tmp;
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
