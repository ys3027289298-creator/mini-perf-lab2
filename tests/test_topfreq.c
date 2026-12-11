/* p2_top_freq 的正确性核查（与暴力全统计 oracle 逐位对照）。
 *
 * 核查内容：
 *   1. 手算小例与边界：n=0 / k=0 / k>不同值数 / 单元素 / 全相同 /
 *      不同值只有 3 个（题目第 8 条）；
 *   2. 频次全并列时按值升序；部分并列时频次降序优先、同频值升序；
 *   3. 多种规模（含 1e4 / 1e5 / 1e6）与多种基数（3..n）下，结果与
 *      独立的"完整统计 + 全排序" oracle 逐项一致（值与频次都对）；
 *   4. 频次之和的覆盖一致性：前 k 项确实是全量频次排序后的前 k 项；
 *   5. 同输入跑两次结果完全相同（确定性）。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "perf2.h"

static int g_fail = 0;

#define CHECK(cond, ...) do { \
    if (!(cond)) { printf("FAIL: " __VA_ARGS__); printf("\n"); g_fail++; } \
} while (0)

static uint64_t rng_state = 0x9e3779b97f4a7c15ULL;
static uint32_t rnd_u32(void) {
    uint64_t x = rng_state;
    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    rng_state = x;
    return (uint32_t)(x >> 32);
}
static int rnd_int(int lo, int hi) {
    return lo + (int)(rnd_u32() % (uint32_t)(hi - lo + 1));
}

typedef struct { int key; size_t freq; } pair_t;

static int pair_cmp(const void *pa, const void *pb) {
    const pair_t *a = (const pair_t *)pa;
    const pair_t *b = (const pair_t *)pb;
    if (a->freq != b->freq) return (a->freq < b->freq) - (a->freq > b->freq);
    return (a->key > b->key) - (a->key < b->key);
}

/* 独立 oracle：完整统计（开址哈希，与被测实现独立的简单线性表）后整体排序。 */
static size_t oracle_top(const int *a, size_t n, size_t k, pair_t *out) {
    if (n == 0 || k == 0) return 0;
    pair_t *all = (pair_t *)malloc(n * sizeof(pair_t));
    if (!all) { printf("OOM\n"); exit(2); }
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++)
            if (all[j].key == a[i]) { f = j; break; }
        if (f == m) { all[m].key = a[i]; all[m].freq = 1; m++; }
        else all[f].freq++;
    }
    qsort(all, m, sizeof(pair_t), pair_cmp);
    size_t r = k < m ? k : m;
    for (size_t i = 0; i < r; i++) out[i] = all[i];
    free(all);
    return r;
}

