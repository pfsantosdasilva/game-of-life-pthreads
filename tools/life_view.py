#!/usr/bin/env python3
# life_view.py - Live visual demo of how the Pthreads Game of Life splits work
# between threads. It is a teaching tool kept apart from the measured programs:
# life_seq, life_par and life_par_cols are not changed and nothing here is timed
# by the benchmarks.
#
# The update itself is the real C kernel. src/life.c is built as a shared
# library (make build/liblife.so, done automatically on first use) and loaded
# with ctypes, so every generation is computed by life_step_rows (row bands, as
# in life_par) or life_step_cols (column bands, as in life_par_cols). The
# parallel structure mirrors life_par.c: T Python threads are created once, each
# owns one band whose sizes differ by at most one row or column, each calls the
# C step for its band and then waits at a threading.Barrier, and every thread
# swaps its private cur/next grid pointers after the barrier. ctypes releases
# the GIL during the C call, so the bands really are computed at the same time
# on different cores.
#
# The barrier action (run once per generation, after the last thread arrives
# and before any is released) is where the viewer hooks in: it counts the
# generation, records for every thread how long its C call took and how long it
# then waited for the slowest thread (a moving average while running, the exact
# values of the generation when stepping), copies the new world for display when the
# window asked for a frame, and holds all threads while the demo is paused or
# slowed down. Pausing therefore stops the threads exactly at the barrier, as a
# debugger breakpoint there would.
#
# Window: the world is drawn with each thread's band in its own colour (live
# cells strong, dead cells a light tint of the same colour; the band colours can
# be turned off). Grids larger than the drawing area are shown subsampled (every
# k-th row and column); smaller ones are magnified. The side panel selects the
# world (an input file in the project format, or a random square world of a
# given side, density and seed), the decomposition (rows or columns), the number
# of threads and the delay per generation, and has play/pause, single step and
# reset. A start gate (one barrier wait before the first generation) lets the
# barrier action hold the threads before generation 1 too, so it is the only
# place where threads are paused or released, once per generation. Below it, one bar per thread shows the last generation's compute time
# (coloured) and barrier wait (grey), and the totals show generations per
# second and live cells. Small worlds make the per-generation overhead of the
# Python barrier visible, which is the same effect the report describes for the
# C barrier on small matrices; the C programs remain the reference for timing.
#
# Memory stays flat: only the two grids of the simulation and the one frame
# being drawn exist at any time; no history is kept.
#
# Headless check (no window): --check runs an input file for its N_GEN
# generations with the chosen decomposition and thread count and compares the
# final world, in the exact life_write format, with the output of ./life_seq;
# it exits with status 0 when they match and 1 otherwise.
#
# Usage: life_view.py [INPUT] [--threads T] [--mode rows|cols]
#                     [--size N --density D --seed S]
#        life_view.py --check INPUT [--threads T] [--mode rows|cols]
# Needs numpy and tkinter (python3-tk); make view starts it.

import argparse
import ctypes
import os
import subprocess
import sys
import threading
import time

try:
    import numpy as np
except ImportError:
    sys.exit("error: numpy is required (pip install --user numpy)")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB_PATH = os.path.join(ROOT, "build", "liblife.so")
VIEW_PX = 720
COLORS = [(31, 119, 180), (255, 127, 14), (44, 160, 44), (214, 39, 40),
          (148, 103, 189), (140, 86, 75), (227, 119, 194), (127, 127, 127),
          (188, 189, 34), (23, 190, 207)]


class Grid(ctypes.Structure):
    _fields_ = [("rows", ctypes.c_size_t), ("cols", ctypes.c_size_t),
                ("cells", ctypes.POINTER(ctypes.c_ubyte))]


def load_lib():
    sources = [os.path.join(ROOT, "src", n) for n in ("life.c", "life.h")]
    stale = (not os.path.exists(LIB_PATH) or
             max(os.path.getmtime(s) for s in sources) > os.path.getmtime(LIB_PATH))
    if stale:
        res = subprocess.run(["make", "-s", "-C", ROOT, "build/liblife.so"])
        if res.returncode != 0:
            sys.exit("error: could not build %s" % LIB_PATH)
    lib = ctypes.CDLL(LIB_PATH)
    gp = ctypes.POINTER(Grid)
    lib.grid_alloc.argtypes = [gp, ctypes.c_size_t, ctypes.c_size_t]
    lib.grid_alloc.restype = ctypes.c_int
    lib.grid_free.argtypes = [gp]
    lib.grid_free.restype = None
    lib.life_load.argtypes = [ctypes.c_char_p, gp, ctypes.POINTER(ctypes.c_longlong)]
    lib.life_load.restype = ctypes.c_int
    for name in ("life_step_rows", "life_step_cols"):
        fn = getattr(lib, name)
        fn.argtypes = [gp, gp, ctypes.c_size_t, ctypes.c_size_t]
        fn.restype = None
    return lib


