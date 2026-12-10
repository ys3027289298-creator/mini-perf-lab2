/* p2_median 快速双秩选择的差分测试：
 * 与 p2_median_ref（整份拷贝 + 全量 qsort）逐位比对，覆盖奇数/偶数、
 * 边界长度、全相同、有序/逆序、整数网格、二值重复、随机浮点等形态，
 * 并校验非破坏入口不改输入。用法：./build/plain/test_median */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include "perf2.h"

static unsigned long long checks = 0;
static int failures = 0;

static int same_bits(double x, double y) {
    uint64_t a, b;
    memcpy(&a, &x, 8);
    memcpy(&b, &y, 8);
    return a == b;
}

static void check_one(const double *src, size_t n, const char *tag) {
    double *a = (double *)malloc(n ? n * sizeof(double) : 1);
    double *orig = (double *)malloc(n ? n * sizeof(double) : 1);
    memcpy(a, src, n * sizeof(double));
    memcpy(orig, src, n * sizeof(double));

    double fast = p2_median(a, n);
    double ref = p2_median_ref(src, n);
    checks++;
    if (!same_bits(fast, ref)) {
        failures++;
        printf("FAIL [%s] n=%zu fast=%.17g ref=%.17g\n", tag, n, fast, ref);
    }

    /* 非破坏契约：p2_median 不得改动输入 */
    checks++;
    if (n && memcmp(a, orig, n * sizeof(double)) != 0) {
        failures++;
        printf("FAIL [%s] n=%zu p2_median 修改了输入数组\n", tag, n);
    }

    /* 原地入口结果一致，且仍可重复调用（中位数对重排不敏感） */
    double inp = p2_median_inplace(a, n);
    checks++;
    if (!same_bits(inp, ref)) {
        failures++;
        printf("FAIL [%s] n=%zu inplace=%.17g ref=%.17g\n", tag, n, inp, ref);
    }
    double inp2 = p2_median_inplace(a, n);
    checks++;
    if (!same_bits(inp2, ref)) {
        failures++;
        printf("FAIL [%s] n=%zu inplace 二次调用=%.17g ref=%.17g\n", tag, n, inp2, ref);
    }

    free(a);
    free(orig);
}

static uint64_t rng_state = 0x123456789abcdefULL;
static double rnd(void) {
    rng_state = rng_state * 6364136223846793005ULL + 1442695040888963407ULL;
    return (double)(rng_state >> 11) * (1.0 / 9007199254740992.0);
}

int main(void) {
    setbuf(stdout, NULL);

    /* 固定手算用例：奇数/偶数都覆盖 */
    struct { const char *name; double *v; size_t n; double expect; } fixed[] = {
        {"n=1",            (double[]){42.0},                         1, 42.0},
        {"n=2 unsorted",   (double[]){2.0, 1.0},                     2, 1.5},
        {"n=2 sorted",     (double[]){1.0, 2.0},                     2, 1.5},
        {"n=3",            (double[]){3.0, 1.0, 2.0},                3, 2.0},
        {"n=4",            (double[]){1.0, 2.0, 3.0, 4.0},            4, 2.5},
        {"n=5",            (double[]){5.0, 1.0, 4.0, 2.0, 3.0},      5, 3.0},
        {"n=6",            (double[]){6.0, 5.0, 4.0, 3.0, 2.0, 1.0}, 6, 3.5},
        {"neg even",       (double[]){-3.0, -1.0, -2.0, -4.0},      4, -2.5},
        {"dup middle",     (double[]){9.0, 1.0, 5.0, 5.0, 2.0},      5, 5.0},
    };
    for (size_t i = 0; i < sizeof(fixed) / sizeof(fixed[0]); i++) {
        double got = p2_median(fixed[i].v, fixed[i].n);
        checks++;
        if (!same_bits(got, fixed[i].expect)) {
            failures++;
            printf("FAIL fixed %s: got %.17g expect %.17g\n",
                   fixed[i].name, got, fixed[i].expect);
        }
    }
    /* n=0 约定返回 0 */
    checks++;
    if (p2_median(NULL, 0) != 0.0 || p2_median_ref(NULL, 0) != 0.0 ||
        p2_median_inplace(NULL, 0) != 0.0) {
        failures++;
        printf("FAIL n=0 应返回 0\n");
    }

    /* 全相同：5000 个 42.5（验收点名的形态），奇数 5001 也测 */
    for (size_t n = 1; n <= 5001; n += 999) {
        double *a = (double *)malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) a[i] = 42.5;
        check_one(a, n, "all-equal");
        free(a);
    }

    /* 小规模全形态穷举式随机差分 */
    for (unsigned seed = 1; seed <= 8; seed++) {
        rng_state = 0x9e3779b97f4a7c15ULL ^ ((uint64_t)seed * 0xbf58476d1ce4e5b9ULL);
        for (size_t n = 1; n <= 240; n++) {
            double *a = (double *)malloc(n * sizeof(double));
            int kind = (int)((rnd() * 6.0));
            for (size_t i = 0; i < n; i++) {
                switch (kind) {
                    case 0: a[i] = rnd() * 1e6; break;            /* 随机浮点 */
                    case 1: a[i] = (double)((i * 37 + seed) % 1000); break; /* 整数网格 */
                    case 2: a[i] = 42.5; break;                  /* 全相同 */
                    case 3: a[i] = (double)i; break;             /* 已排序 */
                    case 4: a[i] = (double)(n - i); break;       /* 逆序 */
                    default: a[i] = rnd() < 0.5 ? 1.0 : 2.0;     /* 二值重复 */
                }
            }
            char tag[64];
            snprintf(tag, sizeof(tag), "seed%u-kind%d", seed, kind);
            check_one(a, n, tag);
            free(a);
        }
    }

    /* 较大规模抽查（含 5000 验收点与 10 万） */
    size_t bigs[] = {241, 999, 1000, 5000, 5001, 100000};
    for (size_t bi = 0; bi < sizeof(bigs) / sizeof(bigs[0]); bi++) {
        size_t n = bigs[bi];
        double *a = (double *)malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) {
            if (bi % 2 == 0) a[i] = rnd() * 1e6;
            else a[i] = (double)((i * 37) % 1000);
        }
        check_one(a, n, "large");
        free(a);
    }

    if (failures) {
        printf("test_median: %llu checks, %d failures\n", checks, failures);
        return 1;
    }
    printf("test_median: %llu checks, 0 failures\n", checks);
    return 0;
}
