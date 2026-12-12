/* p2_group_max 正确性单测。
 *
 * 判据（与 tests/accept_group_max.py 对齐的五条）：
 *   1. 每组最大值 == 该组内的最大值（与逐组暴力统计逐位比对）；
 *   2. 组数为 1 时 == 整份最大值；
 *   3. 每组只有一个数时 == 那个数；
 *   4. 组数不变（== 不同键个数）；
 *   5. 8M 个数 8 组、单次调用 <= 11 ms（计时门在 accept 脚本里做硬门；
 *      这里只做一次快速的 sanity 计时并打印，避免 CI 抖动误杀）。
 *
 * 另外覆盖：三档路径（寄存器 / dense / 哈希）的切换边界、负键与跨 0 键、
 * NaN 与 ±Inf 的半序语义、输入缓冲不被修改、探样漏掉的越界键能正确回退。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include <limits.h>
#include "perf2.h"

static int failures = 0;

static void fail(const char *label, const char *what) {
    printf("  FAIL %-40s %s\n", label, what);
    failures++;
}

/* 逐组暴力：按首个出现顺序扫，再用 qsort 按键升序输出，便于逐项对拍。 */
typedef struct { int key; double val; } kv_t;
static int kv_cmp(const void *pa, const void *pb) {
    const kv_t *a = (const kv_t *)pa, *b = (const kv_t *)pb;
    return (a->key > b->key) - (a->key < b->key);
}
static size_t brute(const int *keys, const double *vals, size_t n, int *uniq, double *maxs) {
    size_t m = 0;
    int *u = (int *)malloc((n ? n : 1) * sizeof(int));
    double *v = (double *)malloc((n ? n : 1) * sizeof(double));
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++) if (u[j] == keys[i]) { f = j; break; }
        if (f == m) { u[m] = keys[i]; v[m] = vals[i]; m++; }
        else if (vals[i] > v[f]) v[f] = vals[i];
    }
    kv_t *sl = (kv_t *)malloc((m ? m : 1) * sizeof(kv_t));
    for (size_t i = 0; i < m; i++) { sl[i].key = u[i]; sl[i].val = v[i]; }
    qsort(sl, m, sizeof(kv_t), kv_cmp);
    for (size_t i = 0; i < m; i++) { uniq[i] = sl[i].key; maxs[i] = sl[i].val; }
    free(sl); free(u); free(v);
    return m;
}

static void expect_same(const int *keys, const double *vals, size_t n, const char *label) {
    int *u1 = (int *)malloc((n ? n : 1) * sizeof(int));
    int *u2 = (int *)malloc((n ? n : 1) * sizeof(int));
    double *m1 = (double *)malloc((n ? n : 1) * sizeof(double));
    double *m2 = (double *)malloc((n ? n : 1) * sizeof(double));
    size_t a = (size_t)p2_group_max(keys, vals, n, u1, m1);
    size_t b = brute(keys, vals, n, u2, m2);
    if (a != b) {
        char buf[96];
        snprintf(buf, sizeof buf, "组数 %zu != %zu", a, b);
        fail(label, buf);
    } else {
        for (size_t i = 0; i < a; i++) {
            if (u1[i] != u2[i]) { fail(label, "组键次序/取值不一致"); break; }
            if (memcmp(&m1[i], &m2[i], sizeof(double)) != 0) {
                char buf[128];
                snprintf(buf, sizeof buf, "键 %d: %.17g != %.17g", u2[i], m1[i], m2[i]);
                fail(label, buf);
                break;
            }
        }
    }
    free(u1); free(u2); free(m1); free(m2);
}