class World:
    def __init__(self, lib, cells, n_gen=None):
        self.lib = lib
        self.rows, self.cols = cells.shape
        self.n_gen = n_gen
        self.initial = cells.copy()
        self.grids = [Grid(), Grid()]
        for g in self.grids:
            if lib.grid_alloc(ctypes.byref(g), self.rows, self.cols) != 0:
                sys.exit("error: cannot allocate a %d x %d world" % cells.shape)
        self.views = [np.ctypeslib.as_array(g.cells, shape=(self.rows, self.cols))
                      for g in self.grids]
        self.reset()

    def reset(self):
        self.views[0][:] = self.initial
        self.views[1][:] = 0

    def free(self):
        for g in self.grids:
            self.lib.grid_free(ctypes.byref(g))


def load_world(lib, path):
    g = Grid()
    n = ctypes.c_longlong()
    if lib.life_load(os.fsencode(path), ctypes.byref(g), ctypes.byref(n)) != 0:
        raise ValueError("invalid input file: %s" % path)
    cells = np.ctypeslib.as_array(g.cells, shape=(g.rows, g.cols)).copy()
    lib.grid_free(ctypes.byref(g))
    return World(lib, cells, n.value)


def random_world(lib, side, density, seed):
    rng = np.random.default_rng(seed)
    return World(lib, (rng.random((side, side)) < density).astype(np.uint8))


def bands(length, threads):
    base, extra = divmod(length, threads)
    out, start = [], 0
    for i in range(threads):
        size = base + (1 if i < extra else 0)
        out.append((start, start + size))
        start += size
    return out


class Engine:
    def __init__(self, world, mode, threads):
        self.world = world
        self.mode = mode
        length = world.rows if mode == "rows" else world.cols
        self.threads = max(1, min(threads, length))
        self.bands = bands(length, self.threads)
        self.step_fn = (world.lib.life_step_rows if mode == "rows"
                        else world.lib.life_step_cols)
        self.gen = 0
        self.cur = 0
        self.compute = [0.0] * self.threads
        self.wait = [0.0] * self.threads
        self.arrive = [0.0] * self.threads
        self.avg_c = [0.0] * self.threads
        self.avg_w = [0.0] * self.threads
        self.paused = True
        self.steps = 0
        self.delay = 0.0
        self.stop = False
        self.started = False
        self.want_frame = True
        self.frame = (0, world.views[0].copy(), [0.0] * self.threads,
                      [0.0] * self.threads)
        self.rate = 0.0
        self.rate_mark = (time.perf_counter(), 0)
        self.cond = threading.Condition()
        self.barrier = threading.Barrier(self.threads, action=self._on_barrier)
        self.workers = [threading.Thread(target=self._worker, args=(i,), daemon=True)
                        for i in range(self.threads)]
        for w in self.workers:
            w.start()

    def finished(self):
        return self.world.n_gen is not None and self.gen >= self.world.n_gen

    def _worker(self, i):
        grids = self.world.grids
        cur, nxt = ctypes.byref(grids[0]), ctypes.byref(grids[1])
        begin, end = self.bands[i]
        try:
            self.barrier.wait()
        except threading.BrokenBarrierError:
            return
        while not self.stop and not self.finished():
            t0 = time.perf_counter()
            self.step_fn(cur, nxt, begin, end)
            t1 = time.perf_counter()
            self.compute[i] = t1 - t0
            self.arrive[i] = t1
            try:
                self.barrier.wait()
            except threading.BrokenBarrierError:
                return
            cur, nxt = nxt, cur

    def _on_barrier(self):
        if not self.started:
            self.started = True
            self._hold()
            return
        last = max(self.arrive)
        self.wait = [last - a for a in self.arrive]
        if self.paused:
            self.avg_c, self.avg_w = list(self.compute), list(self.wait)
        else:
            self.avg_c = [0.9 * a + 0.1 * b for a, b in zip(self.avg_c, self.compute)]
            self.avg_w = [0.9 * a + 0.1 * b for a, b in zip(self.avg_w, self.wait)]
        self.gen += 1
        self.cur ^= 1
        now = time.perf_counter()
        t_mark, g_mark = self.rate_mark
        if now - t_mark >= 0.5:
            self.rate = (self.gen - g_mark) / (now - t_mark)
            self.rate_mark = (now, self.gen)
        if self.want_frame or self.finished():
            self.want_frame = False
            self.frame = (self.gen, self.world.views[self.cur].copy(),
                          list(self.avg_c), list(self.avg_w))
        if self.delay > 0:
            time.sleep(self.delay)
        self._hold()

    def _hold(self):
        with self.cond:
            while self.paused and self.steps == 0 and not self.stop:
                self.cond.wait(0.1)
            if self.steps > 0:
                self.steps -= 1

    def play(self, on):
        with self.cond:
            self.paused = not on
            self.cond.notify_all()

    def step(self):
        with self.cond:
            self.steps += 1
            self.cond.notify_all()

    def shutdown(self):
        self.stop = True
        with self.cond:
            self.cond.notify_all()
        self.barrier.abort()
        for w in self.workers:
            w.join()

    def run_to_end(self):
        self.play(True)
        for w in self.workers:
            w.join()
        return self.world.views[self.cur]


