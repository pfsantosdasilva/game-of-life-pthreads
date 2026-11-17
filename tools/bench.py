#!/usr/bin/env python3
# bench.py - Benchmark driver for life_seq and life_par (Python 3 standard
# library only).
#
# It detects the machine (physical cores as unique (core, socket) pairs from
# "lscpu -p", logical CPUs, SMT on/off, L1d/L2/L3 sizes from "lscpu -C"), then
# for every grid size generates a random input (density 0.3, fixed seed) with
# gen_input.py under build/, scales the number of generations so every run does
# about --work cell-generations, runs life_seq (baseline) and life_par for each
# thread count with --reps repetitions (median and standard deviation of the
# loop time reported through LIFE_TIMING=1), and checks that every life_par
# output equals the life_seq output of the same input (aborts otherwise).
#
# Thread counts: by default 1, 2, 4, 8, ... up to the physical core count plus
# the exact physical count; hyper-thread counts above it are added only with
# --smt. Any thread count above the physical cores is flagged beyond_physical=1
# (smt=1 when it still fits in the logical CPUs). Unless --no-pin is given and
# taskset exists, runs with at most as many threads as physical cores are pinned
# to one logical CPU per physical core. With --perf, cache-references,
# cache-misses and LLC-load-misses are collected with "perf stat" around the
# whole process (input parsing and output included) and skipped with a note when
# perf is missing or not permitted.
#
# Output (default results/<hostname>/): bench.csv, with one row per size and
# program (program=seq has threads=0 and speedup=1; program=par rows include
# threads=1 to expose the cost of the parallel code itself) and machine.txt with
# the machine description. The CSV repeats the physical core count and the cache
# sizes in every row so that plot.py needs nothing else.
#
# Usage: bench.py [--quick] [--threads 1,2,4] [--sizes 256,512] [--reps R]
#                 [--work CELLGENS] [--min-gens G] [--smt] [--perf] [--no-pin]
#                 [--out DIR] [--par-bin PROGRAM]
#
# --par-bin selects the parallel program to measure (default life_par; for
# example life_par_cols for the column-band version).

import argparse
import csv
import datetime
import hashlib
import os
import platform
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DENSITY = "0.3"
SEED = "42"
PERF_EVENTS = ["cache-references", "cache-misses", "LLC-load-misses"]
PERF_COLUMNS = ["cache_references", "cache_misses", "llc_load_misses"]
COLUMNS = ["program", "rows", "cols", "working_set_bytes", "cache_level",
           "threads", "smt", "beyond_physical", "gens", "reps", "time_s",
           "time_stddev_s", "ns_per_cell_gen", "speedup", "efficiency",
           "physical_cores", "logical_cores", "l1d_bytes", "l2_bytes",
           "l3_bytes"] + PERF_COLUMNS


def parse_args():
    p = argparse.ArgumentParser(
        description="Benchmark life_seq and life_par over grid sizes and "
        "thread counts; writes bench.csv and machine.txt.")
    p.add_argument("--quick", action="store_true",
                   help="small sizes (128..1024), small work, 2 reps: about a "
                   "minute on a 2-core machine")
    p.add_argument("--threads", help="comma separated thread counts (default: "
                   "powers of two up to the physical cores plus the exact "
                   "physical count)")
    p.add_argument("--sizes", help="comma separated square grid sides (default: "
                   "128,256,512,1024,2048,4096,8192)")
    p.add_argument("--reps", type=int, help="repetitions per measurement, "
                   "median and stddev are reported (default 5, quick 2)")
    p.add_argument("--work", type=float, help="target cell-generations per "
                   "run, sets the number of generations (default 2e10, quick "
                   "1e9)")
    p.add_argument("--min-gens", type=int, default=5,
                   help="lower bound on generations per run (default 5)")
    p.add_argument("--smt", action="store_true",
                   help="also run thread counts up to the logical CPUs "
                   "(hyper-threads), flagged in the CSV")
    p.add_argument("--perf", action="store_true",
                   help="collect cache-references, cache-misses and "
                   "LLC-load-misses with perf stat when available")
    p.add_argument("--no-pin", action="store_true",
                   help="do not pin runs to one logical CPU per physical core")
    p.add_argument("--out", help="output directory (default "
                   "results/<hostname>)")
    p.add_argument("--par-bin", default="life_par",
                   help="parallel program to measure, relative to the project "
                   "root (default life_par)")
    args = p.parse_args()
    if args.reps is None:
        args.reps = 2 if args.quick else 5
    if args.work is None:
        args.work = 1e9 if args.quick else 2e10
    if args.reps < 1 or args.work <= 0 or args.min_gens < 1:
        p.error("--reps, --work and --min-gens must be positive")
    try:
        default_sizes = "128,256,512,1024" if args.quick else \
            "128,256,512,1024,2048,4096,8192"
        args.sizes = parse_int_list(args.sizes or default_sizes)
        args.threads = parse_int_list(args.threads) if args.threads else None
    except ValueError:
        p.error("--sizes and --threads need comma separated positive integers")
    return args


