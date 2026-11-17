/*
 * life_par_cols.c - Pthreads Game of Life with column-band decomposition.
 *
 * Usage: life_par_cols input.txt [T]
 * Same interface, output and LIFE_TIMING behaviour as life_par; the only
 * difference is how the work is split. The columns are divided into T
 * contiguous bands whose widths differ by at most one column (T is clamped to
 * the number of columns) and each thread runs life_step_cols on its band for
 * every row. Threads are created once, synchronise with one barrier per
 * generation and swap their private cur/next pointers, and a start gate lets
 * main abort cleanly if pthread_create fails, exactly as in life_par.
 *
 * It exists to compare against the row bands of life_par: each thread now
 * touches a short slice of every row, so for narrow bands the hardware
 * prefetcher has less contiguous data to stream and neighbouring threads share
 * cache lines at band edges (false sharing on writes to next).
 */
#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "life.h"

#define MAX_THREADS 4096

typedef struct {
    pthread_barrier_t barrier;
    pthread_mutex_t lock;
    pthread_cond_t cond;
    int state;
    grid *a;
    grid *b;
    long long n_gen;
} shared_t;

typedef struct {
    shared_t *sh;
    size_t col_begin;
    size_t col_end;
} task_t;

enum { GATE_WAIT = 0, GATE_GO = 1, GATE_ABORT = 2 };

static void *worker(void *arg) {
    task_t *t = arg;
    shared_t *sh = t->sh;

    pthread_mutex_lock(&sh->lock);
    while (sh->state == GATE_WAIT) {
        pthread_cond_wait(&sh->cond, &sh->lock);
    }
    int go = (sh->state == GATE_GO);
    pthread_mutex_unlock(&sh->lock);
    if (!go) {
        return NULL;
    }

    grid *cur = sh->a;
    grid *next = sh->b;
    for (long long g = 0; g < sh->n_gen; g++) {
        life_step_cols(cur, next, t->col_begin, t->col_end);
        pthread_barrier_wait(&sh->barrier);
        grid *tmp = cur;
        cur = next;
        next = tmp;
    }
    return NULL;
}

static int parse_threads(const char *s, int *out) {
    char *end;

    errno = 0;
    long v = strtol(s, &end, 10);
    if (end == s || *end != '\0') {
        fprintf(stderr, "error: thread count '%s' is not an integer\n", s);
        return -1;
    }
    if (errno == ERANGE || v < 1 || v > MAX_THREADS) {
        fprintf(stderr, "error: thread count '%s' must be between 1 and %d\n", s,
                MAX_THREADS);
        return -1;
    }
    *out = (int)v;
    return 0;
}

static double now_s(void) {
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static void open_gate(shared_t *sh, int state) {
    pthread_mutex_lock(&sh->lock);
    sh->state = state;
    pthread_cond_broadcast(&sh->cond);
    pthread_mutex_unlock(&sh->lock);
}

int main(int argc, char **argv) {
    grid a, b;
    long long n_gen;
    int nthreads = 1;
    int rc = 1;

    if (argc != 2 && argc != 3) {
        fprintf(stderr, "usage: %s input.txt [T]\n", argv[0]);
        return 2;
    }
    if (argc == 3) {
        if (parse_threads(argv[2], &nthreads) != 0) {
            return 2;
        }
    } else {
        long online = sysconf(_SC_NPROCESSORS_ONLN);
        if (online > 1) {
            nthreads = online > MAX_THREADS ? MAX_THREADS : (int)online;
        }
    }
    if (life_load(argv[1], &a, &n_gen) != 0) {
        return 1;
    }
    if (grid_alloc(&b, a.rows, a.cols) != 0) {
        fprintf(stderr, "error: cannot allocate the second grid\n");
        grid_free(&a);
        return 1;
    }

    if ((size_t)nthreads > a.cols) {
        nthreads = (int)a.cols;
    }

    shared_t sh;
    sh.state = GATE_WAIT;
    sh.a = &a;
    sh.b = &b;
    sh.n_gen = n_gen;
    task_t *tasks = malloc((size_t)nthreads * sizeof(task_t));
    pthread_t *tids = malloc((size_t)nthreads * sizeof(pthread_t));
    if (tasks == NULL || tids == NULL) {
        fprintf(stderr, "error: out of memory\n");
        free(tasks);
        free(tids);
        grid_free(&a);
        grid_free(&b);
        return 1;
    }
    if (pthread_barrier_init(&sh.barrier, NULL, (unsigned)nthreads) != 0) {
        fprintf(stderr, "error: cannot initialise the barrier\n");
        free(tasks);
        free(tids);
        grid_free(&a);
        grid_free(&b);
        return 1;
    }
    pthread_mutex_init(&sh.lock, NULL);
    pthread_cond_init(&sh.cond, NULL);

    size_t base = a.cols / (size_t)nthreads;
    size_t extra = a.cols % (size_t)nthreads;
    size_t col = 0;
    for (int i = 0; i < nthreads; i++) {
        size_t len = base + ((size_t)i < extra ? 1 : 0);
        tasks[i].sh = &sh;
        tasks[i].col_begin = col;
        tasks[i].col_end = col + len;
        col += len;
    }

    int created = 0;
    int create_err = 0;
    for (int i = 0; i < nthreads; i++) {
        int e = pthread_create(&tids[i], NULL, worker, &tasks[i]);
        if (e != 0) {
            fprintf(stderr, "error: pthread_create failed for thread %d: code %d\n", i,
                    e);
            create_err = 1;
            break;
        }
        created++;
    }
    double t0 = now_s();
    open_gate(&sh, create_err ? GATE_ABORT : GATE_GO);
    for (int i = 0; i < created; i++) {
        pthread_join(tids[i], NULL);
    }
    double elapsed = now_s() - t0;
    if (!create_err) {
        const char *timing = getenv("LIFE_TIMING");
        if (timing != NULL && strcmp(timing, "1") == 0) {
            fprintf(stderr, "time_s=%.6f\n", elapsed);
        }
        const grid *final = (n_gen % 2 == 0) ? &a : &b;
        rc = 0;
        if (life_write(stdout, final, n_gen) != 0 || fflush(stdout) != 0) {
            fprintf(stderr, "error: failed to write output\n");
            rc = 1;
        }
    }
    pthread_cond_destroy(&sh.cond);
    pthread_mutex_destroy(&sh.lock);
    pthread_barrier_destroy(&sh.barrier);

    free(tasks);
    free(tids);
    grid_free(&a);
    grid_free(&b);
    return rc;
}
