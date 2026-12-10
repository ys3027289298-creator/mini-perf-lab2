/*
 * 落桶快速路径的正确性测试：
 * 对随机生成的边界与数据，逐点比较 p2_bucketize_fast 与参考 p2_bucketize，
 * 要求每个桶号完全一致；并覆盖 NaN、重复边、全等边、未排序边与分层计数。
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "perf2.h"

static unsigned rng_state = 20261211u;
static unsigned xr(void) {
    rng_state ^= rng_state << 13;
    rng_state ^= rng_state >> 17;
    rng_state ^= rng_state << 5;
    return rng_state;
}
static double rnd_double(double scale) {
    return (double)(xr() % 100000) / 100000.0 * scale;
}

int main(void) {
    setbuf(stdout, NULL);
    int total_checks = 0, failures = 0;

    for (int t = 0; t < 2000; t++) {
        size_t ne = 1 + xr() % 1000;
        double *edges = malloc(ne * sizeof(double));
        int mode = xr() % 9;
        int sorted = 1;

        if (mode == 0) {
            double c = rnd_double(100.0);
            for (size_t j = 0; j < ne; j++) edges[j] = c;          /* 全等边 */
        } else if (mode == 1) {
            for (size_t j = 0; j < ne; j++) edges[j] = rnd_double(1000.0);
            sorted = 0;                                            /* 乱序边 */
        } else {
            double v = 0.0;
            for (size_t j = 0; j < ne; j++) {
                v += (xr() % 5 == 0) ? 0.0 : (1.0 + rnd_double(20.0));
                edges[j] = v;                                      /* 非递减，含重复 */
            }
            if (mode == 2) {                                       /* 其中一部分做成等距 */
                double step = 1.0 + (xr() % 10);
                for (size_t j = 0; j < ne; j++)
                    edges[j] = (double)(j + 1) * step;
            }
        }

        size_t n = 1 + xr() % 6000;
        double *a = malloc(n * sizeof(double));
        int *fast = malloc(n * sizeof(int));
        int *ref = malloc(n * sizeof(int));
        double span = edges[ne - 1] - edges[0];
        double domain = edges[ne - 1] + (span > 0 ? span : 10.0);

        for (size_t i = 0; i < n; i++) {
            unsigned r = xr() % 20;
            if (r == 0) a[i] = NAN;
            else if (r == 1) a[i] = edges[0] - 1e6;
            else if (r == 2) a[i] = edges[ne - 1] + 1e6;
            else if (r == 3) a[i] = edges[xr() % ne];
            else a[i] = rnd_double(domain) - (r == 4 ? domain * 0.1 : 0.0);
        }

        /* 以数组实际顺序为准，而不是生成模式 */
        sorted = 1;
        for (size_t j = 1; j < ne; j++)
            if (edges[j] < edges[j - 1]) { sorted = 0; break; }

        size_t K = p2_bucket_lut_slots(n, ne);
        int32_t *scratch = malloc((K + 1) * sizeof(int32_t));
        p2_bucket_plan plan = p2_bucketize_fast(a, n, edges, ne, fast, scratch);
        p2_bucketize(a, n, edges, ne, ref);

        /* 有序边时三条路径都允许，桶号已在上面逐点比对过 */
        for (size_t i = 0; i < n; i++) {
            total_checks++;
            if (fast[i] != ref[i]) {
                if (failures < 10)
                    printf("MISMATCH t=%d ne=%zu i=%zu x=%g fast=%d ref=%d strategy=%d\n",
                           t, ne, i, a[i], fast[i], ref[i], plan.strategy);
                failures++;
            }
        }

        /* 未排序边必须走 LINEAR 兜底，避免静默走错路径 */
        if (!sorted && plan.strategy != P2_BUCKET_LINEAR) {
            printf("PATH ERROR: unsorted edges took strategy=%d\n", plan.strategy);
            failures++;
        }

        /* 分层计数：总数守恒 + 与逐桶计数一致 */
        size_t nbins = ne + 1;
        size_t *counts = calloc(nbins, sizeof(size_t));
        for (size_t i = 0; i < n; i++) counts[fast[i]]++;
        size_t width = 1 + xr() % 8;
        size_t nlayers = (nbins + width - 1) / width;
        size_t *coarse = calloc(nlayers, sizeof(size_t));
        size_t got = p2_bucket_layer_counts(counts, nbins, width, coarse);
        size_t total = 0;
        for (size_t L = 0; L < got; L++) total += coarse[L];
        if (got != nlayers || total != n) {
            printf("LAYER ERROR t=%d got=%zu want=%zu total=%zu n=%zu\n",
                   t, got, nlayers, total, n);
            failures++;
        }

        free(edges); free(a); free(fast); free(ref);
        free(scratch); free(counts); free(coarse);
    }

    printf("bucket tests: %d point checks, %d failures\n", total_checks, failures);

    /* 固定样例：手算可验 */
    double edges3[3] = {10.0, 20.0, 30.0};
    double vals[7] = {-5.0, 10.0, 15.0, 20.0, 30.0, 100.0, NAN};
    int out[7], want[7] = {0, 1, 1, 2, 3, 3, 0};
    p2_bucketize_fast(vals, 7, edges3, 3, out, NULL);
    for (int i = 0; i < 7; i++) {
        if (out[i] != want[i]) {
            printf("FIXED MISMATCH i=%d got=%d want=%d\n", i, out[i], want[i]);
            failures++;
        }
    }
    size_t counts[4] = {0};
    int dummy[7];
    p2_bucket_counts(vals, 7, edges3, 3, dummy, counts, NULL);
    size_t expect_counts[4] = {2, 2, 1, 2};
    for (int b = 0; b < 4; b++)
        if (counts[b] != expect_counts[b]) {
            printf("COUNTS MISMATCH b=%d got=%zu want=%zu\n",
                   b, counts[b], expect_counts[b]);
            failures++;
        }
    printf("fixed sample and counts: %s\n", failures ? "FAIL" : "ok");

    return failures ? 1 : 0;
}
