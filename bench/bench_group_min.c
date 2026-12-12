/* p2_group_min 原生 C 基准：800 万 / 8 组，报告单轮耗时分布并守门 33ms。
 *
 * 构建：make build/plain/bench_group_min
 * 运行：./build/plain/bench_group_min
 * 退出码 0 = 正确性全对且 median 单次耗时 <= 33ms。
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <time.h>
#include <string.h>
#include "perf2.h"

#define N 8000000u
#define G 8u
#define BUDGET_MS 33.0
#define ROUNDS 21

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e3 + (double)ts.tv_nsec / 1e6;
}

static int cmp_double(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

/* 构造八块连续分组，块中点埋入已知最小值 100+g。 */
static int build_layout(const size_t *sizes, int **keys_out, double **vals_out,
                        double *sent) {
    size_t total = 0;
    for (unsigned g = 0; g < G; g++) total += sizes[g];
    if (total != N) { fprintf(stderr, "布局长度 %zu != %u\n", total, N); return 1; }
    int *keys = malloc((size_t)N * sizeof(int));
    double *vals = malloc((size_t)N * sizeof(double));
    if (!keys || !vals) { perror("malloc"); return 1; }
    size_t off = 0;
    for (unsigned g = 0; g < G; g++) {
        size_t s = sizes[g];
        sent[g] = 100.0 + (double)g;
        for (size_t k = 0; k < s; k++) {
            keys[off + k] = (int)g;
            vals[off + k] = 5000.0;
        }
        vals[off + s / 2] = sent[g];
        off += s;
    }
    *keys_out = keys;
    *vals_out = vals;
    return 0;
}

static int run_layout(const char *tag, const size_t *sizes) {
    int *keys; double *vals, sent[G];
    if (build_layout(sizes, &keys, &vals, sent)) return 1;
    int *uniq = malloc((size_t)N * sizeof(int));
    double *mins = malloc((size_t)N * sizeof(double));
    if (!uniq || !mins) { perror("malloc"); return 1; }

    double samples[ROUNDS];
    size_t m = 0;
    for (int r = 0; r < ROUNDS; r++) {
        double t0 = now_ms();
        m = (size_t)p2_group_min(keys, vals, N, uniq, mins);
        samples[r] = now_ms() - t0;
    }

    int ok = (m == G);
    for (unsigned g = 0; g < G; g++)
        if (uniq[g] != (int)g || mins[g] != sent[g]) ok = 0;
    /* 串槽回归的显式断言 */
    if (ok && G == 8) ok = (mins[5] == sent[5] && mins[5] != sent[2]);

    double sorted[ROUNDS];
    memcpy(sorted, samples, sizeof(samples));
    qsort(sorted, ROUNDS, sizeof(double), cmp_double);
    double best = sorted[0], median = sorted[ROUNDS / 2], worst = sorted[ROUNDS - 1];

    printf("%-10s correctness=%s  first=%6.2f best=%6.2f median=%6.2f worst=%6.2f ms"
           "  (SLO %.0f ms)\n",
           tag, ok ? "ok" : "FAIL", samples[0], best, median, worst, BUDGET_MS);
    if (!ok) {
        printf("  uniq:");
        for (size_t g = 0; g < m; g++) printf(" %d", uniq[g]);
        printf("\n  mins:");
        for (size_t g = 0; g < m; g++) printf(" %.1f", mins[g]);
        printf("\n");
    }

    free(keys); free(vals); free(uniq); free(mins);
    return ok && median <= BUDGET_MS ? 0 : 1;
}

int main(void) {
    setbuf(stdout, NULL);
    size_t equal[G];
    for (unsigned g = 0; g < G; g++) equal[g] = N / G;
    size_t unequal[G] = {50000, 120000, 300000, 700000, 1000000,
                         1500000, 1800000, 2530000};
    int rc1 = run_layout("equal", equal);
    int rc2 = run_layout("unequal", unequal);
    if (rc1 == 0 && rc2 == 0) {
        printf("BENCH GROUP MIN PASS\n");
        return 0;
    }
    printf("BENCH GROUP MIN FAIL (rc equal=%d unequal=%d)\n", rc1, rc2);
    return 1;
}
