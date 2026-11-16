/*
 * life.c - Game of Life core: grid management, validated input parsing,
 * the evolution rules and the output writer.
 *
 * life_step_rows computes each interior cell from three row pointers (above,
 * current, below) with an independent per-cell neighbour sum and a branch-free
 * rule, a loop that gcc -O3 vectorises; the first and last grid rows, the first
 * and last columns and grids narrower than 3 columns use the bounds-checked
 * life_neighbours.
 *
 * Parsing reads whitespace-separated tokens and converts each with strtoll,
 * so non-numeric text, negatives, out-of-range coordinates, truncated files
 * and trailing garbage are all reported with a clear message on stderr.
 */
#include "life.h"

#include <errno.h>
#include <stdint.h>
#include <stdlib.h>

#define TOKEN_MAX 64

int grid_alloc(grid *g, size_t rows, size_t cols) {
    g->rows = 0;
    g->cols = 0;
    g->cells = NULL;
    if (rows == 0 || cols == 0) {
        return -1;
    }
    if (rows > SIZE_MAX / cols) {
        return -1;
    }
    g->cells = calloc(rows * cols, sizeof(unsigned char));
    if (g->cells == NULL) {
        return -1;
    }
    g->rows = rows;
    g->cols = cols;
    return 0;
}

void grid_free(grid *g) {
    free(g->cells);
    g->cells = NULL;
    g->rows = 0;
    g->cols = 0;
}

static int read_value(FILE *f, const char *what, long long *out) {
    char tok[TOKEN_MAX];
    char *end;

    if (fscanf(f, "%63s", tok) != 1) {
        fprintf(stderr, "error: unexpected end of input while reading %s\n", what);
        return -1;
    }
    errno = 0;
    long long v = strtoll(tok, &end, 10);
    if (*end != '\0' || end == tok) {
        fprintf(stderr, "error: %s: '%s' is not an integer\n", what, tok);
        return -1;
    }
    if (errno == ERANGE) {
        fprintf(stderr, "error: %s: '%s' is out of range\n", what, tok);
        return -1;
    }
    if (v < 0) {
        fprintf(stderr, "error: %s: negative value %lld\n", what, v);
        return -1;
    }
    *out = v;
    return 0;
}

int life_load(const char *path, grid *g, long long *n_gen) {
    FILE *f = fopen(path, "r");
    long long gens, rows, cols, n;

    g->rows = 0;
    g->cols = 0;
    g->cells = NULL;
    if (f == NULL) {
        fprintf(stderr, "error: cannot open '%s'\n", path);
        return -1;
    }

    if (read_value(f, "N_GEN", &gens) != 0 || read_value(f, "L", &rows) != 0 ||
        read_value(f, "C", &cols) != 0) {
        fclose(f);
        return -1;
    }
    if (rows == 0 || cols == 0) {
        fprintf(stderr, "error: world dimensions must be positive (got %lld x %lld)\n",
                rows, cols);
        fclose(f);
        return -1;
    }
    if (grid_alloc(g, (size_t)rows, (size_t)cols) != 0) {
        fprintf(stderr, "error: cannot allocate a %lld x %lld world\n", rows, cols);
        fclose(f);
        return -1;
    }
    if (read_value(f, "N", &n) != 0) {
        grid_free(g);
        fclose(f);
        return -1;
    }

    for (long long i = 0; i < n; i++) {
        long long x, y;
        if (read_value(f, "X", &x) != 0 || read_value(f, "Y", &y) != 0) {
            grid_free(g);
            fclose(f);
            return -1;
        }
        if (x >= rows || y >= cols) {
            fprintf(stderr, "error: cell (%lld, %lld) is outside the %lld x %lld world\n",
                    x, y, rows, cols);
            grid_free(g);
            fclose(f);
            return -1;
        }
        GRID_AT(g, x, y) = 1;
    }

    char extra[TOKEN_MAX];
    if (fscanf(f, "%63s", extra) == 1) {
        fprintf(stderr, "error: unexpected extra data '%s' after %lld cells\n", extra, n);
        grid_free(g);
        fclose(f);
        return -1;
    }

    *n_gen = gens;
    fclose(f);
    return 0;
}

