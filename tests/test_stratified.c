/* 分层抽样 p2_stratified_sample 的五项硬指标验收：
 *   1. 每层抽到的比例与该层占比之差 <= 1 个百分点（多种层结构 x 多种子）
 *   2. 样本总数 == 请求的 k（返回值与写出的个数一致）
 *   3. 层数不变：k >= 层数时每个输入层都在样本中出现，且不出现输入之外的值
 *   4. 同一个种子两次结果逐项相同
 *   5. 抽 1000 个的 C 侧单次调用中位数 <= 220 微秒
 * 另覆盖：k==n 普查、k>n 有放回、k<m、空输入、k=0、NULL、单层、
 * 含单元素小层、交错布局、键值非 0 起始，以及数千组随机不变量压力。
 * 退出码 0 = 全部通过。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <stdint.h>
#include <math.h>
#include "../include/perf2.h"

static int g_fail = 0;
static int g_checks = 0;

/* sanitizer 构建下插桩会让计时放大数倍，220us 硬阈值只在普通 -O2 构建判定；
 * 正确性与 3000 组压力在 ASan/UBSan 下照常全跑。 */
#if defined(__clang__)
#  if __has_feature(address_sanitizer) || __has_feature(undefined_behavior_sanitizer)
#    define STRAT_SANITIZER_BUILD 1
#  endif
#endif
#if defined(__SANITIZE_ADDRESS__) || defined(__SANITIZE_UNDEFINED__)
#  define STRAT_SANITIZER_BUILD 1
#endif
#ifndef STRAT_SANITIZER_BUILD
#  define STRAT_SANITIZER_BUILD 0
#endif

#define CHECK(cond, name) do { \
    g_checks++; \
    if (!(cond)) { g_fail++; printf("  [FAIL] %s\n", name); } \
    else { printf("  [PASS] %s\n", name); } \
} while (0)

static double now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1e6 + (double)ts.tv_nsec / 1e3;
}

static int cmp_double(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

/* 按首次出现顺序取层标签，返回层数 m；ulab 至少 n 个 int。 */
static size_t layer_labels(const int *keys, size_t n, int *ulab) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        size_t j;
        for (j = 0; j < m; j++) if (ulab[j] == keys[i]) break;
        if (j == m) ulab[m++] = keys[i];
    }
    return m;
}

static int label_index(const int *ulab, size_t m, int v) {
    for (size_t g = 0; g < m; g++) if (ulab[g] == v) return (int)g;
    return -1;
}

/* 由各层人数构造连续成块的 keys：第 g 层键值 = base + g。 */
static int *make_block_keys(const size_t *parts, size_t m, int base, size_t *out_n) {
    size_t n = 0;
    for (size_t g = 0; g < m; g++) n += parts[g];
    int *keys = (int *)malloc(n ? n * sizeof(int) : 1);
    if (!keys) return NULL;
    size_t i = 0;
    for (size_t g = 0; g < m; g++)
        for (size_t j = 0; j < parts[g]; j++) keys[i++] = base + (int)g;
    *out_n = n;
    return keys;
}

/* 对一组 keys/k/seed 做四项不变量审计；返回最大层占比偏差（百分点），
 * 并通过 fail 标志记录违反项。expect_k 为要求的返回个数。 */
