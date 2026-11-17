# Makefile - Builds the Game of Life programs and runs the test suite.
#
# Targets: all (default, builds life_seq and life_par), life_seq, life_par,
# life_seq_pg, profile, test, tsan, bench, bench-quick, bench-all, perf-compare,
# view, view-check, report-data, dist, clean.
# Binaries are placed in the project root. Warnings are treated as errors.
# test runs the suite for life_seq and life_par, then every valid input through
# life_par with several thread counts. tsan builds life_par_tsan (objects in
# build/tsan/) with ThreadSanitizer and runs it over the test inputs under
# setarch -R (ASLR off), because TSan aborts on some kernels with high mmap
# randomisation.
# life_seq_pg is built with -pg -fno-inline so gprof can attribute time to each
# function separately; its objects live in build/pg/. profile writes
# results/gprof_seq_opt.txt (profile of the optimised kernel) from a generated
# input kept under build/; results/gprof_seq.txt is the committed profile of the
# original per-cell kernel and is not regenerated.
# bench runs tools/run_bench.sh (build, tests, full benchmark, plots) and
# bench-quick runs a short benchmark with tools/bench.py --quick followed by
# tools/plot.py; both write into results/<hostname>/, which clean never removes.
# view opens tools/life_view.py, a live window that runs the C kernel from
# build/liblife.so (src/life.c as a shared library) with Python threads and
# shows each thread's band, its compute time and its barrier wait; view-check
# runs it without a window on every test input (rows and columns, 1, 3 and 8
# threads) and compares the result with life_seq.
# report-data runs tools/report_data.py, which turns the result folders listed in
# report/environments.txt into the LaTeX tables, macros and figures of the report.
# dist writes game-of-life-pthreads.tar.gz with src/, Makefile, README.md, tests/
# and tools/ under one top-level directory (no build outputs, results or report).

CC      := gcc
CFLAGS  := -std=c11 -O3 -Wall -Wextra -Wpedantic -Werror -pthread
TSANFLAGS := -std=c11 -g -O1 -pthread -fsanitize=thread

THREAD_COUNTS := 1 2 3 4 8
TSAN_THREADS  := 1 2 3 4
TSAN_OBJ := build/tsan/life_par.o build/tsan/life.o

LIFE_OBJ := build/life.o

PGFLAGS := -std=c11 -O3 -pg -fno-inline
PG_OBJ  := build/pg/life_seq.o build/pg/life.o

PROFILE_INPUT := build/profile_input.txt

all: life_seq life_par life_par_cols

life_seq: build/life_seq.o $(LIFE_OBJ)
	$(CC) $(CFLAGS) -o $@ $^

life_par: build/life_par.o $(LIFE_OBJ)
	$(CC) $(CFLAGS) -o $@ $^

life_par_cols: build/life_par_cols.o $(LIFE_OBJ)
	$(CC) $(CFLAGS) -o $@ $^

build/%.o: src/%.c src/life.h | build
	$(CC) $(CFLAGS) -c -o $@ $<

build:
	mkdir -p build

build/pg:
	mkdir -p build/pg

life_seq_pg: $(PG_OBJ)
	$(CC) $(PGFLAGS) -o $@ $^

build/pg/%.o: src/%.c src/life.h | build/pg
	$(CC) $(PGFLAGS) -c -o $@ $<

profile: life_seq_pg | build
	python3 tools/gen_input.py 2000 2000 0.3 200 42 -o $(PROFILE_INPUT)
	mkdir -p results
	./life_seq_pg $(PROFILE_INPUT) > /dev/null
	gprof -b ./life_seq_pg gmon.out > results/gprof_seq_opt.txt
	rm -f gmon.out

build/liblife.so: src/life.c src/life.h | build
	$(CC) $(CFLAGS) -fPIC -shared -o $@ src/life.c

view: build/liblife.so
	python3 tools/life_view.py

view-check: build/liblife.so life_seq
	for f in tests/inputs/*.txt; do for m in rows cols; do for t in 1 3 8; do \
		python3 tools/life_view.py --check --mode $$m --threads $$t $$f || exit 1; \
	done; done; done

perf-compare: life_par life_par_cols
	./tools/compare_perf.sh

build/tsan:
	mkdir -p build/tsan

build/tsan/%.o: src/%.c src/life.h | build/tsan
	$(CC) $(TSANFLAGS) -c -o $@ $<

life_par_tsan: $(TSAN_OBJ)
	$(CC) $(TSANFLAGS) -o $@ $^

test: life_seq life_par
	BIN=./life_seq ./tests/run_tests.sh
	BIN=./life_par ./tests/run_tests.sh
	BIN=./life_par THREADS="$(THREAD_COUNTS)" ./tests/run_tests.sh

tsan: life_par_tsan
	setarch -R env BIN=./life_par_tsan THREADS="$(TSAN_THREADS)" TSAN_OPTIONS="halt_on_error=1 exitcode=66" ./tests/run_tests.sh

bench:
	./tools/run_bench.sh

bench-quick: life_seq life_par
	python3 tools/bench.py --quick
	python3 tools/plot.py results/$$(hostname | cut -d. -f1)/bench.csv

report-data:
	python3 tools/report_data.py

bench-all: all test
	./tools/run_bench.sh --perf --out results/linhas
	./tools/run_bench.sh --perf --out results/colunas --par-bin life_par_cols
	./tools/compare_perf.sh

DIST_NAME := game-of-life-pthreads

dist:
	rm -f $(DIST_NAME).tar.gz
	tar --transform 's,^,$(DIST_NAME)/,' --exclude='__pycache__' -czf $(DIST_NAME).tar.gz src Makefile README.md tests tools

clean:
	rm -rf build life_seq life_par life_par_cols life_par_tsan life_seq_pg gmon.out

.PHONY: all test tsan clean profile bench bench-quick report-data dist perf-compare bench-all view view-check