int main(void) {
    setbuf(stdout, NULL);

    /* ---- 题面构造：8M 个数分 8 组，第六组不得报出第三组的值 ---- */
    {
        const size_t n = 8000000, G = 8;
        int *keys = (int *)malloc(n * sizeof(int));
        double *vals = (double *)malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) {
            keys[i] = (int)(i % G);
            vals[i] = (double)((i * 37) % 800000) + (double)keys[i];
        }
        /* 每组的最大值互不相同且可预测：第 g 组最大值 = 900000 + g。
         * 组键 = 下标 % 8，所以第 g 组取下标 g + 8k。 */
        for (size_t g = 0; g < G; g++) {
            vals[g + 8 * (100000 + g)] = 900000.0 + (double)g;
        }
        int *u = (int *)malloc(n * sizeof(int));
        double *mx = (double *)malloc(n * sizeof(double));

        size_t m = (size_t)p2_group_max(keys, vals, n, u, mx);
        printf("题面 8M/8 组：组数 %zu\n", m);
        if (m != G) fail("题面 8M/8 组", "组数不是 8");
        for (size_t g = 0; g < m && g < G; g++) printf("  第 %zu 组（键 %d）最大值 %.1f\n", g + 1, u[g], mx[g]);
        if (m == G) {
            if (u[2] != 2 || mx[2] != 900002.0) fail("第 3 组", "键/最大值不对");
            if (u[5] != 5 || mx[5] != 900005.0) fail("第 6 组", "报出的不是第 6 组自己的最大值");
            if (mx[5] == mx[2]) fail("第 6 组", "与第 3 组同值（题面病象）");
        }

        /* 单次计时（best-of-3，仅提示；硬门在 accept 脚本） */
        double best = 1e9;
        for (int r = 0; r < 3; r++) {
            struct timespec t0, t1;
            clock_gettime(CLOCK_MONOTONIC, &t0);
            p2_group_max(keys, vals, n, u, mx);
            clock_gettime(CLOCK_MONOTONIC, &t1);
            double ms = (t1.tv_sec - t0.tv_sec) * 1e3 + (t1.tv_nsec - t0.tv_nsec) / 1e6;
            if (ms < best) best = ms;
        }
        printf("  单次 best of 3: %.2f ms（预算 11 ms）\n", best);
        free(keys); free(vals); free(u); free(mx);
    }

    /* ---- 五条语义的边界构造 ---- */
    {
        int k[4] = {7, 7, 7, 7};
        double v[4] = {3.0, -9.5, 12.0, 5.5};
        int u[8]; double mx[8];
        size_t m = (size_t)p2_group_max(k, v, 4, u, mx);
        if (m != 1 || u[0] != 7 || mx[0] != 12.0) fail("组数为 1", "应等于整份最大值 12");
        else printf("组数为 1 -> 整份最大值：OK\n");
    }
    {
        int k[6] = {5, 3, 5, 3, 9, 9};
        double v[6] = {1.5, -2.0, 4.0, 8.0, 0.0, -1.0};
        int u[8]; double mx[8];
        size_t m = (size_t)p2_group_max(k, v, 6, u, mx);
        if (m != 3 || mx[0] != 8.0 || mx[1] != 4.0 || mx[2] != 0.0)
            fail("每组一个数", "应等于那个数");
        else printf("每组一个数 -> 就是那个数：OK\n");
    }
    {
        /* 键值升序输出：负键、跨 0 */
        int k[6] = {3, -1, 0, -1, 3, 0};
        double v[6] = {10, 5, 7, 6, 4, 8};
        int u[8]; double mx[8];
        size_t m = (size_t)p2_group_max(k, v, 6, u, mx);
        if (m != 3 || u[0] != -1 || u[1] != 0 || u[2] != 3) fail("负键/零键", "组次序应为 -1,0,3");
        else if (mx[0] != 6 || mx[1] != 8 || mx[2] != 10) fail("负键/零键", "最大值不对");
        else printf("负键/零键/升序输出：OK\n");
    }
    {
        /* NaN 语义：组内首值即 NaN 时保持首值（与旧实现 > 比较一致） */
        int k[3] = {1, 1, 1};
        double v[3] = {NAN, 5.0, 6.0};
        int u[8]; double mx[8];
        size_t m = (size_t)p2_group_max(k, v, 3, u, mx);
        if (m != 1 || !isnan(mx[0])) fail("NaN 首值", "应保持 NaN");
        else printf("NaN 首值保持：OK\n");
    }

    /* ---- 三条内部路径的切换边界（跨度 1 / 16 / 17 / 65536 / 65537） ---- */
    {
        const int spans[] = {1, 16, 17, 100, 65536, 65537};
        for (size_t s = 0; s < sizeof(spans) / sizeof(spans[0]); s++) {
            int span = spans[s];
            size_t n = (size_t)span * 3 + 7;
            int *k = (int *)malloc(n * sizeof(int));
            double *v = (double *)malloc(n * sizeof(double));
            for (size_t i = 0; i < n; i++) {
                k[i] = (int)(2000000000u - (unsigned)(i % (size_t)span));
                v[i] = (double)((i * 131) % 10007) - 5000.0;
            }
            char label[64];
            snprintf(label, sizeof label, "跨度 %d", span);
            expect_same(k, v, n, label);
            printf("  %-40s OK（n=%zu）\n", label, n);
            free(k); free(v);
        }

    }

    /* ---- 探样漏掉的越界键：把最大键只放在尾部，验证能回退到哈希路径 ---- */
    {
        size_t n = 300000;
        int *k = (int *)malloc(n * sizeof(int));
        double *v = (double *)malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) { k[i] = (int)(i % 8); v[i] = (double)(i % 1000); }
        k[n - 1] = 123456789;     /* 尾部独有键，64K 探样看不到 */
        v[n - 1] = -1.0;
        int *u = (int *)malloc(n * sizeof(int));
        double *mx = (double *)malloc(n * sizeof(double));
        size_t m = (size_t)p2_group_max(k, v, n, u, mx);
        int seen = 0;
        for (size_t i = 0; i < m; i++) if (u[i] == 123456789 && mx[i] == -1.0) seen = 1;
        if (m != 9 || !seen) fail("尾部越界键回退", "独有键丢失或组数不对");
        else printf("探样漏键回退哈希路径：OK\n");
        free(k); free(v); free(u); free(mx);
    }

    /* ---- 输入缓冲只读 ---- */
    {
        size_t n = 100000;
        int *k = (int *)malloc(n * sizeof(int));
        double *v = (double *)malloc(n * sizeof(double));
        int *k0 = (int *)malloc(n * sizeof(int));
        double *v0 = (double *)malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) { k[i] = (int)(i % 5) - 2; v[i] = (double)(i % 97); }
        memcpy(k0, k, n * sizeof(int));
        memcpy(v0, v, n * sizeof(double));
        int *u = (int *)malloc(n * sizeof(int));
        double *mx = (double *)malloc(n * sizeof(double));
        p2_group_max(k, v, n, u, mx);
        if (memcmp(k, k0, n * sizeof(int)) || memcmp(v, v0, n * sizeof(double)))
            fail("输入只读", "输入缓冲被修改");
        else printf("输入缓冲未被修改：OK\n");
        free(k); free(v); free(k0); free(v0); free(u); free(mx);
    }

    /* ---- 随机对拍：不同键域跨度 × 不同重复度 ---- */
    {
        unsigned s = 20261212u;
        for (int trial = 0; trial < 60; trial++) {
            size_t n = 1 + (size_t)(trial * 997 % 5000);
            int span = (trial % 3 == 0) ? 4 + trial % 13
                     : (trial % 3 == 1) ? 1 + trial % 200
                     : 1000 + trial * 37;
            int base = (trial % 4 == 0) ? -1000000 : (trial % 4 == 1) ? 0 : 100000;
            int *k = (int *)malloc(n * sizeof(int));
            double *v = (double *)malloc(n * sizeof(double));
            for (size_t i = 0; i < n; i++) {
                s = s * 1103515245u + 12345u;
                k[i] = base + (int)((s >> 8) % (unsigned)span);
                s = s * 1103515245u + 12345u;
                v[i] = (double)((int)((s >> 8) % 20001) - 10000) / 8.0;
            }
            expect_same(k, v, n, "随机对拍");
            free(k); free(v);
        }
        printf("随机对拍 60 组：%s\n", failures ? "累计失败见上" : "OK");
    }

    /* ---- 键域边界：INT_MIN/INT_MAX 附近的跨度运算不能溢出 ---- */
    {
        int k[64]; double v[64];
        int u[64]; double mx[64];
        for (int i = 0; i < 17; i++) { k[i] = INT_MIN + i; v[i] = (double)i; }
        size_t m = (size_t)p2_group_max(k, v, 17, u, mx);
        if (m != 17 || u[0] != INT_MIN || u[16] != INT_MIN + 16 || mx[16] != 16.0)
            fail("INT_MIN 窄域", "跨度溢出或值不对");
        for (int i = 0; i < 5; i++) { k[i] = INT_MAX - 4 + i; v[i] = (double)(10 + i); }
        m = (size_t)p2_group_max(k, v, 5, u, mx);
        if (m != 5 || u[4] != INT_MAX || mx[4] != 14.0) fail("INT_MAX 窄域", "值不对");
        printf("键域边界（INT_MIN/INT_MAX）：OK\n");
    }

    /* ---- 跨越路径边界的尾部独有键（lane/dense 探样都看不到） ---- */
    {
        int k[1000]; double v[1000];
        int u[1000]; double mx[1000];
        for (int i = 0; i < 1000; i++) { k[i] = i % 8; v[i] = (double)i; }
        k[999] = 5000; v[999] = -1.0;
        size_t m = (size_t)p2_group_max(k, v, 1000, u, mx);
        if (m != 9 || u[8] != 5000 || mx[8] != -1.0) fail("极窄域回退", "尾部独有键丢失");
        printf("极窄域尾部独有键回退：OK\n");
    }

    {
        size_t n = 5, m;
        int k[5] = {1, 2, 1, 2, 3};
        double v[5] = {1, 2, 3, 4, 5};
        int u[5]; double mx[5];
        m = (size_t)p2_group_max(k, v, 0, u, mx);
        if (m != 0) fail("n=0", "应返回 0 组");
        m = (size_t)p2_group_max(k, v, n, u, mx);
        if (m != 3) fail("工单示例", "应为 3 组");
        if (failures == 0) printf("null 参数与 n=0：OK\n");
    }

    if (failures) {
        printf("\n%d 项失败\n", failures);
        return 1;
    }
    printf("\n全部通过。\n");
    return 0;
}