static void check_against_oracle(const int *a, size_t n, size_t k, const char *tag) {
    pair_t *exp = (pair_t *)malloc((k ? k : 1) * sizeof(pair_t));
    int *got_v = (int *)malloc((k ? k : 1) * sizeof(int));
    size_t *got_f = (size_t *)malloc((k ? k : 1) * sizeof(size_t));
    int *got_v2 = (int *)malloc((k ? k : 1) * sizeof(int));
    size_t *got_f2 = (size_t *)malloc((k ? k : 1) * sizeof(size_t));
    if (!exp || !got_v || !got_f || !got_v2 || !got_f2) { printf("OOM\n"); exit(2); }

    size_t re = oracle_top(a, n, k, exp);
    size_t rg = p2_top_freq(a, n, got_v, got_f, k);
    (void)p2_top_freq(a, n, got_v2, got_f2, k);

    /* 不变量：oracle 全量频次之和必须等于 n（完整统计、不丢不重）。 */
    {
        pair_t all[4096];
        size_t cap = sizeof(all) / sizeof(all[0]);
        pair_t *p = all;
        int owned = 0;
        size_t m2 = 0;
        if (n > cap) {
            p = (pair_t *)malloc(n * sizeof(pair_t));
            if (!p) { printf("OOM\n"); exit(2); }
            owned = 1;
        }
        for (size_t i = 0; i < n; i++) {
            size_t f = m2;
            for (size_t j = 0; j < m2; j++) if (p[j].key == a[i]) { f = j; break; }
            if (f == m2) { p[m2].key = a[i]; p[m2].freq = 1; m2++; }
            else p[f].freq++;
        }
        size_t tot = 0;
        for (size_t j = 0; j < m2; j++) tot += p[j].freq;
        CHECK(tot == n, "%s n=%zu 频次总和 %zu != n（统计丢键或重复计数）",
              tag, n, tot);
        if (owned) free(p);
    }

    CHECK(rg == re, "%s n=%zu k=%zu: 返回项数 %zu != oracle %zu",
          tag, n, k, rg, re);
    for (size_t i = 0; i < rg && i < re; i++) {
        CHECK(got_v[i] == exp[i].key,
              "%s n=%zu k=%zu 第%zu项 值 %d != oracle %d",
              tag, n, k, i, got_v[i], exp[i].key);
        CHECK(got_f[i] == exp[i].freq,
              "%s n=%zu k=%zu 第%zu项 值%d 频次 %zu != oracle %zu",
              tag, n, k, i, got_v[i], got_f[i], exp[i].freq);
        CHECK(got_v[i] == got_v2[i] && got_f[i] == got_f2[i],
              "%s n=%zu k=%zu 第%zu项 两次运行不一致（非确定性）",
              tag, n, k, i);
        if (i > 0) {
            CHECK(got_f[i] <= got_f[i - 1],
                  "%s n=%zu k=%zu 第%zu项 频次未按降序", tag, n, k, i);
            if (got_f[i] == got_f[i - 1])
                CHECK(got_v[i] > got_v[i - 1],
                      "%s n=%zu k=%zu 同频未按值升序: 第%zu项 %d 后出 %d",
                      tag, n, k, i, got_v[i - 1], got_v[i]);
        }
    }
    free(exp); free(got_v); free(got_f); free(got_v2); free(got_f2);
}

static int *gen_data(size_t n, uint32_t distinct, uint32_t seed) {
    int *a = (int *)malloc(n * sizeof(int));
    if (!a) { printf("OOM\n"); exit(2); }
    /* 独立局部 RNG：不与全局 rng_state 共享，避免 oracle 取随机数时
     * 改动这里的序列，保证被测与 oracle 面对的是同一份数据。 */
    uint64_t st = seed ? (uint64_t)seed * 0x9e3779b97f4a7c15ULL : 1;
    for (size_t i = 0; i < n; i++) {
        st ^= st << 13; st ^= st >> 7; st ^= st << 17;
        a[i] = (int)((uint32_t)(st >> 32) % distinct) - (int)(distinct / 2);
    }
    return a;
}

