# Makefile - Builds the Game of Life programs and runs the test suite.
#
# Targets: all (default), life_seq, test, clean.
# Binaries are placed in the project root. Warnings are treated as errors.

CC      := gcc
CFLAGS  := -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror

LIFE_OBJ := build/life.o

all: life_seq

life_seq: build/life_seq.o $(LIFE_OBJ)
	$(CC) $(CFLAGS) -o $@ $^

build/%.o: src/%.c src/life.h | build
	$(CC) $(CFLAGS) -c -o $@ $<

build:
	mkdir -p build

test: life_seq
	BIN=./life_seq ./tests/run_tests.sh

clean:
	rm -rf build life_seq

.PHONY: all test clean