def parse_int_list(text):
    values = [int(x) for x in text.split(",") if x.strip()]
    if not values or any(v < 1 for v in values):
        raise ValueError(text)
    return values


def run_cmd(cmd):
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True)
    except OSError:
        return None
    if r.returncode != 0:
        return None
    return r.stdout


def detect_cpus():
    pairs = {}
    out = run_cmd(["lscpu", "-p=CPU,CORE,SOCKET"])
    if out:
        for line in out.splitlines():
            if not line[:1].isdigit():
                continue
            f = line.split(",")
            if len(f) >= 3 and f[0].isdigit():
                pairs.setdefault((f[1], f[2]), []).append(int(f[0]))
    source = "lscpu -p"
    if not pairs:
        source = "/proc/cpuinfo"
        try:
            with open("/proc/cpuinfo") as fh:
                blocks = fh.read().split("\n\n")
            for b in blocks:
                kv = dict(
                    (k.strip(), v.strip())
                    for k, _, v in (ln.partition(":") for ln in b.splitlines()))
                if "processor" in kv and "core id" in kv:
                    key = (kv["core id"], kv.get("physical id", "0"))
                    pairs.setdefault(key, []).append(int(kv["processor"]))
        except (OSError, ValueError):
            pairs = {}
    if not pairs:
        source = "os.cpu_count"
        n = os.cpu_count() or 1
        return n, n, list(range(n)), source
    logical = sum(len(v) for v in pairs.values())
    cpus = sorted(min(v) for v in pairs.values())
    return len(pairs), logical, cpus, source


def to_bytes(text):
    m = re.match(r"^([\d.]+)\s*([KMGT]?)", text.strip())
    if not m:
        return 0
    mult = {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}
    return int(float(m.group(1)) * mult[m.group(2)])


def detect_caches():
    one = {}
    allsz = {}
    out = run_cmd(["lscpu", "-C", "-B"]) or run_cmd(["lscpu", "-C"])
    if out:
        for line in out.splitlines():
            m = re.match(r"^(L[123][di]?)\s+(\S+(?:\s*[KMGT]i?B)?)\s+"
                         r"(\S+(?:\s*[KMGT]i?B)?)\s", line)
            if m:
                one[m.group(1)] = to_bytes(m.group(2))
                allsz[m.group(1)] = to_bytes(m.group(3))
    if not one:
        base = "/sys/devices/system/cpu/cpu0/cache"
        try:
            for d in sorted(os.listdir(base)):
                if not d.startswith("index"):
                    continue
                with open(os.path.join(base, d, "level")) as fh:
                    level = fh.read().strip()
                with open(os.path.join(base, d, "type")) as fh:
                    kind = fh.read().strip()
                with open(os.path.join(base, d, "size")) as fh:
                    size = to_bytes(fh.read())
                if kind == "Data":
                    one["L%sd" % level] = size
                elif kind == "Unified":
                    one["L%s" % level] = size
        except OSError:
            pass
    return one, allsz


def smt_state(physical, logical):
    return "on" if logical > physical else "off"


def default_threads(physical, logical, smt):
    counts = set()
    t = 1
    while t <= physical:
        counts.add(t)
        t *= 2
    counts.add(physical)
    if smt and logical > physical:
        t = 1
        while t <= logical:
            if t > physical:
                counts.add(t)
            t *= 2
        counts.add(logical)
    return sorted(counts)


def cache_level(ws, caches):
    for name, key in (("L1d", "L1d"), ("L2", "L2"), ("L3", "L3")):
        size = caches.get(key, 0)
        if size and ws <= size:
            return name
    return "RAM" if caches.get("L3") or caches.get("L2") else "unknown"