int main(void) {
    setbuf(stdout, NULL);

    /* ---- 边界 ---- */
    int dummy_v[10]; size_t dummy_f[10];
    CHECK(p2_top_freq(NULL, 0, dummy_v, dummy_f, 10) == 0, "n=0 应返回 0");
    int one[1] = {42};
    CHECK(p2_top_freq(one, 1, dummy_v, dummy_f, 0) == 0, "k=0 应返回 0");
    size_t r = p2_top_freq(one, 1, dummy_v, dummy_f, 10);
    CHECK(r == 1 && dummy_v[0] == 42 && dummy_f[0] == 1, "单元素结果错误");

    /* 全相同 */
    int same[1000];
    for (int i = 0; i < 1000; i++) same[i] = -7;
    r = p2_top_freq(same, 1000, dummy_v, dummy_f, 10);
    CHECK(r == 1 && dummy_v[0] == -7 && dummy_f[0] == 1000, "全相同结果错误");

    /* 不同值只有 3 个、k=10：返回 3 项，按频次降序/同频值升序 */
    int three[30];
    for (int i = 0; i < 30; i++) three[i] = (int[]){5, -2, 5, 9, -2, 5}[i % 6];
    r = p2_top_freq(three, 30, dummy_v, dummy_f, 10);
    CHECK(r == 3, "3 个不同值 k=10 应返回 3，实际 %zu", r);
    CHECK(dummy_v[0] == 5 && dummy_f[0] == 15, "三值场景第 1 项错误");
    CHECK(dummy_v[1] == -2 && dummy_f[1] == 10, "三值场景第 2 项错误");
    CHECK(dummy_v[2] == 9 && dummy_f[2] == 5, "三值场景第 3 项错误");

    /* 频次全并列 -> 值升序 */
    int tie[6] = {30, 10, 20, 30, 10, 20};
    r = p2_top_freq(tie, 6, dummy_v, dummy_f, 3);
    CHECK(r == 3 && dummy_v[0] == 10 && dummy_v[1] == 20 && dummy_v[2] == 30,
          "全并列未按值升序: %d %d %d", dummy_v[0], dummy_v[1], dummy_v[2]);

    /* k > 不同值数 */
    r = p2_top_freq(tie, 6, dummy_v, dummy_f, 100);
    CHECK(r == 3, "k>m 应返回 m=3，实际 %zu", r);

    /* 手算：(3,1,4,1,5,9,2,6,5,3) -> 1:2 3:2 5:2 其余:1；前 3 为 1,3,5 */
    int iv[10] = {3, 1, 4, 1, 5, 9, 2, 6, 5, 3};
    r = p2_top_freq(iv, 10, dummy_v, dummy_f, 3);
    CHECK(r == 3 && dummy_v[0] == 1 && dummy_v[1] == 3 && dummy_v[2] == 5
          && dummy_f[0] == 2, "手算样例前 3 错误");
    /* 前 5：1,3,5（频次 2）之后是频次 1 中键最小的 2,4（6、9 被淘汰） */
    r = p2_top_freq(iv, 10, dummy_v, dummy_f, 5);
    CHECK(r == 5 && dummy_v[3] == 2 && dummy_v[4] == 4,
          "手算样例第 4/5 项错误: %d %d（应为 2 4）", dummy_v[3], dummy_v[4]);

    /* ---- 与暴力 oracle 对照：规模 x 基数矩阵 ---- */
    static const size_t scales[] = {100, 1000, 10000, 100000, 1000000};
    static const uint32_t cards[] = {1, 2, 3, 7, 100, 997, 10000};
    for (unsigned si = 0; si < sizeof(scales) / sizeof(scales[0]); si++) {
        size_t n = scales[si];
        for (unsigned ci = 0; ci < sizeof(cards) / sizeof(cards[0]); ci++) {
            uint32_t d = cards[ci];
            if (d > n) continue;
            int *a = gen_data(n, d, 0x1234 + si * 131 + ci * 17);
            check_against_oracle(a, n, 10, "rand");
            if (n <= 100000) check_against_oracle(a, n, 1, "rand-k1");
            if (n <= 100000) check_against_oracle(a, n, 3, "rand-k3");
            free(a);
        }
    }

    /* 极端：全部不同值（频次全 1，前 10 即最小的 10 个值） */
    {
        size_t n = 200000;
        int *a = gen_data(n, (uint32_t)n, 777);
        check_against_oracle(a, n, 10, "all-distinct");
        free(a);
    }

    /* 偏态：一个高频项 + 大量低频项 */
    {
        size_t n = 500000;
        int *a = (int *)malloc(n * sizeof(int));
        rng_state = 424242;
        for (size_t i = 0; i < n; i++)
            a[i] = (i < n / 2) ? 123456 : rnd_int(-100000, 100000);
        check_against_oracle(a, n, 10, "skewed");
        free(a);
    }

    if (g_fail) { printf("test_top_freq: %d 项失败\n", g_fail); return 1; }
    printf("test_top_freq: 全部通过（边界/并列/确定性/多规模多基数 oracle 对照）\n");
    return 0;
}