int life_write(FILE *out, const grid *g, long long n_gen) {
    size_t live = 0;
    size_t total = g->rows * g->cols;

    for (size_t i = 0; i < total; i++) {
        live += g->cells[i];
    }
    if (fprintf(out, "%lld\n%zu %zu\n%zu\n", n_gen, g->rows, g->cols, live) < 0) {
        return -1;
    }
    for (size_t r = 0; r < g->rows; r++) {
        for (size_t c = 0; c < g->cols; c++) {
            if (GRID_AT(g, r, c) && fprintf(out, "%zu %zu\n", r, c) < 0) {
                return -1;
            }
        }
    }
    return 0;
}

int life_neighbours(const grid *g, size_t r, size_t c) {
    int count = 0;
    size_t r0 = (r > 0) ? r - 1 : 0;
    size_t r1 = (r + 1 < g->rows) ? r + 1 : r;
    size_t c0 = (c > 0) ? c - 1 : 0;
    size_t c1 = (c + 1 < g->cols) ? c + 1 : c;

    for (size_t i = r0; i <= r1; i++) {
        for (size_t j = c0; j <= c1; j++) {
            count += GRID_AT(g, i, j);
        }
    }
    return count - GRID_AT(g, r, c);
}

static void step_edge_cell(const grid *cur, grid *next, size_t r, size_t c) {
    int n = life_neighbours(cur, r, c);
    GRID_AT(next, r, c) = (unsigned char)((n == 3) | ((n == 2) & GRID_AT(cur, r, c)));
}

void life_step_rows(const grid *cur, grid *next, size_t row_begin, size_t row_end) {
    size_t cols = cur->cols;

    for (size_t r = row_begin; r < row_end; r++) {
        if (r == 0 || r + 1 >= cur->rows || cols < 3) {
            for (size_t c = 0; c < cols; c++) {
                step_edge_cell(cur, next, r, c);
            }
            continue;
        }

        const unsigned char *restrict up = cur->cells + (r - 1) * cols;
        const unsigned char *restrict mid = cur->cells + r * cols;
        const unsigned char *restrict down = cur->cells + (r + 1) * cols;
        unsigned char *restrict out = next->cells + r * cols;

        step_edge_cell(cur, next, r, 0);
        for (size_t c = 1; c + 1 < cols; c++) {
            unsigned char n = (unsigned char)(up[c - 1] + up[c] + up[c + 1] + mid[c - 1] +
                                              mid[c + 1] + down[c - 1] + down[c] +
                                              down[c + 1]);
            out[c] = (unsigned char)((n == 3) | ((n == 2) & mid[c]));
        }
        step_edge_cell(cur, next, r, cols - 1);
    }
}

void life_step(const grid *cur, grid *next) {
    life_step_rows(cur, next, 0, cur->rows);
}

void life_step_cols(const grid *cur, grid *next, size_t col_begin, size_t col_end) {
    size_t cols = cur->cols;

    if (col_begin >= col_end) {
        return;
    }

    for (size_t r = 0; r < cur->rows; r++) {
        // Primeira e última linha continuam usando o tratamento seguro de borda
        if (r == 0 || r + 1 >= cur->rows) {
            for (size_t c = col_begin; c < col_end; c++) {
                step_edge_cell(cur, next, r, c);
            }
            continue;
        }

        const unsigned char *restrict up = cur->cells + (r - 1) * cols;
        const unsigned char *restrict mid = cur->cells + r * cols;
        const unsigned char *restrict down = cur->cells + (r + 1) * cols;
        unsigned char *restrict out = next->cells + r * cols;

        size_t c_start = col_begin;
        size_t c_stop = col_end;

        if (c_start == 0) {
            step_edge_cell(cur, next, r, 0);
            c_start = 1;
        }

        if (c_stop == cols && cols > 1) {
            step_edge_cell(cur, next, r, cols - 1);
            c_stop = cols - 1;
        }

        for (size_t c = c_start; c < c_stop; c++) {
            unsigned char n = (unsigned char)(up[c - 1] + up[c] + up[c + 1] +
            mid[c - 1] + mid[c + 1] +
            down[c - 1] + down[c] + down[c + 1]);
            out[c] = (unsigned char)((n == 3) | ((n == 2) & mid[c]));
        }
    }
}