def perf_usable():
    if shutil.which("perf") is None:
        return False, "perf not found"
    r = subprocess.run(["perf", "stat", "-x,", "-e", ",".join(PERF_EVENTS),
                        "true"], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True)
    if r.returncode != 0:
        return False, "perf stat not permitted or failed (perf_event_paranoid?)"
    vals = parse_perf(r.stderr)
    if all(v is None for v in vals.values()):
        return False, "perf counters not supported on this machine"
    return True, ""


def parse_perf(text):
    vals = dict((c, None) for c in PERF_COLUMNS)
    for line in text.splitlines():
        f = line.split(",")
        if len(f) < 3:
            continue
        for ev, col in zip(PERF_EVENTS, PERF_COLUMNS):
            if f[2].startswith(ev):
                try:
                    vals[col] = int(f[0])
                except ValueError:
                    vals[col] = None
    return vals


class Runner:
    def __init__(self, args, cpus, physical):
        self.perf = args.perf
        self.cpus = cpus
        self.physical = physical
        self.pin = (not args.no_pin and shutil.which("taskset") is not None
                    and len(cpus) == physical)
        self.env = dict(os.environ, LIFE_TIMING="1")

    def command(self, base, threads):
        cmd = list(base)
        if self.perf:
            cmd = ["perf", "stat", "-x,", "-e", ",".join(PERF_EVENTS),
                   "--"] + cmd
        if self.pin and threads <= self.physical:
            cpulist = ",".join(str(c) for c in self.cpus[:max(threads, 1)])
            cmd = ["taskset", "-c", cpulist] + cmd
        return cmd

    def run(self, base, threads):
        r = subprocess.run(self.command(base, threads),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=self.env)
        err = r.stderr.decode("utf-8", "replace")
        m = re.search(r"^time_s=([0-9.eE+-]+)\s*$", err, re.M)
        if r.returncode != 0 or not m:
            raise SystemExit("error: %s failed (rc=%d): %s" %
                             (" ".join(base), r.returncode, err.strip()))
        digest = hashlib.sha256(r.stdout).hexdigest()
        return float(m.group(1)), digest, parse_perf(err) if self.perf else {}


def measure(runner, base, threads, reps, expect=None):
    times = []
    perfs = []
    digest = None
    for _ in range(reps):
        t, d, pv = runner.run(base, threads)
        if expect is not None and d != expect:
            raise SystemExit("error: output of %s differs from life_seq"
                             % " ".join(base))
        digest = d
        times.append(t)
        perfs.append(pv)
    med = statistics.median(times)
    sd = statistics.stdev(times) if len(times) > 1 else 0.0
    pmed = {}
    for col in PERF_COLUMNS:
        vals = [p[col] for p in perfs if p.get(col) is not None]
        pmed[col] = int(statistics.median(vals)) if vals else ""
    return med, sd, digest, pmed


def write_machine(path, args, physical, logical, source, cpus, one, allsz,
                  runner, perf_note):
    def sh(cmd):
        out = run_cmd(cmd)
        return out.rstrip() if out else "unavailable"

    lines = [
        "hostname: %s" % socket.gethostname(),
        "date: %s" % datetime.datetime.now().astimezone().isoformat(),
        "physical_cores: %d (unique core/socket pairs, source: %s)" %
        (physical, source),
        "logical_cpus: %d" % logical,
        "smt: %s" % smt_state(physical, logical),
        "nproc: %s" % sh(["nproc"]),
        "cache_one_size_bytes: " + " ".join(
            "%s=%d" % kv for kv in sorted(one.items())),
        "cache_all_size_bytes: " + " ".join(
            "%s=%d" % kv for kv in sorted(allsz.items())),
        "pinning: %s" % (
            "taskset -c <first N of %s> for runs with threads <= %d physical "
            "cores" % (",".join(str(c) for c in cpus), physical)
            if runner.pin else "off"),
        "perf: %s" % ("on" if args.perf and not perf_note else
                      ("off (%s)" % perf_note if perf_note else "off")),
        "command: %s" % " ".join(sys.argv),
        "work_cell_generations: %g" % args.work,
        "density: %s seed: %s" % (DENSITY, SEED),
        "",
        "gcc --version:",
        sh(["gcc", "--version"]).split("\n")[0],
        "",
        "uname -a:",
        " ".join(platform.uname()),
        "",
        "lscpu:",
        sh(["lscpu"]),
        "",
        "lscpu -C:",
        sh(["lscpu", "-C"]),
        "",
    ]
    with open(path, "w") as fh:
        fh.write("\n".join(lines))


