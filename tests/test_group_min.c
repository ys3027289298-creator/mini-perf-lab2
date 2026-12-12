/* p2_group_min 验收测试：题面五条 + “第六组串到第三组”的回归场景。
 *
 * 直接运行：./build/plain/test_group_min
 * 退出码 0 表示全部通过；计时只打印、不在这里卡 33ms（SLO 由
 * bench/bench_group_min.py 用多轮统计守门，避免共享机抢占导致误红）。
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdarg.h>
#include <limits.h>
#include <time.h>
#include <string.h>
#include <math.h>
#include "perf2.h"

static int g_fail = 0;
static int g_checks = 0;

#define CHECK(cond, msg) do { \
    g_checks++; \
    if (cond) { printf("  ok: %s\n", msg); } \
    else { g_fail++; printf("  FAIL: %s  (%s:%d)\n", msg, __FILE__, __LINE__); } \
} while (0)

static void checkf(int cond, const char *fmt, ...) {
    g_checks++;
    va_list ap;
    va_start(ap, fmt);
    if (cond) {
        printf("  ok: ");
        vprintf(fmt, ap);
        printf("\n");
    } else {
        g_fail++;
        printf("  FAIL: ");
        vprintf(fmt, ap);
        printf("  (%s)\n", __FILE__);
    }
    va_end(ap);
}

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e3 + (double)ts.tv_nsec / 1e6;
}

/* 独立参考：题面定义的最直白实现（首次出现顺序 + 逐组取 min）。 */
static size_t ref_group_min(const int *keys, const double *vals, size_t n,
                           int *ru, double *rm) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t f = m;
        for (size_t j = 0; j < m; j++)
            if (ru[j] == keys[i]) { f = j; break; }
        if (f == m) { ru[m] = keys[i]; rm[m] = vals[i]; m++; }
        else if (vals[i] < rm[f]) rm[f] = vals[i];
    }
    return m;
}

static uint32_t rng_state = 0x12345678u;
static uint32_t rnd(void) {
    rng_state ^= rng_state << 13;
    rng_state ^= rng_state >> 17;
    rng_state ^= rng_state << 5;
    return rng_state;
}

/* 构造“每组已知最小值”的分块数据：第 g 块键为 g，块内值恒为 5000，
 * 只在块中点放一个 sentinel = 100 + g，因此该组最小值确定为 100+g。 */
static void build_blocks(size_t n, const size_t *sizes, size_t ng,
                         int **keys_out, double **vals_out, double *sentinels) {
    int *keys = malloc(n * sizeof(int));
    double *vals = malloc(n * sizeof(double));
    CHECK(keys && vals, "分配 8M 级测试缓冲");
    size_t off = 0;
    for (size_t g = 0; g < ng; g++) {
        size_t s = sizes ? sizes[g] : n / ng;
        double sent = 100.0 + (double)g;
        sentinels[g] = sent;
        for (size_t k = 0; k < s; k++) {
            size_t i = off + k;
            keys[i] = (int)g;
            vals[i] = 5000.0;
        }
        vals[off + s / 2] = sent;
        off += s;
    }
    *keys_out = keys;
    *vals_out = vals;
}

static void expect_block_mins(const char *tag, const int *uniq, const double *mins,
                              size_t m, size_t ng, const double *sent) {
    int order_ok = (m == ng);
    for (size_t g = 0; g < ng && order_ok; g++)
        if (uniq[g] != (int)g) order_ok = 0;
    checkf(order_ok, "%s：组数与首次出现顺序为 0..%zu", tag, ng - 1);
    int min_ok = 1;
    for (size_t g = 0; g < ng; g++)
        if (mins[g] != sent[g]) min_ok = 0;
    checkf(min_ok, "%s：每组最小值严格等于该组埋入的 sentinel", tag);
    /* 回归题面现象：第 6 组（下标 5）绝不能报成第 3 组（下标 2）的值。 */
    if (ng == 8)
        checkf(mins[5] == sent[5] && mins[5] != sent[2],
              "%s：第六组报第六组自己的最小值（%.1f），不串到第三组（%.1f）",
              tag, mins[5], mins[2]);
}

