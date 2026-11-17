/*
 * life.h - Public interface of the Game of Life core shared by the sequential
 * and Pthreads programs.
 *
 * The world is a rows x cols grid stored row-major in one contiguous array
 * (1 = alive); GRID_AT(g, r, c) accesses cell (r, c). The world is bounded:
 * cells outside the grid are always dead.
 *
 * - grid_alloc / grid_free: allocate a zero-filled grid (returns -1 on zero
 *   dimensions, size overflow or out of memory) and release it.
 * - life_load: read and validate the input file (N_GEN, L C, N, then N pairs
 *   X Y); on error prints a message to stderr and returns -1.
 * - life_write: print the world in the input format, live cells in row-major
 *   order.
 * - life_neighbours: number of live neighbours (0..8) of a cell.
 * - life_step_rows: compute rows [row_begin, row_end) of the next generation
 *   reading only from cur; threads may call it concurrently on disjoint row
 *   ranges. Interior cells take a fast row-pointer path and borders the
 *   bounds-checked life_neighbours; both give identical results. life_step
 *   applies it to the whole grid.
 * - life_step_cols: same as life_step_rows for columns [col_begin, col_end);
 *   threads may call it concurrently on disjoint column ranges.
 */
#ifndef LIFE_H
#define LIFE_H

#include <stddef.h>
#include <stdio.h>

typedef struct {
    size_t rows;
    size_t cols;
    unsigned char *cells;
} grid;

#define GRID_AT(g, r, c) ((g)->cells[(size_t)(r) * (g)->cols + (size_t)(c)])

int grid_alloc(grid *g, size_t rows, size_t cols);

void grid_free(grid *g);

int life_load(const char *path, grid *g, long long *n_gen);

int life_write(FILE *out, const grid *g, long long n_gen);

int life_neighbours(const grid *g, size_t r, size_t c);

void life_step_rows(const grid *cur, grid *next, size_t row_begin, size_t row_end);

void life_step_cols(const grid *cur, grid *next, size_t col_begin, size_t col_end);

void life_step(const grid *cur, grid *next);

#endif