static double audit_case(const char *tag, const int *keys, size_t n,
                        size_t k, size_t expect_k, unsigned seed,
                        int require_cover, double tol_pp) {
    double worst_pp = 0.0;
    int *ulab = (int *)malloc((n ? n : 1) * sizeof(int));
    int *o1 = (int *)malloc((k ? k : 1) * sizeof(int));
    int *o2 = (int *)malloc((k ? k : 1) * sizeof(int));
    if (!ulab || !o1 || !o2) { printf("  [FAIL] %s: OOM\n", tag); g_fail++; goto out; }

    size_t m = layer_labels(keys, n, ulab);
    size_t got1 = p2_stratified_sample(keys, n, o1, k, seed);
    size_t got2 = p2_stratified_sample(keys, n, o2, k, seed);

    if (got1 != expect_k) {
        printf("  [FAIL] %s seed=%u: got=%zu expect=%zu（总数不等）\n", tag, seed, got1, expect_k);
        g_fail++;
    }
    if (got2 != got1) {
        printf("  [FAIL] %s seed=%u: 两次返回长度不一致 %zu vs %zu\n", tag, seed, got2, got1);
        g_fail++;
    }
    if (got1 == k && memcmp(o1, o2, k * sizeof(int)) != 0) {
        printf("  [FAIL] %s seed=%u: 同种子两次结果不一致\n", tag, seed);
        g_fail++;
    }

    size_t *pop = (size_t *)calloc(m ? m : 1, sizeof(size_t));
    size_t *cnt = (size_t *)calloc(m ? m : 1, sizeof(size_t));
    if (!pop || !cnt) { printf("  [FAIL] %s: OOM\n", tag); g_fail++; free(pop); goto out; }
    for (size_t i = 0; i < n; i++) {
        int g = label_index(ulab, m, keys[i]);
        if (g >= 0) pop[g]++;
    }
    int bad_value = 0;
    for (size_t i = 0; i < got1; i++) {
        int g = label_index(ulab, m, o1[i]);
        if (g < 0) { bad_value = 1; break; }
        cnt[g]++;
    }
    if (bad_value) {
        printf("  [FAIL] %s seed=%u: 样本含输入中不存在的层值\n", tag, seed);
        g_fail++;
    }

    for (size_t g = 0; g < m; g++) {
        double share_s = got1 ? (double)cnt[g] / (double)got1 : 0.0;
        double share_p = n ? (double)pop[g] / (double)n : 0.0;
        double dev_pp = fabs(share_s - share_p) * 100.0;
        if (dev_pp > worst_pp) worst_pp = dev_pp;
        if (dev_pp > tol_pp + 1e-9) {
            printf("  [FAIL] %s seed=%u 层%zu(key=%d): 样本 %.3f%% vs 总体 %.3f%%，偏差 %.3f pp > %.2f\n",
                   tag, seed, g, ulab[g], share_s * 100, share_p * 100, dev_pp, tol_pp);
            g_fail++;
        }
        if (require_cover && k >= m && cnt[g] == 0) {
            printf("  [FAIL] %s seed=%u: 层 %d 未被抽中（层数改变）\n", tag, seed, ulab[g]);
            g_fail++;
        }
    }
    free(pop);
    free(cnt);
out:
    free(ulab); free(o1); free(o2);
    return worst_pp;
}

/* C 侧单次调用计时：预热后取 31 次中位数（微秒）。 */
static double time_call_us(const int *keys, size_t n, size_t k, size_t m) {
    (void)m;
    int *out = (int *)malloc((k ? k : 1) * sizeof(int));
    if (!out) return -1.0;
    for (int r = 0; r < 10; r++) p2_stratified_sample(keys, n, out, k, (unsigned)(r + 1));
    double ts[31];
    for (int r = 0; r < 31; r++) {
        double t0 = now_us();
        p2_stratified_sample(keys, n, out, k, (unsigned)(100 + r));
        ts[r] = now_us() - t0;
    }
    free(out);
    qsort(ts, 31, sizeof(double), cmp_double);
    return ts[15];
}

static unsigned stress_rng_state = 987654321u;
static unsigned stress_rnd(void) {
    stress_rng_state = stress_rng_state * 1103515245u + 12345u;
    return stress_rng_state;
}

