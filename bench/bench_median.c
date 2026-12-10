/* 中位数 C 级基准：直接计时导出的 p2_median（非破坏入口，含内部一次
 * 工作副本分配+拷贝+选择）与 p2_median_inplace（内核本身，每轮在
 * 计时区外把原始数据拷进工作缓冲）。覆盖验收的 5k / 50k / 100k / 1M /
 * 10M 五档与六种数据形态，min/median 单位微秒；并与 p2_median_ref
 * 做逐位对照。用法：./build/plain/bench_median [--strict] */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include "perf2.h"

static int g_strict = 0;
static int g_gate_fail = 0;

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static uint64_t rng_state = 0x9e3779b97f4a7c15ULL;
static double rnd(void) {
    rng_state = rng_state * 6364136223846793005ULL + 1442695040888963407ULL;
    return (double)(rng_state >> 11) * (1.0 / 9007199254740992.0);
}

static void make_data(double *a, size_t n, int kind) {
    for (size_t i = 0; i < n; i++) {
        switch (kind) {
            case 0: a[i] = (double)((i * 37) % 1000); break; /* 仓库基准形态 */
            case 1: a[i] = rnd() * 1e6; break;               /* 随机浮点 */
            case 2: a[i] = 42.5; break;                      /* 全相同 */
            case 3: a[i] = (double)i; break;                  /* 已排序 */
            case 4: a[i] = (double)(n - i); break;            /* 逆序 */
            default: a[i] = rnd() < 0.5 ? 1.0 : 2.0; break;   /* 二值重复 */
        }
    }
}

static int same_bits(double x, double y) {
    uint64_t a, b;
    memcpy(&a, &x, 8);
    memcpy(&b, &y, 8);
    return a == b;
}

static int cmp_double(const void *x, const void *y) {
    double a = *(const double *)x, b = *(const double *)y;
    return (a > b) - (a < b);
}

/* 计时 p2_median（完整 C 入口）。返回 min us，*med 为中位数 us。 */
static double time_api(const double *src, size_t n, int reps, double *med_out) {
    double *ts = (double *)malloc((size_t)reps * sizeof(double));
    for (int w = 0; w < 20; w++) p2_median(src, n);
    for (int r = 0; r < reps; r++) {
        double t0 = now_s();
        p2_median(src, n);
        ts[r] = (now_s() - t0) * 1e6;
    }
    for (int i = 0; i < reps; i++)
        for (int j = i + 1; j < reps; j++)
            if (ts[j] < ts[i]) { double t = ts[i]; ts[i] = ts[j]; ts[j] = t; }
    *med_out = ts[reps / 2];
    double best = ts[0];
    free(ts);
    return best;
}

/* 计时原地内核：每轮计时区外把 pristine src 拷进 work，计时区内只选择。 */
static double time_kernel(const double *src, size_t n, int reps, double *med_out) {
    double *work = (double *)malloc(n * sizeof(double));
    double *ts = (double *)malloc((size_t)reps * sizeof(double));
    for (int w = 0; w < 20; w++) { memcpy(work, src, n * sizeof(double)); p2_median_inplace(work, n); }
    for (int r = 0; r < reps; r++) {
        memcpy(work, src, n * sizeof(double));
        double t0 = now_s();
        p2_median_inplace(work, n);
        ts[r] = (now_s() - t0) * 1e6;
    }
    for (int i = 0; i < reps; i++)
        for (int j = i + 1; j < reps; j++)
            if (ts[j] < ts[i]) { double t = ts[i]; ts[i] = ts[j]; ts[j] = t; }
    *med_out = ts[reps / 2];
    double best = ts[0];
    free(ts);
    free(work);
    return best;
}

static void gate(const char *name, int ok, double value, double limit) {
    printf("  GATE %-46s %s  (min=%.2f us, limit=%.0f us)\n",
           name, ok ? "PASS" : "FAIL", value, limit);
    if (!ok) {
        g_gate_fail = 1;
        if (g_strict) fprintf(stderr, "gate failed: %s\n", name);
    }
}

