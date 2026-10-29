# Conway's Game of Life in C

Sequential implementation (a Pthreads version will be added later) on a bounded
world: cells outside the grid are always dead, there is no wrap-around.

## Build, run, test

```
make            # builds ./life_seq (gcc, -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror)
./life_seq tests/inputs/glider.txt
make test       # runs tests/run_tests.sh against every case
make clean
```

## Input format

Whitespace-separated integers:

```
N_GEN        number of generations to simulate (>= 0)
L C          rows and columns of the world (both > 0)
N            number of live cells
X Y          N lines: row X (0..L-1) and column Y (0..C-1) of a live cell
```

Duplicate coordinates are allowed (the cell just stays alive). Invalid input
(out-of-range or negative values, zero dimensions, truncated file, non-numeric
token, extra data after the N cells, missing file) prints a message on stderr and
exits with a non-zero status. Wrong argument count exits with status 2.

## Output format

Same as the input: the `N_GEN` value read, the `L C` line, the number of live
cells, then one `X Y` line per live cell in row-major order, so outputs can be
compared with `diff`.

## Rules

A live cell with fewer than 2 or more than 3 live neighbours dies, with 2 or 3 it
survives; a dead cell with exactly 3 live neighbours becomes alive.