def world_text(cells, n_gen):
    rows, cols = cells.shape
    live = np.argwhere(cells)
    lines = ["%d" % n_gen, "%d %d" % (rows, cols), "%d" % len(live)]
    lines += ["%d %d" % (r, c) for r, c in live]
    return "\n".join(lines) + "\n"


def check(lib, path, mode, threads):
    seq_bin = os.path.join(ROOT, "life_seq")
    if not os.access(seq_bin, os.X_OK):
        subprocess.run(["make", "-s", "-C", ROOT, "life_seq"], check=True)
    expected = subprocess.run([seq_bin, path], capture_output=True, text=True,
                              check=True).stdout
    world = load_world(lib, path)
    engine = Engine(world, mode, threads)
    got = world_text(engine.run_to_end(), world.n_gen)
    world.free()
    ok = got == expected
    print("%s %s mode=%s threads=%d" % ("PASS" if ok else "FAIL",
                                        os.path.basename(path), mode,
                                        engine.threads))
    return ok


class App:
    def __init__(self, root, lib, args):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.root, self.lib = root, lib
        self.engine = None
        self.world = None
        self.photo = None
        root.title("Game of Life - threads at work")
        self.mode = tk.StringVar(value=args.mode)
        self.threads = tk.IntVar(value=args.threads)
        self.delay = tk.DoubleVar(value=60)
        self.show_bands = tk.BooleanVar(value=True)
        self.size = tk.IntVar(value=args.size)
        self.density = tk.DoubleVar(value=args.density)
        self.seed = tk.IntVar(value=args.seed)
        self.path = args.input
        self.build()
        self.new_world()
        self.tick()

    def build(self):
        tk, ttk = self.tk, self.ttk
        self.canvas = tk.Canvas(self.root, width=VIEW_PX, height=VIEW_PX,
                                bg="white", highlightthickness=0)
        self.canvas.grid(row=0, column=0, padx=8, pady=8, sticky="n")
        side = ttk.Frame(self.root, padding=8)
        side.grid(row=0, column=1, sticky="ns")

        world = ttk.LabelFrame(side, text="World", padding=6)
        world.pack(fill="x")
        ttk.Button(world, text="Open input file...", command=self.open_file).pack(fill="x")
        row = ttk.Frame(world)
        row.pack(fill="x", pady=(6, 0))
        for label, var, lo, hi, inc in (("Side", self.size, 8, 4096, 8),
                                        ("Density", self.density, 0.0, 1.0, 0.05),
                                        ("Seed", self.seed, 0, 10 ** 6, 1)):
            ttk.Label(row, text=label).pack(side="left")
            ttk.Spinbox(row, from_=lo, to=hi, increment=inc, textvariable=var,
                        width=6).pack(side="left", padx=(2, 6))
        ttk.Button(world, text="Random world", command=self.random).pack(fill="x", pady=(6, 0))

        par = ttk.LabelFrame(side, text="Parallel split", padding=6)
        par.pack(fill="x", pady=(8, 0))
        ttk.Radiobutton(par, text="Row bands (life_par)", value="rows",
                        variable=self.mode, command=self.restart).pack(anchor="w")
        ttk.Radiobutton(par, text="Column bands (life_par_cols)", value="cols",
                        variable=self.mode, command=self.restart).pack(anchor="w")
        row = ttk.Frame(par)
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="Threads").pack(side="left")
        spin = ttk.Spinbox(row, from_=1, to=64, textvariable=self.threads, width=4,
                           command=self.restart)
        spin.pack(side="left", padx=4)
        spin.bind("<Return>", lambda _e: self.restart())
        ttk.Checkbutton(par, text="Colour each thread's band",
                        variable=self.show_bands, command=self.redraw).pack(anchor="w", pady=(6, 0))

        run = ttk.LabelFrame(side, text="Run", padding=6)
        run.pack(fill="x", pady=(8, 0))
        row = ttk.Frame(run)
        row.pack(fill="x")
        self.play_btn = ttk.Button(row, text="Play", command=self.toggle)
        self.play_btn.pack(side="left", expand=True, fill="x")
        ttk.Button(row, text="Step", command=self.step).pack(side="left", expand=True, fill="x")
        ttk.Button(row, text="Reset", command=self.restart).pack(side="left", expand=True, fill="x")
        ttk.Label(run, text="Delay per generation (ms)").pack(anchor="w", pady=(6, 0))
        ttk.Scale(run, from_=0, to=500, variable=self.delay,
                  command=lambda _v: self.apply_delay()).pack(fill="x")

        stats = ttk.LabelFrame(side, text="What the threads did", padding=6)
        stats.pack(fill="both", expand=True, pady=(8, 0))
        self.info = ttk.Label(stats, text="", justify="left")
        self.info.pack(anchor="w")
        self.bars = tk.Canvas(stats, width=300, height=160, bg="white",
                              highlightthickness=0)
        self.bars.pack(fill="x", pady=(6, 0))
        ttk.Label(stats, wraplength=300, justify="left", foreground="#555",
                  text="Coloured bar: time in the C step for the thread's band "
                       "(moving average while running, exact when stepping). "
                       "Grey: time waiting at the barrier for the slowest "
                       "thread. Every generation ends at the barrier; Pause "
                       "holds all threads there.").pack(anchor="w", pady=(6, 0))
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def open_file(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(initialdir=os.path.join(ROOT, "tests", "inputs"))
        if path:
            self.path = path
            self.new_world()

    def random(self):
        self.path = None
        self.new_world()

    def new_world(self):
        from tkinter import messagebox
        try:
            world = (load_world(self.lib, self.path) if self.path else
                     random_world(self.lib, int(self.size.get()),
                                  float(self.density.get()), int(self.seed.get())))
        except (ValueError, self.tk.TclError) as e:
            messagebox.showerror("Game of Life", str(e))
            return
        self.stop_engine()
        if self.world:
            self.world.free()
        self.world = world
        self.restart()

    def restart(self):
        self.stop_engine()
        self.world.reset()
        try:
            threads = max(1, int(self.threads.get()))
        except self.tk.TclError:
            threads = 1
        self.engine = Engine(self.world, self.mode.get(), threads)
        self.apply_delay()
        self.play_btn.config(text="Play")
        self.shown = -1
        self.palette()
        self.redraw()

    def stop_engine(self):
        if self.engine:
            self.engine.shutdown()
            self.engine = None

    def apply_delay(self):
        if self.engine:
            self.engine.delay = float(self.delay.get()) / 1000.0

    def toggle(self):
        e = self.engine
        e.play(e.paused)
        self.play_btn.config(text="Pause" if not e.paused else "Play")

    def step(self):
        if self.engine.paused:
            self.engine.step()

    def palette(self):
        e, w = self.engine, self.world
        self.owner = np.zeros((w.rows, w.cols), dtype=np.uint8)
        for i, (b, end) in enumerate(e.bands):
            if e.mode == "rows":
                self.owner[b:end, :] = i
            else:
                self.owner[:, b:end] = i
        pal = []
        for i in range(e.threads):
            r, g, b = COLORS[i % len(COLORS)]
            pal.append((round(255 - (255 - r) * 0.18), round(255 - (255 - g) * 0.18),
                        round(255 - (255 - b) * 0.18)))
            pal.append((round(r * 0.75), round(g * 0.75), round(b * 0.75)))
        self.pal_bands = np.array(pal, dtype=np.uint8)
        self.pal_plain = np.array([(255, 255, 255), (20, 20, 20)] * e.threads,
                                  dtype=np.uint8)
        big = max(w.rows, w.cols)
        self.stride = -(-big // VIEW_PX)
        shown = -(-big // self.stride)
        self.zoom = max(1, VIEW_PX // shown) if self.stride == 1 else 1
        self.owner_view = self.owner[::self.stride, ::self.stride] * 2

    def redraw(self):
        e = self.engine
        gen, cells, compute, wait = e.frame
        pal = self.pal_bands if self.show_bands.get() else self.pal_plain
        img = pal[self.owner_view + cells[::self.stride, ::self.stride]]
        if self.zoom > 1:
            img = img.repeat(self.zoom, axis=0).repeat(self.zoom, axis=1)
        h, w = img.shape[:2]
        data = b"P6 %d %d 255\n" % (w, h) + img.tobytes()
        self.photo = self.tk.PhotoImage(data=data, format="PPM")
        self.canvas.delete("all")
        self.canvas.config(width=w, height=h)
        self.canvas.create_image(0, 0, image=self.photo, anchor="nw")
        self.draw_stats(gen, cells, compute, wait)
        self.shown = gen

    def draw_stats(self, gen, cells, compute, wait):
        e, w = self.engine, self.world
        total = "" if w.n_gen is None else " / %d" % w.n_gen
        view = ("full" if self.stride == 1 else
                "1 of every %d rows and columns" % self.stride)
        state = "finished" if e.finished() else ("paused" if e.paused else "running")
        self.info.config(text=(
            "World %d x %d (view: %s)\n"
            "Generation %d%s - %s\n"
            "Live cells %d\n"
            "%d threads, %s bands\n"
            "Generations per second %.0f" % (
                w.rows, w.cols, view, gen, total, state, int(cells.sum()),
                e.threads, "row" if e.mode == "rows" else "column",
                0 if e.paused else e.rate)))
        c = self.bars
        c.delete("all")
        width = int(c.winfo_width()) if c.winfo_width() > 1 else 300
        n = e.threads
        bar_h = max(6, min(22, (150 - 4 * n) // max(n, 1)))
        c.config(height=n * (bar_h + 4) + 6)
        longest = max([a + b for a, b in zip(compute, wait)] + [1e-9])
        left, right = 34, width - 80
        for i in range(n):
            y = 4 + i * (bar_h + 4)
            cw = (right - left) * compute[i] / longest
            ww = (right - left) * wait[i] / longest
            c.create_text(4, y + bar_h / 2, text="T%d" % i, anchor="w")
            c.create_rectangle(left, y, left + cw, y + bar_h, width=0,
                               fill="#%02x%02x%02x" % COLORS[i % len(COLORS)])
            c.create_rectangle(left + cw, y, left + cw + ww, y + bar_h,
                               width=0, fill="#bbbbbb")
            c.create_text(right + 4, y + bar_h / 2, anchor="w", font=("TkDefaultFont", 8),
                          text="%.0f+%.0f \u00b5s" % (compute[i] * 1e6, wait[i] * 1e6))

    def tick(self):
        e = self.engine
        if e is not None:
            if e.frame[0] != self.shown:
                self.redraw()
                e.want_frame = True
            elif e.paused or e.finished():
                self.draw_stats(*e.frame)
            if e.finished():
                self.play_btn.config(text="Play")
        self.root.after(33, self.tick)

    def close(self):
        self.stop_engine()
        self.root.destroy()


def main():
    p = argparse.ArgumentParser(description="Live view of the Pthreads Game "
                                "of Life: watch each thread's band evolve.")
    p.add_argument("input", nargs="?", help="input file (default: random world)")
    p.add_argument("--threads", type=int, default=min(os.cpu_count() or 1, 4),
                   help="number of threads (default: CPUs, at most 4)")
    p.add_argument("--mode", choices=("rows", "cols"), default="rows",
                   help="row bands (life_par) or column bands (life_par_cols)")
    p.add_argument("--size", type=int, default=128,
                   help="side of the random world (default 128)")
    p.add_argument("--density", type=float, default=0.3,
                   help="live-cell probability of the random world (default 0.3)")
    p.add_argument("--seed", type=int, default=42, help="random seed (default 42)")
    p.add_argument("--check", action="store_true",
                   help="no window: run INPUT to its N_GEN and compare with life_seq")
    args = p.parse_args()
    if args.threads < 1 or args.size < 1:
        p.error("--threads and --size must be positive")
    lib = load_lib()
    if args.check:
        if not args.input:
            p.error("--check needs an input file")
        sys.exit(0 if check(lib, args.input, args.mode, args.threads) else 1)
    try:
        import tkinter as tk
    except ImportError:
        sys.exit("error: tkinter is required (install python3-tk)")
    root = tk.Tk()
    App(root, lib, args)
    root.mainloop()


if __name__ == "__main__":
    main()