def main():
    args = parse_args()
    seq_bin = os.path.join(ROOT, "life_seq")
    par_bin = os.path.join(ROOT, args.par_bin)
    for b in (seq_bin, par_bin):
        if not os.access(b, os.X_OK):
            sys.exit("error: %s not found, run 'make' first" % b)

    physical, logical, cpus, source = detect_cpus()
    one, allsz = detect_caches()
    caches = {"L1d": one.get("L1d", 0), "L2": one.get("L2", 0),
              "L3": one.get("L3", 0)}
    threads = args.threads or default_threads(physical, logical, args.smt)
    host = socket.gethostname().split(".")[0]
    out_dir = args.out or os.path.join(ROOT, "results", host)
    os.makedirs(out_dir, exist_ok=True)

    perf_note = ""
    if args.perf:
        ok, perf_note = perf_usable()
        if not ok:
            print("note: --perf skipped: %s" % perf_note)
            args.perf = False

    runner = Runner(args, cpus, physical)
    print("machine: %d physical cores, %d logical CPUs (SMT %s), caches "
          "L1d=%d L2=%d L3=%d bytes" % (physical, logical,
                                        smt_state(physical, logical),
                                        caches["L1d"], caches["L2"],
                                        caches["L3"]))
    print("threads: %s  sizes: %s  reps: %d  pinning: %s" % (
        threads, args.sizes, args.reps, "on" if runner.pin else "off"))
    if caches["L3"] and 2 * max(args.sizes) ** 2 <= 2 * caches["L3"]:
        print("note: the largest size fits in about 2x L3; add a bigger size "
              "with --sizes to see main-memory behaviour")

    tmp_parent = os.path.join(ROOT, "build")
    os.makedirs(tmp_parent, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="bench_", dir=tmp_parent)
    rows = []
    try:
        for side in args.sizes:
            cells = side * side
            ws = 2 * cells
            gens = max(args.min_gens, round(args.work / cells))
            level = cache_level(ws, caches)
            path = os.path.join(tmp, "in_%d.txt" % side)
            print("[%d x %d] working set %d bytes (%s), %d generations: "
                  "generating input" % (side, side, ws, level, gens))
            sys.stdout.flush()
            subprocess.run([sys.executable, os.path.join(
                ROOT, "tools", "gen_input.py"), str(side), str(side), DENSITY,
                str(gens), SEED, "-o", path], check=True)

            def row(program, thr, med, sd, tseq, pmed):
                r = {
                    "program": program, "rows": side, "cols": side,
                    "working_set_bytes": ws, "cache_level": level,
                    "threads": thr,
                    "smt": int(physical < thr <= logical),
                    "beyond_physical": int(thr > physical),
                    "gens": gens, "reps": args.reps,
                    "time_s": "%.6f" % med, "time_stddev_s": "%.6f" % sd,
                    "ns_per_cell_gen": "%.4f" % (med * 1e9 / (cells * gens)),
                    "speedup": "%.4f" % (tseq / med),
                    "efficiency": "" if thr == 0 else
                    "%.4f" % (tseq / med / thr),
                    "physical_cores": physical, "logical_cores": logical,
                    "l1d_bytes": caches["L1d"], "l2_bytes": caches["L2"],
                    "l3_bytes": caches["L3"]}
                for col in PERF_COLUMNS:
                    r[col] = pmed.get(col, "")
                return r

            tseq, sdseq, digest, pmed = measure(runner, [seq_bin, path], 1,
                                                args.reps)
            print("  seq: %.4f s (stddev %.4f)" % (tseq, sdseq))
            rows.append(row("seq", 0, tseq, sdseq, tseq, pmed))
            for t in threads:
                med, sd, _, pmed = measure(runner, [par_bin, path, str(t)], t,
                                           args.reps, digest)
                flag = " [beyond physical cores]" if t > physical else ""
                print("  par T=%d: %.4f s (stddev %.4f) speedup %.2f "
                      "efficiency %.2f%s" % (t, med, sd, tseq / med,
                                             tseq / med / t, flag))
                sys.stdout.flush()
                rows.append(row("par", t, med, sd, tseq, pmed))
            os.remove(path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    csv_path = os.path.join(out_dir, "bench.csv")
    with open(csv_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    write_machine(os.path.join(out_dir, "machine.txt"), args, physical,
                  logical, source, cpus, one, allsz, runner, perf_note)
    print("wrote %s and %s" % (csv_path, os.path.join(out_dir, "machine.txt")))


if __name__ == "__main__":
    main()
