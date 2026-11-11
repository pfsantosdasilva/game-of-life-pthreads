# Sequential profile notes (gprof)

Command: `make profile`

- Input: `tools/gen_input.py 2000 2000 0.3 200 42` (2000x2000 world, density 0.3,
  200 generations, seed 42; about 1.2 million live cells), kept in `build/`.
- Build: `gcc -std=c11 -O2 -pg -fno-inline` (`life_seq_pg`). `-fno-inline` is
  deliberate: without it the compiler inlines `life_neighbours` into
  `life_step_rows` and gprof could not attribute time to each separately.
- Machine: Intel(R) Celeron(R) CPU 5205U @ 1.90GHz, `nproc` = 2.

## Wall times (same input, 200 generations)

| Binary | Wall time |
| --- | --- |
| `./life_seq` (normal `-O2` build, inlining on) | 20.6 s |
| `./life_seq_pg` (`-pg -fno-inline`) | 37.2 s |

Profiling and disabled inlining cost about 1.8x. The 800 million calls to
`life_neighbours` (4 million cells x 200 generations) pay the `-pg` call-counting
overhead, so the absolute gprof seconds (12.86 s sampled) are lower than the wall
time; only the proportions are meaningful.

## Flat profile (top entries)

| % time | self s | calls | function |
| --- | --- | --- | --- |
| 80.40 | 10.34 | 800000000 | `life_neighbours` |
| 19.13 | 2.46 | 200 | `life_step_rows` |
| 0.23 | 0.03 | 1 | `life_write` |
| 0.16 | 0.02 | 2401402 | `read_value` (input parsing) |
| 0.08 | 0.01 | 1 | `life_load` |
| 0.00 | 0.00 | 200 | `life_step` |

Full report with call graph: `results/gprof_seq.txt`.

## Conclusion

`life_neighbours` and `life_step_rows` together account for 99.5% of the run time
(call graph: `life_step_rows` inclusive 99.5%). Reading the input
(`life_load`, `read_value`) and writing the output (`life_write`) are about 0.5%
combined, so I/O is negligible.

The generation loop is therefore the part to parallelise. Each cell of generation
g+1 depends only on the cells of generation g, so the rows of the next grid can be
split among threads that all read the same current grid, with a barrier between
generations. By Amdahl's law the serial fraction (about 0.5%) allows a near-linear
speedup, limited here by the 2 cores of this machine.

# Profile after the cache-friendly kernel (`results/gprof_seq_opt.txt`)

The profile above (`results/gprof_seq.txt`) is the original version, kept as the
starting point. It shows the cost was the per-cell call to `life_neighbours`
(800 M calls, each with bounds checks and 9 loads). `life_step_rows` was rewritten:
interior cells are computed from three row pointers (above, current, below) with an
independent per-cell neighbour sum and the branch-free rule
`next = (n == 3) | ((n == 2) & alive)`. With no loop-carried dependency, gcc `-O3`
vectorises the loop with 16-byte SSE vectors (16 cells per instruction). Only the
first/last grid rows and first/last columns still use `life_neighbours`. Build flags
went from `-O2` to `-O3`. `make profile` now writes `results/gprof_seq_opt.txt`
(same input: 2000x2000, density 0.3, 200 generations).

| Metric (2000x2000, 200 generations, 800 M cell-generations) | Original | Optimised |
| --- | --- | --- |
| generation loop (`LIFE_TIMING=1`) | about 20.6 s (25.8 ns/cell-gen) | 0.343 s (0.43 ns/cell-gen) |
| whole run (`./life_seq`, wall) | about 20.6 s | 0.71 s |
| `life_neighbours` calls | 800,000,000 | 1,599,200 (borders only) |

Where the time goes now (gprof, `-O3 -pg -fno-inline`):

| % time | self s | calls | function |
| --- | --- | --- | --- |
| 69.4 | 0.25 | 200 | `life_step_rows` (vectorised interior) |
| 8.3 | 0.03 | 1,599,200 | `life_neighbours` (border cells) |
| 8.3 | 0.03 | 1 | `life_write` (output) |
| 5.6 | 0.02 | 2,401,402 | `read_value` (input parsing) |

Consequences for the parallel version:
- The kernel is about 60x faster. Each cell-generation now moves about 3 bytes read
  plus 1 written in about 0.4 ns. A single core still does not saturate memory
  bandwidth, but many cores together can. Large grids (working set above L3) are
  then expected to scale worse than grids that fit in cache. This is the cache /
  memory-bandwidth effect the many-core benchmark is designed to show.
- Input parsing and output are now about half of the whole run (0.71 s wall vs 0.34 s
  loop), so the serial fraction of the *program* is large. The benchmark times only
  the generation loop (the parallelised part). The report must state this, and
  discuss Amdahl's law for the whole program.
- On small grids the per-row border cells and the barrier per generation are a larger
  share of the work, so they scale worse (overhead, not cache).
