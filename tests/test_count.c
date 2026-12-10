/* p2_count_eq / p2_count_batches 的正确性测试。
 *
 * 直接运行：./build/plain/test_count
 * 与测试自带的逐元素暴力参照逐一比对，覆盖手算、空数组、零命中、
 * 全相同、全互异、INT 边界、随机确定性数据与分段批次。
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <limits.h>
#include <string.h>
#include "perf2.h"

static int fails = 0;

static void check_eq(const char *name, size_t got, size_t want) {
    if (got != want) {
        printf("FAIL %s: got %zu want %zu\n", name, got, want);
        fails++;
    }
}

static size_t brute_count(const int *a, size_t n, int v) {
    size_t c = 0;
    for (size_t i = 0; i < n; i++) if (a[i] == v) c++;
    return c;
}

/* 确定性 LCG，避免依赖 rand() 状态。 */
static uint32_t lcg(uint32_t *s) {
    *s = *s * 1103515245u + 12345u;
    return *s;
}

int main(void) {
    setbuf(stdout, NULL);

    int iv[10] = {3, 1, 4, 1, 5, 9, 2, 6, 5, 3};
    check_eq("hand count 3", p2_count_eq(iv, 10, 3), 2);
    check_eq("hand count 1", p2_count_eq(iv, 10, 1), 2);
    check_eq("hand count 5", p2_count_eq(iv, 10, 5), 2);
    check_eq("hand count 9", p2_count_eq(iv, 10, 9), 1);
    check_eq("zero match returns 0", p2_count_eq(iv, 10, 77), 0);
    check_eq("empty n=0", p2_count_eq(iv, 0, 3), 0);
    check_eq("NULL n=0", p2_count_eq(NULL, 0, 3), 0);
    check_eq("NULL with n>0 guarded", p2_count_eq(NULL, 10, 3), 0);

    /* 单点 */
    int one[1] = {42};
    check_eq("single hit", p2_count_eq(one, 1, 42), 1);
    check_eq("single miss", p2_count_eq(one, 1, 43), 0);

    /* 全相同 */
    for (size_t n = 1; n <= 20000; n = n * 3 + 1) {
        int *a = (int *)malloc(n * sizeof(int));
        if (!a) { printf("OOM\n"); return 2; }
        for (size_t i = 0; i < n; i++) a[i] = -7;
        check_eq("all-same -7", p2_count_eq(a, n, -7), n);
        check_eq("all-same other", p2_count_eq(a, n, 7), 0);
        free(a);
    }

    /* 题目同款 canonical 序列 + 多目标，多规模（含跨越 AVX2 展开边界） */
    size_t sizes[] = {1, 7, 8, 9, 31, 32, 33, 63, 64, 65, 100, 5000, 50000};
    int targets[] = {0, 1, 3, 37, 999, 1000, -1, 12345};
    for (unsigned si = 0; si < sizeof(sizes) / sizeof(sizes[0]); si++) {
        size_t n = sizes[si];
        int *a = (int *)malloc(n * sizeof(int));
        if (!a) { printf("OOM\n"); return 2; }
        for (size_t i = 0; i < n; i++) a[i] = (int)((i * 37) % 1000);
        for (unsigned ti = 0; ti < sizeof(targets) / sizeof(targets[0]); ti++) {
            int v = targets[ti];
            size_t want = brute_count(a, n, v);
            char name[128];
            snprintf(name, sizeof(name), "canon n=%zu v=%d", n, v);
            check_eq(name, p2_count_eq(a, n, v), want);
        }
        free(a);
    }

    /* 宽值域随机数据（含 INT_MIN/INT_MAX），与暴力参照一致 */
    uint32_t seed = 20261211u;
    for (unsigned round = 0; round < 8; round++) {
        size_t n = 1 + (lcg(&seed) % 30000);
        int *a = (int *)malloc(n * sizeof(int));
        if (!a) { printf("OOM\n"); return 2; }
        unsigned domain = lcg(&seed) % 4;
        for (size_t i = 0; i < n; i++) {
            uint32_t r = lcg(&seed);
            if (domain == 0) a[i] = (int)(r % 3);                 /* 极小基数 */
            else if (domain == 1) a[i] = (int)(r % 1000);          /* 服务端典型 */
            else if (domain == 2) a[i] = (int)(r % 100000) - 50000;
            else a[i] = (int)r;                                     /* 全 int 域 */
        }
        int vs[6] = {0, 1, -1, (int)(lcg(&seed) % 1000),
                     INT_MIN, INT_MAX};
        for (unsigned vi = 0; vi < sizeof(vs) / sizeof(vs[0]); vi++) {
            check_eq("random domain", p2_count_eq(a, n, vs[vi]),
                     brute_count(a, n, vs[vi]));
        }
        /* 强制把边界值放进数据，验证不回绕 */
        a[0] = INT_MIN; a[n > 1 ? 1 : 0] = INT_MAX;
        check_eq("INT_MIN present", p2_count_eq(a, n, INT_MIN),
                 brute_count(a, n, INT_MIN));
        check_eq("INT_MAX present", p2_count_eq(a, n, INT_MAX),
                 brute_count(a, n, INT_MAX));
        free(a);
    }

    /* ---- p2_count_batches：分段 + 目标，一次调用对全部段 ---- */
    {
        /* 段布局：[iv(10)] [one(1)] [空段] [全 1 段 4] [canon 5000 前 100] */
        int seg1[10] = {3, 1, 4, 1, 5, 9, 2, 6, 5, 3};
        int seg2[1] = {42};
        int seg4[4] = {1, 1, 1, 2};
        size_t n5 = 100;
        int *seg5 = (int *)malloc(n5 * sizeof(int));
        for (size_t i = 0; i < n5; i++) seg5[i] = (int)((i * 37) % 1000);

        size_t off[6] = {0, 10, 11, 11, 15, 115};
        const int *data_parts[5] = {seg1, seg2, NULL, seg4, seg5};
        size_t lens[5] = {10, 1, 0, 4, 100};
        /* 拼成一块连续 data */
        size_t total = 115;
        int *packed = (int *)malloc(total * sizeof(int));
        size_t pos = 0;
        for (unsigned b = 0; b < 5; b++) {
            if (lens[b]) memcpy(packed + pos, data_parts[b], lens[b] * sizeof(int));
            pos += lens[b];
        }
        int targets[5] = {3, 42, 7, 1, 37};
        size_t counts[5] = {999, 999, 999, 999, 999};
        size_t ret = p2_count_batches(packed, off, targets, 5, counts);
        check_eq("batches return B", ret, 5);
        size_t want[5] = {
            brute_count(seg1, 10, 3),
            brute_count(seg2, 1, 42),
            0,                                   /* 空段 */
            brute_count(seg4, 4, 1),
            brute_count(seg5, 100, 37),
        };
        for (unsigned b = 0; b < 5; b++) {
            char name[64];
            snprintf(name, sizeof(name), "batch b=%u target=%d", b, targets[b]);
            check_eq(name, counts[b], want[b]);
        }
        /* B=0 / 空输出指针 */
        size_t z = p2_count_batches(packed, off, targets, 0, NULL);
        check_eq("batches B=0", z, 0);
        size_t dummy = 123;
        p2_count_batches(NULL, NULL, NULL, 1, &dummy);
        check_eq("batches NULL 安全置零", dummy, 0);
        free(packed); free(seg5);
        (void)data_parts;
    }

    if (fails) {
        printf("test_count: %d 项失败\n", fails);
        return 1;
    }
    printf("test_count: 全部通过（p2_count_eq 与逐元素暴力参照一致；"
           "p2_count_batches 分段计数正确）\n");
    return 0;
}
