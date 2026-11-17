# Conway's Game of Life in C

Sequential and Pthreads implementations on a bounded
world: cells outside the grid are always dead, there is no wrap-around.

## Build, run, test

```
make            # builds ./life_seq, ./life_par and ./life_par_cols (gcc, -std=c11 -O3 -Wall -Wextra -Wpedantic -Werror)
./life_seq tests/inputs/glider.txt
./life_par tests/inputs/glider.txt 4    # 4 threads; omit T to use all online CPUs
make test       # suite for life_seq and life_par, plus life_par with T = 1 2 3 4 8
make tsan       # builds ./life_par_tsan (ThreadSanitizer) and runs it with T = 1 2 3 4
make clean
```

`life_par input.txt [T]` prints exactly the same output as `life_seq`. T must be an
integer from 1 to 4096 (otherwise an error is printed and the exit status is 2);
if T exceeds the number of rows it is clamped to the number of rows. Rows are
split into T contiguous bands, with one barrier per generation. `life_par_cols` has
the same interface but splits the columns instead; it exists to compare the two
decompositions (`make bench-all` benchmarks both, `make perf-compare` runs
`perf stat` on both).

## Live view: watch the threads work

```
make view                                   # random 128x128 world, row bands
python3 tools/life_view.py tests/inputs/glider.txt --threads 3 --mode cols
make view-check                             # no window: compares with life_seq
```

`tools/life_view.py` is a teaching tool, separate from the measured programs. It
loads `src/life.c` as a shared library (`build/liblife.so`, built on first use) and
runs the real C step with the same structure as `life_par`: T threads created once,
one band each, one barrier per generation, private cur/next pointers swapped after
the barrier. The window colours each thread's band, so you can see how rows or
columns are divided, and draws one bar per thread with the time spent computing its
band and the time spent waiting at the barrier for the slowest thread. Play, Pause
(all threads stop at the barrier), Step (exactly one generation) and Reset are on the
side panel, together with the world (an input file or a random world), the
decomposition, the number of threads and a delay per generation. Large worlds are
shown subsampled; only the two grids and the frame on screen are kept in memory.
It needs numpy and tkinter (`python3-tk`). Timings in the window include Python
overhead and are for illustration; use the C programs and `tools/bench.py` for
measurements.

## Input generator and profiling

```
python3 tools/gen_input.py L C density N_GEN seed [-o FILE]
make profile    # builds ./life_seq_pg (-pg -fno-inline), runs it on a generated
                # 2000x2000, 200-generation input, writes results/gprof_seq.txt
```

`gen_input.py` writes a random input file in the format below: each cell is alive
with probability `density` (0..1), and the same arguments always produce the same
file. Output goes to stdout unless `-o` is given. `make profile` keeps the large
generated input under `build/`; `make clean` removes it but keeps `results/`.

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

## Benchmarks

On the many-core machine run one command from the project root:

```
tools/run_bench.sh            # or: make bench; extra arguments go to tools/bench.py (--smt, --perf, --sizes ...)
```

It builds and tests the programs, benchmarks `life_seq` and `life_par` and draws the
charts. Send back the whole folder `results/<hostname>/` (`bench.csv`, `machine.txt`,
`plots/`). `make bench-quick` does a short run (about a minute on a 2-core machine)
and `python3 tools/bench.py --help` lists the options; plotting needs matplotlib
(`pip install --user matplotlib`).

Speedup and efficiency are referenced to physical cores, not hyper-threads: thread
counts above the physical core count run only with `--smt` (or an explicit
`--threads`), are flagged `beyond_physical=1` in the CSV and are drawn in a separate
region of the plots. Grid sizes are chosen around the L1d/L2/L3 sizes read from
`lscpu -C`, so the cache chart (ns per cell-generation vs working set) shows the cache
level each two-grid working set fits in. Runs are pinned to one logical CPU per
physical core with `taskset` unless `--no-pin` is given; `LIFE_TIMING=1` makes both
programs print the generation-loop time to stderr.

## Report

The technical report is LaTeX source in `report/main.tex` (Portuguese). Every number
and chart in it is generated from the benchmark results:

```
make report-data                       # tables, macros and figures from the result folders
cd report && pdflatex main.tex && pdflatex main.tex
```

`report/environments.txt` lists one environment per line as `LABEL RESULTS_DIR MODEL NAME`
(for example `A results/p-550xcj550xcr Intel Celeron 5205U`). To add the second
computer, copy its `results/<hostname>/` folder into `results/` (it needs `bench.csv` and
`machine.txt`), replace `CHANGE_ME` in the `B` line with `<hostname>` and run
`make report-data` again; until then environment B shows marked placeholders. The script
writes `report/generated/*.tex` and `report/figures/<LABEL>_*.pdf` (Portuguese charts made
by `tools/plot.py --lang pt`). It needs matplotlib for the figures; `tools/plot.py` also
accepts `--lang pt|en` and `--prefix NAME` when used on its own.

## Source package

```
make dist       # writes game-of-life-pthreads.tar.gz (src/, Makefile, README.md, tests/, tools/)
```

The extracted tree builds with `make` or with plain
`gcc -pthread -O2 -o life_par src/life.c src/life_par.c`.