int main(int argc, char **argv) {
    setbuf(stdout, NULL);
    for (int i = 1; i < argc; i++)
        if (strcmp(argv[i], "--strict") == 0) g_strict = 1;

    const char *kn[] = {"mod1000", "random", "equal", "sorted", "reverse", "binary"};
    size_t tiers[] = {5000, 50000, 100000, 1000000, 10000000};
    const int reps_for[] = {3000, 1000, 500, 100, 30};

    printf("== bench_median: p2_median 快速双秩选择 (min/median, us) ==\n");
    printf("   api=完整 C 入口(含工作副本)  kernel=原地选择内核(不含拷贝)\n\n");

    for (unsigned ti = 0; ti < sizeof(tiers) / sizeof(tiers[0]); ti++) {
        size_t n = tiers[ti];
        int reps = reps_for[ti];
        double *src = (double *)malloc(n * sizeof(double));
        printf("--- n=%zu ---\n", n);
        for (int kind = 0; kind < 6; kind++) {
            rng_state = 0x9e3779b97f4a7c15ULL ^ ((uint64_t)kind * 0xd6e8feb86659fd93ULL);
            make_data(src, n, kind);

            double m_api, m_ker;
            double b_api = time_api(src, n, reps, &m_api);
            double b_ker = time_kernel(src, n, reps, &m_ker);

            /* 逐位对照全排参考（5k 全形态；其它档只查 random/mod/equal） */
            int do_ref = (n == 5000) || kind == 1 || kind == 0 || kind == 2;
            const char *chk = "-";
            if (do_ref) {
                double ref = p2_median_ref(src, n);
                double got = p2_median(src, n);
                chk = same_bits(ref, got) ? "bit-exact OK" : "MISMATCH";
                if (!same_bits(ref, got)) {
                    printf("  !! 正确性不一致 kind=%d n=%zu ref=%.17g got=%.17g\n", kind, n, ref, got);
                    return 2;
                }
            }
            printf("  %-8s api min=%9.2f med=%9.2f | kernel min=%9.2f med=%9.2f | %s\n",
                   kn[kind], b_api, m_api, b_ker, m_ker, chk);

            if (n == 5000) {
                char gname[128];
                snprintf(gname, sizeof(gname), "5k %s api<=20us", kn[kind]);
                gate(gname, b_api <= 20.0, b_api, 20.0);
                snprintf(gname, sizeof(gname), "5k %s kernel<=20us", kn[kind]);
                gate(gname, b_ker <= 20.0, b_ker, 20.0);
                if (kind == 2) gate("5k all-equal api<=20us (点名项)", b_api <= 20.0, b_api, 20.0);
            }
            if (n == 10000000 && (kind == 0 || kind == 1)) {
                char gname[128];
                snprintf(gname, sizeof(gname), "10M %s p2_median(hybrid)<=20000us", kn[kind]);
                gate(gname, b_api <= 20000.0, b_api, 20000.0);
            }
        }
        free(src);
        printf("\n");
    }

    /* 全排基线参照（只在 5k 与 10M random 上跑一次 min） */
    for (unsigned ti = 0; ti < 2; ti++) {
        size_t n = ti == 0 ? 5000 : 10000000;
        double *src = (double *)malloc(n * sizeof(double));
        rng_state = 0x123456789abcdefULL;
        make_data(src, n, 1);
        double *w = (double *)malloc(n * sizeof(double));
        for (int wm = 0; wm < 5; wm++) { memcpy(w, src, n * 8); qsort(w, n, 8, cmp_double); }
        double best = 1e18;
        int rr = n == 10000000 ? 10 : 200;
        for (int r = 0; r < rr; r++) {
            double t0 = now_s();
            memcpy(w, src, n * 8);
            qsort(w, n, 8, cmp_double);
            double dt = (now_s() - t0) * 1e6;
            if (dt < best) best = dt;
        }
        printf("ref qsort n=%9zu min=%12.2f us（对照）\n", n, best);
        free(w);
        free(src);
    }

    printf("\nBENCH_MEDIAN_GATES %s\n", g_gate_fail ? "HAS-FAIL" : "ALL-PASS");
    if (g_strict && g_gate_fail) return 1;
    return 0;
}
