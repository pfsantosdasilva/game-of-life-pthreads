#!/usr/bin/env python3
# gen_input.py - Writes a random Game of Life input file (N_GEN, "L C", N, then
# N lines "X Y" in row-major order, no duplicates) to stdout or to a file.
# Each cell is alive with probability DENSITY; the same arguments always give a
# byte-identical file because the generator is seeded with random.Random(SEED).
# Usage: gen_input.py L C DENSITY N_GEN SEED [-o FILE]

import argparse
import random
import sys


def parse_args():
    parser = argparse.ArgumentParser(
        description="Generate a random Game of Life input file.")
    parser.add_argument("L", type=int, help="number of rows (>= 1)")
    parser.add_argument("C", type=int, help="number of columns (>= 1)")
    parser.add_argument("density", type=float,
                        help="probability that a cell is alive (0..1)")
    parser.add_argument("n_gen", type=int, help="generations to simulate (>= 0)")
    parser.add_argument("seed", type=int, help="random seed")
    parser.add_argument("-o", "--output", help="output file (default: stdout)")
    args = parser.parse_args()
    if args.L < 1 or args.C < 1:
        parser.error("L and C must be >= 1")
    if not 0.0 <= args.density <= 1.0:
        parser.error("density must be between 0 and 1")
    if args.n_gen < 0:
        parser.error("N_GEN must be >= 0")
    return args


def generate(args):
    rng = random.Random(args.seed)
    rand = rng.random
    density = args.density
    cols = range(args.C)
    lines = []
    for x in range(args.L):
        prefix = "%d " % x
        lines.extend([prefix + str(y) for y in cols if rand() < density])
    return lines


def main():
    args = parse_args()
    lines = generate(args)
    text = "%d\n%d %d\n%d\n" % (args.n_gen, args.L, args.C, len(lines))
    if lines:
        text += "\n".join(lines) + "\n"
    if args.output:
        with open(args.output, "w") as out:
            out.write(text)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
