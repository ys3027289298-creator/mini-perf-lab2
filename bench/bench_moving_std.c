/*
 * bench_moving_std.c —— p2_moving_std 的 C 验收台。
 *
 * 用法：
 *   ./bench_moving_std check              快速正确性自检（对拍朴素参考）
 *   ./bench_moving_std gate [iters]      五项中的性能门禁：n=5000/50000, w=32,
 *                                        best-of-iters，两档 best 均须 <= 120 us
 *   ./bench_moving_std [n] [w] [iters]   通用 best/avg 计时（数据与 bench.py 同款）
 *
 * 计时只包裹 p2_moving_std 调用；输入/输出缓冲预先分配并复用，
 * 与任务书“五千与五万两档都不超过一百二十微秒”的测量口径一致。
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include "perf2.h"

#define GATE_LIMIT_US 120.0
#define GATE_W 32

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static void make_data(double *a, size_t n) {
    /* 与 bench/bench.py 的 xs 生成完全一致：float((i*37) % 1000) */
    for (size_t i = 0; i < n; i++) a[i] = (double)((i * 37) % 1000);
}

/* 与优化前朴素版同构的参考，供 check 使用。 */
static void naive_std(const double *a, size_t n, size_t w, double *out) {
    for (size_t i = 0; i + w <= n; i++) {
        double m = 0.0;
        for (size_t j = 0; j < w; j++) m += a[i + j];
        m /= (double)w;
        double s = 0.0;
        for (size_t j = 0; j < w; j++) {
            double d = a[i + j] - m;
            s += d * d;
        }
        out[i] = sqrt(s / (double)(w > 1 ? w - 1 : 1));
    }
}

static int run_check(void) {
    size_t n = 2000, w = 32;
    double *a = (double *)malloc(n * sizeof(double));
    double *got = (double *)malloc((n - w + 1) * sizeof(double));
    double *ref = (double *)malloc((n - w + 1) * sizeof(double));
    if (!a || !got || !ref) { printf("CHECK FAIL: malloc\n"); return 1; }
    make_data(a, n);
    p2_moving_std(a, n, w, got);
    naive_std(a, n, w, ref);
    double max_err = 0.0;
    for (size_t i = 0; i < n - w + 1; i++) {
        double e = fabs(got[i] - ref[i]);
        if (e > max_err) max_err = e;
        if (e > 1e-9 * (1.0 + fabs(ref[i]))) {
            printf("CHECK FAIL: i=%zu got=%.17g ref=%.17g err=%.3e\n", i, got[i], ref[i], e);
            return 1;
        }
    }
    /* 五项不变量的轻量复核 */
    double z[64], zo[64];
    for (int i = 0; i < 64; i++) z[i] = 3.0;
    p2_moving_std(z, 64, 32, zo);
    for (int i = 0; i < 33; i++) if (zo[i] != 0.0) { printf("CHECK FAIL: constant\n"); return 1; }
    p2_moving_std(z, 64, 1, zo);
    for (int i = 0; i < 64; i++) if (zo[i] != 0.0) { printf("CHECK FAIL: w=1\n"); return 1; }
    p2_moving_std(z, 64, 64, zo);
    if (zo[0] != 0.0) { printf("CHECK FAIL: w=n constant\n"); return 1; }
    printf("CHECK PASS: n=%zu w=%zu windows=%zu max_err=%.3e；w=1/w=n/常数全零 OK\n",
           n, w, n - w + 1, max_err);
    free(a); free(got); free(ref);
    return 0;
}

/* 对同一缓冲重复 iters 次，返回 best/avg（微秒）。sink 防止结果被优化掉。 */
static void time_one(size_t n, size_t w, int iters, double *best_us, double *avg_us, double *sink) {
    double *a = (double *)malloc(n * sizeof(double));
    double *out = (double *)malloc((n - w + 1) * sizeof(double));
    make_data(a, n);
    p2_moving_std(a, n, w, out); /* 预热（含可能的首次页错误） */
    double best = 1e18, sum = 0.0;
    for (int r = 0; r < iters; r++) {
        double t0 = now_sec();
        p2_moving_std(a, n, w, out);
        double dt = now_sec() - t0;
        if (dt < best) best = dt;
        sum += dt;
    }
    *best_us = best * 1e6;
    *avg_us = (sum / (double)iters) * 1e6;
    *sink = out[0] + out[(n - w + 1) / 2] + out[n - w];
    free(a);
    free(out);
}

static int run_gate(int iters) {
    static const size_t ns[2] = {5000, 50000};
    int all_pass = 1;
    printf("gate: w=%d, best-of-%d, limit=%.0f us（C 内核，缓冲预分配复用）\n",
           GATE_W, iters, GATE_LIMIT_US);
    for (int k = 0; k < 2; k++) {
        double best, avg, sink;
        time_one(ns[k], GATE_W, iters, &best, &avg, &sink);
        int ok = best <= GATE_LIMIT_US;
        all_pass &= ok;
        printf("GATE n=%-5zu w=%d best_us=%8.2f avg_us=%8.2f limit_us=%.0f pass=%d sink=%.3f\n",
               ns[k], GATE_W, best, avg, GATE_LIMIT_US, ok ? 1 : 0, sink);
    }
    printf(all_pass ? "GATE PASS: 5000 与 50000 两档 best 均 <= %.0f us\n"
                    : "GATE FAIL: 存在档位超过 %.0f us\n", GATE_LIMIT_US);
    return all_pass ? 0 : 1;
}

static int run_generic(size_t n, size_t w, int iters) {
    double best, avg, sink;
    time_one(n, w, iters, &best, &avg, &sink);
    printf("n=%zu w=%zu iters=%d best_us=%.2f avg_us=%.2f sink=%.3f\n",
           n, w, iters, best, avg, sink);
    return 0;
}

int main(int argc, char **argv) {
    setbuf(stdout, NULL);
    if (argc >= 2 && strcmp(argv[1], "check") == 0) return run_check();
    if (argc >= 2 && strcmp(argv[1], "gate") == 0) {
        int iters = argc >= 3 ? atoi(argv[2]) : 51;
        if (iters < 1) iters = 51;
        return run_gate(iters);
    }
    size_t n = argc >= 2 ? (size_t)atol(argv[1]) : 50000;
    size_t w = argc >= 3 ? (size_t)atol(argv[2]) : 32;
    int iters = argc >= 4 ? atoi(argv[3]) : 201;
    if (w == 0 || w > n) { printf("usage: bench_moving_std [n>=w>0] [w] [iters]\n"); return 2; }
    return run_generic(n, w, iters);
}