int main(void) {
    setbuf(stdout, NULL);
    const unsigned seeds[] = {0u, 1u, 2u, 3u, 42u, 123u, 9999u, 0xDEADBEEFu};
    double worst_all = 0.0;

    printf("== 五项硬指标：固定层结构 x 多种子 ==\n");
    struct { const char *tag; size_t parts[12]; size_t m; size_t k; int base; } cases[] = {
        {"30/70 n=1000 k=1000（题面场景，k==n 普查）", {300, 700}, 2, 1000, 0},
        {"30/70 n=10000 k=1000",                          {3000, 7000}, 2, 1000, 0},
        {"30/70 键值 1/2（第一层 key=1 占三成）",          {3000, 7000}, 2, 1000, 1},
        {"15/85 n=10000",                                 {1500, 8500}, 2, 1000, 0},
        {"20/30/50 n=10000",                              {2000, 3000, 5000}, 3, 1000, 0},
        {"10 层均分 n=10000", {1000,1000,1000,1000,1000,1000,1000,1000,1000,1000}, 10, 1000, 0},
        {"四层含三个单元素小层",                           {1, 1, 1, 9997}, 4, 1000, 0},
        {"极偏 100/9900",                                 {100, 9900}, 2, 1000, 0},
        {"单层 n=5000",                                   {5000}, 1, 1000, 0},
        {"k>n 有放回 n=100 -> k=1000",                     {30, 70}, 2, 1000, 0},
    };
    size_t ncases = sizeof(cases) / sizeof(cases[0]);
    for (size_t c = 0; c < ncases; c++) {
        size_t n = 0;
        for (size_t g = 0; g < cases[c].m; g++) n += cases[c].parts[g];
        int *keys = make_block_keys(cases[c].parts, cases[c].m, cases[c].base, &n);
        printf("\n-- %s (n=%zu m=%zu k=%zu) --\n", cases[c].tag, n, cases[c].m, cases[c].k);
        double w = 0.0;
        for (size_t s = 0; s < sizeof(seeds) / sizeof(seeds[0]); s++) {
            /* k>n 时有放回路径仍应恰好返回 k；其余情形 expect_k=k。 */
            double pp = audit_case(cases[c].tag, keys, n, cases[c].k,
                                   cases[c].k, seeds[s], 1 /*要求覆盖*/, 1.0 /*pp*/);
            if (pp > w) w = pp;
        }
        printf("   8 种子最大偏差 %.3f pp（线 1.000 pp）\n", w);
        if (w > worst_all) worst_all = w;
        free(keys);
    }

    /* 交错布局：层成员在数组中交替出现，哈希/层序不能依赖成块布局。 */
    printf("\n-- 交错布局 30/70 n=1000 --\n");
    {
        int keys[1000];
        for (size_t i = 0; i < 1000; i++) keys[i] = ((i % 10) < 3) ? 7 : 9;
        for (size_t s = 0; s < 4; s++)
            worst_all = fmax(worst_all, audit_case("interleaved", keys, 1000, 1000,
                                                    1000, seeds[s], 1, 1.0));
    }

    /* k < m：总数仍须恰为 k，值全部合法（不要求覆盖所有层）。 */
    printf("\n-- k<m（5 层抽 3）--\n");
    {
        size_t parts[5] = {100, 100, 100, 100, 600};
        size_t n = 0;
        int *keys = make_block_keys(parts, 5, 0, &n);
        int out[8];
        size_t got = p2_stratified_sample(keys, n, out, 3, 7);
        int ok = (got == 3);
        for (size_t i = 0; i < got; i++) if (out[i] < 0 || out[i] > 4) ok = 0;
        CHECK(ok, "k<m 返回 3 个且全部是合法层值");
        free(keys);
    }

    /* 边界与空输入。 */
    printf("\n-- 边界 --\n");
    {
        int keys[4] = {1, 2, 1, 2};
        int out[4];
        CHECK(p2_stratified_sample(NULL, 4, out, 2, 1) == 0, "keys=NULL 返回 0");
        CHECK(p2_stratified_sample(keys, 4, NULL, 2, 1) == 0, "out=NULL 返回 0");
        CHECK(p2_stratified_sample(keys, 0, out, 2, 1) == 0, "n=0 返回 0");
        CHECK(p2_stratified_sample(keys, 4, out, 0, 1) == 0, "k=0 返回 0");
        size_t g = p2_stratified_sample(keys, 4, out, 4, 1);
        int same = (g == 4 && out[0] == 1 && out[1] == 2 && out[2] == 1 && out[3] == 2);
        CHECK(same, "k==n 原样返回整份输入");
    }

    /* 性能：题面口径 k=1000，中位数 <= 220 us。 */
    printf("\n== 性能（k=1000，31 次中位数，预算 220 us）==\n");
    struct { const char *tag; size_t m; size_t n; int gate; } perf[] = {
        {"n=1000  2 层 30/70（题面）", 2, 1000, 1},
        {"n=10000 2 层 30/70",         2, 10000, 1},
        {"n=100000 2 层 30/70",        2, 100000, 0},
        {"n=100000 1000 层均分",       1000, 100000, 0},
    };
    for (size_t c = 0; c < sizeof(perf) / sizeof(perf[0]); c++) {
        size_t n = perf[c].n, m = perf[c].m;
        int *keys = (int *)malloc(n * sizeof(int));
        if (m == 2) {
            size_t first = n * 3 / 10;
            for (size_t i = 0; i < n; i++) keys[i] = (i < first) ? 0 : 1;
        } else {
            for (size_t i = 0; i < n; i++) keys[i] = (int)(i % m);
        }
        double med = time_call_us(keys, n, 1000, m);
        printf("  %-28s 中位 %8.1f us   %s\n", perf[c].tag, med,
               med <= 220.0 ? "达标" : (perf[c].gate ? "未达标!" : "记录(不判定)"));
        if (perf[c].gate) {
#if STRAT_SANITIZER_BUILD
            printf("  [SKIP] sanitizer 构建不判定 220us 计时阈值（正确性照常）\n");
#else
            CHECK(med <= 220.0, "题面两档耗时 <= 220us");
#endif
        }
        free(keys);
    }

    /* 随机压力：数千组随机层结构/布局/k/种子，逐条核不变量（ASan 下也跑）。 */
    printf("\n== 随机压力（3000 组）==\n");
    {
        int stress_fails = 0;
        for (int trial = 0; trial < 3000; trial++) {
            size_t m = 1 + stress_rnd() % 40;
            size_t parts[64];
            size_t n = 0;
            for (size_t g = 0; g < m; g++) { parts[g] = 1 + stress_rnd() % 200; n += parts[g]; }
            if (n > 20000) continue;
            /* 随机交错布局：按剩余人数加权选层，生成与 parts 同计数的 keys。 */
            int *keys = (int *)malloc(n * sizeof(int));
            size_t rem[64];
            memcpy(rem, parts, m * sizeof(size_t));
            for (size_t i = 0; i < n; i++) {
                size_t tot = 0;
                for (size_t g = 0; g < m; g++) tot += rem[g];
                size_t r = stress_rnd() % tot, g = 0;
                for (g = 0; g < m; g++) { if (r < rem[g]) break; r -= rem[g]; }
                keys[i] = (int)g;
                rem[g]--;
            }
            size_t k = 1 + stress_rnd() % (n < 3000 ? n : 3000);
            unsigned seed = stress_rnd();
            int *o1 = (int *)malloc(k * sizeof(int));
            int *o2 = (int *)malloc(k * sizeof(int));
            size_t g1 = p2_stratified_sample(keys, n, o1, k, seed);
            size_t g2 = p2_stratified_sample(keys, n, o2, k, seed);
            if (g1 != k || g2 != k || memcmp(o1, o2, k * sizeof(int)) != 0) {
                printf("  trial %d: 总数/确定性 g1=%zu g2=%zu k=%zu\n", trial, g1, g2, k);
                stress_fails++;
            }
            size_t cnt[64];
            memset(cnt, 0, m * sizeof(size_t));
            int bad = 0;
            for (size_t i = 0; i < g1; i++) {
                if (o1[i] < 0 || (size_t)o1[i] >= m) { bad = 1; break; }
                cnt[o1[i]]++;
            }
            if (bad) { printf("  trial %d: 非法层值\n", trial); stress_fails++; }
            /* k>=m 时必须全覆盖；偏差容差取 1/k 的 Hamilton 界 + 覆盖调拨余量，
             * 并与题面 1pp 线取严/放宽的合理组合（小 k 时整数粒度本身更大）。 */
            for (size_t g = 0; g < m; g++) {
                double dev = fabs((double)cnt[g] / (double)g1 - (double)parts[g] / (double)n);
                double tol = 0.01;
                double granular = (double)(m + 1) / (double)k;
                if (granular > tol) tol = granular + 1e-12;
                if (dev > tol + 1e-12) {
                    printf("  trial %d 层%zu dev=%.4f tol=%.4f (m=%zu k=%zu)\n",
                           trial, g, dev, tol, m, k);
                    stress_fails++;
                    break;
                }
                if (k >= m && cnt[g] == 0) {
                    printf("  trial %d: 层 %zu 未覆盖 (m=%zu k=%zu)\n", trial, g, m, k);
                    stress_fails++;
                    break;
                }
            }
            free(keys); free(o1); free(o2);
            if (stress_fails > 10) break;
        }
        CHECK(stress_fails == 0, "3000 组随机压力全部满足不变量");
        if (stress_fails) g_fail += stress_fails;
    }

    printf("\n========================================\n");
    printf("检查项 %d，失败 %d；固定用例最大层占比偏差 %.3f pp\n", g_checks, g_fail, worst_all);
    if (g_fail == 0) printf("全部通过（五项指标均在线内）\n");
    return g_fail ? 1 : 0;
}