int main(void) {
    setbuf(stdout, NULL);

    /* ---------- [1] 题面原始场景的缩小回归：8 组、等块 ---------- */
    printf("[1] 八组等块（缩小版，含第六/第三组串槽回归）\n");
    {
        size_t ng = 8, per = 1237, n = ng * per;
        size_t sizes[8];
        for (int g = 0; g < 8; g++) sizes[g] = per;
        int *keys; double *vals, sent[8];
        build_blocks(n, sizes, ng, &keys, &vals, sent);
        int uniq[64]; double mins[64];
        size_t m = (size_t)p2_group_min(keys, vals, n, uniq, mins);
        expect_block_mins("等块", uniq, mins, m, ng, sent);
        free(keys); free(vals);
    }

    /* ---------- [2] 每组个数不同：题面说从第三组开始串 ---------- */
    printf("[2] 八组不等长（几何递增，覆盖第三组起的错位）\n");
    {
        size_t ng = 8;
        size_t sizes[8] = {3, 7, 15, 31, 63, 127, 255, 511}; /* 和=1012 */
        size_t n = 0;
        for (int g = 0; g < 8; g++) n += sizes[g];
        int *keys; double *vals, sent[8];
        build_blocks(n, sizes, ng, &keys, &vals, sent);
        int uniq[64]; double mins[64];
        size_t m = (size_t)p2_group_min(keys, vals, n, uniq, mins);
        expect_block_mins("不等长", uniq, mins, m, ng, sent);
        /* 额外把每组最小值改成差异极大的数，任何槽位错位都会立刻暴露。 */
        for (size_t i = 0; i < n; i++) vals[i] = 9999.0;
        size_t off = 0;
        for (size_t g = 0; g < ng; g++) {
            vals[off + sizes[g] / 2] = -1000.0 - (double)g * 17.0;
            off += sizes[g];
        }
        m = (size_t)p2_group_min(keys, vals, n, uniq, mins);
        int ok = (m == 8);
        for (size_t g = 0; g < 8; g++)
            if (mins[g] != -1000.0 - (double)g * 17.0) ok = 0;
        CHECK(ok, "不等长 + 每组独立极小值：八个槽位全部各归各组");
        free(keys); free(vals);
    }

    /* ---------- [3] 组数为一 = 整份最小值 ---------- */
    printf("[3] 只有一个组\n");
    {
        int keys[10] = {7, 7, 7, 7, 7, 7, 7, 7, 7, 7};
        double vals[10] = {3.0, 1.0, 4.0, 1.0, 5.0, 9.0, 2.0, 6.0, 5.0, 3.0};
        int uniq[4]; double mins[4];
        size_t m = (size_t)p2_group_min(keys, vals, 10, uniq, mins);
        CHECK(m == 1 && uniq[0] == 7 && mins[0] == 1.0,
              "m=1：返回整份最小值 1.0");

        double big[8000];
        int *k1 = malloc(8000 * sizeof(int));
        for (int i = 0; i < 8000; i++) { k1[i] = -1; big[i] = (double)(rnd() % 100000) + 0.5; }
        big[4242] = -12345.5;
        size_t m2 = (size_t)p2_group_min(k1, big, 8000, uniq, mins);
        CHECK(m2 == 1 && uniq[0] == -1 && mins[0] == -12345.5,
              "m=1 大规模随机值：最小值等于整份最小");
        free(k1);
    }

    /* ---------- [4] 每组只有一个数 = 那个数 ---------- */
    printf("[4] 每组恰好一个元素（m=n，键互不相同且乱序）\n");
    {
        size_t n = 500;
        int *keys = malloc(n * sizeof(int));
        double *vals = malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) { keys[i] = (int)(1000 + ((i * 7919) % n)); vals[i] = (double)i * 0.25; }
        /* 上面的键可能重复，改成严格互异的乱序排列 */
        for (size_t i = 0; i < n; i++) keys[i] = (int)i;
        for (size_t i = n - 1; i > 0; i--) {
            size_t j = rnd() % (i + 1);
            int tk = keys[i]; keys[i] = keys[j]; keys[j] = tk;
            double tv = vals[i]; vals[i] = vals[j]; vals[j] = tv;
        }
        int *uniq = malloc(n * sizeof(int));
        double *mins = malloc(n * sizeof(double));
        size_t m = (size_t)p2_group_min(keys, vals, n, uniq, mins);
        int ok = (m == n);
        for (size_t g = 0; g < n && ok; g++) {
            int found = 0;
            for (size_t i = 0; i < n; i++)
                if (keys[i] == uniq[g]) {
                    if (mins[g] != vals[i]) ok = 0;
                    found = 1;
                    break;
                }
            if (!found) ok = 0;
            if (g > 0 && uniq[g] == uniq[g - 1]) ok = 0;
        }
        CHECK(ok, "单元素组：m=n 且每个输出等于该组唯一元素");
        free(keys); free(vals); free(uniq); free(mins);
    }

    /* ---------- [5] 组内全部相同 = 那个数 ---------- */
    printf("[5] 每个组内所有值相等\n");
    {
        size_t n = 2000;
        int *keys = malloc(n * sizeof(int));
        double *vals = malloc(n * sizeof(double));
        double expect[16];
        for (int g = 0; g < 16; g++) expect[g] = -50.0 + (double)g * 3.25;
        for (size_t i = 0; i < n; i++) {
            int g = (int)(rnd() % 16);
            keys[i] = 100 + g;
            vals[i] = expect[g];
        }
        int uniq[32]; double mins[32];
        size_t m = (size_t)p2_group_min(keys, vals, n, uniq, mins);
        int ok = (m == 16);
        for (size_t g = 0; g < m; g++) {
            int gid = uniq[g] - 100;
            if (gid < 0 || gid >= 16 || mins[g] != expect[gid]) ok = 0;
        }
        CHECK(ok, "组内全相等：每组最小值就是该常数");
        free(keys); free(vals);
    }

    /* ---------- [6] 随机对拍参考实现（多规模/多分布） ---------- */
    printf("[6] 随机数据与直白参考实现对拍\n");
    {
        int total_cases = 0;
        size_t sizes[] = {0, 1, 2, 3, 4, 7, 8, 9, 16, 31, 33, 100, 999, 2000};
        for (unsigned si = 0; si < sizeof(sizes) / sizeof(sizes[0]); si++) {
            size_t n = sizes[si];
            for (int dist = 0; dist < 6; dist++) {
                int *keys = malloc((n ? n : 1) * sizeof(int));
                double *vals = malloc((n ? n : 1) * sizeof(double));
                int *ru = malloc((n ? n : 1) * sizeof(int));
                double *rm = malloc((n ? n : 1) * sizeof(double));
                int *uu = malloc((n ? n : 1) * sizeof(int));
                double *mm = malloc((n ? n : 1) * sizeof(double));
                for (size_t i = 0; i < n; i++) {
                    switch (dist) {
                        case 0: keys[i] = (int)(rnd() % 8); break;                 /* 八组紧凑 */
                        case 1: keys[i] = (int)(rnd() % 3); break;                   /* 三组 */
                        case 2: keys[i] = (int)((int32_t)rnd()); break;              /* 全 int 域稀疏 */
                        case 3: keys[i] = (int)i; break;                            /* 全互异 */
                        case 4: keys[i] = (rnd() & 1) ? INT_MIN : INT_MAX; break;   /* 极值键 */
                        default: keys[i] = 42; break;                               /* 单组 */
                    }
                    vals[i] = (double)(rnd() % 10000) + (double)(rnd() % 100) / 100.0
                            - 5000.0;
                    if (dist == 5) vals[i] = 7.5;
                }
                size_t rm_m = ref_group_min(keys, vals, n, ru, rm);
                size_t got_m = (size_t)p2_group_min(keys, vals, n, uu, mm);
                int ok = (rm_m == got_m);
                for (size_t g = 0; ok && g < rm_m; g++)
                    if (ru[g] != uu[g] || rm[g] != mm[g]) ok = 0;
                if (!ok) {
                    printf("  FAIL: n=%zu dist=%d ref_m=%zu got_m=%zu\n", n, dist, rm_m, got_m);
                    g_fail++;
                }
                total_cases++;
                free(keys); free(vals); free(ru); free(rm); free(uu); free(mm);
            }
        }
        CHECK(g_fail == 0, "84 组随机/边界用例全部与参考实现逐槽一致");
        (void)total_cases;
    }

    /* ---------- [7] 极端值与退化输入 ---------- */
    printf("[7] 极端 double / n=0\n");
    {
        int k[4] = {0, 0, 1, 1};
        double v[4] = {-1e308, 1e308, -0.0, 0.0};
        int u[4]; double m[4];
        size_t mm = (size_t)p2_group_min(k, v, 4, u, m);
        CHECK(mm == 2 && m[0] == -1e308 && m[1] == -0.0 && m[1] == 0.0,
              "极端浮点：-1e308 与 -0.0/+0.0 选择正确");
        size_t z = (size_t)p2_group_min(NULL, NULL, 0, NULL, NULL);
        CHECK(z == 0, "n=0（空指针缓冲）安全返回 0");
    }

    /* ---------- [8] 800 万 / 八组规模正确性 + 计时 ---------- */
    printf("[8] 8,000,000 × 8 组：正确性与耗时（等块 + 不等长）\n");
    {
        const size_t N = 8000000;
        size_t eq[8];
        for (int g = 0; g < 8; g++) eq[g] = N / 8;
        size_t uneq[8] = {50000, 120000, 300000, 700000, 1000000,
                          1500000, 1800000, 2530000};
        const char *tags[2] = {"等块", "不等长"};
        size_t *layouts[2] = {eq, uneq};
        for (int L = 0; L < 2; L++) {
            int *keys; double *vals, sent[8];
            build_blocks(N, layouts[L], 8, &keys, &vals, sent);
            int *uniq = malloc(N * sizeof(int));
            double *mins = malloc(N * sizeof(double));
            double best = 1e9;
            size_t m = 0;
            for (int r = 0; r < 7; r++) {
                double t0 = now_ms();
                m = (size_t)p2_group_min(keys, vals, N, uniq, mins);
                double dt = now_ms() - t0;
                if (dt < best) best = dt;
            }
            int ok = (m == 8);
            for (int g = 0; g < 8; g++)
                if (uniq[g] != g || mins[g] != sent[g]) ok = 0;
            CHECK(ok, tags[L]);
            printf("  %s 8M/8 best-of-7 = %.2f ms（SLO 33 ms，Python bench 做守门统计）\n",
                   tags[L], best);
            free(keys); free(vals); free(uniq); free(mins);
        }
    }

    printf("\n==== test_group_min: %d checks, %d failures ====\n", g_checks, g_fail);
    if (g_fail == 0) printf("ALL TESTS PASSED\n");
    return g_fail ? 1 : 0;
}
