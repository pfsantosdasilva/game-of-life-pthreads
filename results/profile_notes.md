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
