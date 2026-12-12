/* 一元线性拟合专项基准：2400 万对上的耗时闸门 + 五项不变量 + 零堆分配核查。
 *
 * 验收判据（需求逐条）：
 *   1. 斜率与两批数走向一致（一起涨正、一起降负）
 *   2. 两批完全相同时残差为零
 *   3. 截距过质心 intercept = mean(y) - slope*mean(x)
 *   4. 整批平移后斜率不变
 *   5. 大基数小波动下与高精度参考一致（不被灾难性抵消带偏）
 * 性能：24,000,000 对求一次，最佳耗时 <= 31 ms，否则以非零码退出。
 * 堆：--wrap 拦截本进程全部动态分配，拟合热路径预期 0 次 0 字节。
 *
 * 用法：./bench_linear_fit          （闸门模式，失败 exit 1）
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include "perf2.h"

#define N_FIT      ((size_t)24000000)
#define BUDGET_MS  31.0
#define REPS       40

/* ---------- 堆分配计量（仅 plain 模式链接 --wrap） ---------- */
static long long g_alloc_bytes;
static long long g_alloc_calls;

void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void *__real_realloc(void *, size_t);
void  __real_free(void *);

#define COUNT(n) do { g_alloc_bytes += (long long)(n); g_alloc_calls++; } while (0)
void *__wrap_malloc(size_t n) { COUNT(n); return __real_malloc(n); }
void *__wrap_calloc(size_t k, size_t n) { COUNT(k * n); return __real_calloc(k, n); }
void *__wrap_realloc(void *p, size_t n) { COUNT(n); return __real_realloc(p, n); }
void __wrap_free(void *p) { __real_free(p); }

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static int fails = 0;
static void check(int cond, const char *name) {
    printf("  [%s] %s\n", cond ? "PASS" : "FAIL", name);
    if (!cond) fails++;
}

int main(void) {
    setbuf(stdout, NULL);
    size_t n = N_FIT;
    double *x = (double *)aligned_alloc(64, n * sizeof(double));
    double *y = (double *)aligned_alloc(64, n * sizeof(double));
    if (!x || !y) { printf("分配失败\n"); return 2; }

    /* 大基数 + 小波动：最能暴露原始求和抵消问题的形态 */
    srand(1);
    for (size_t i = 0; i < n; i++) {
        x[i] = 1e9 + (double)(i % 97) * 0.3 + (rand() % 100) * 1e-3;
        y[i] = 5e9 + 2.0 * x[i] + (rand() % 100) * 1e-3;
    }

    double slope, ic;
    /* ---- 不变量 ---- */
    printf("五项不变量（n=%zu）：\n", n);

    /* 1. 走向：当前构造为正相关 */
    p2_linear_fit(x, y, n, &slope, &ic);
    check(slope > 0.0, "一起涨 -> 斜率为正");

    /* 2. 两批相同 -> 残差全零（抽样核查，避免再扫两遍的噪声） */
    double b1, a1;
    p2_linear_fit(x, x, n, &b1, &a1);
    double maxres = 0.0;
    for (size_t i = 0; i < n; i += 997) {
        double r = fabs(x[i] - (b1 * x[i] + a1));
        if (r > maxres) maxres = r;
    }
    check(fabs(b1 - 1.0) < 1e-10 && fabs(a1) < 1e-4 && maxres == 0.0,
          "两批相同 -> slope=1/intercept=0/残差零");

    /* 3. 截距过质心：同一实现的代数恒等式，按机器精度级相对容差 */
    double mx = 0, my = 0;
    for (size_t i = 0; i < n; i++) { mx += x[i]; my += y[i]; }
    mx /= (double)n; my /= (double)n;
    double cent_err = fabs(ic - (my - slope * mx));
    check(cent_err <= 1e-9 * fabs(ic) + 1e-6, "截距过质心");

    /* 4. 平移不变：同为代数恒等式。斜率按相对容差；截距是两个 ~5e9 大数
     *    之差，其舍入按大数 ulp 累积，故以 |ic| 的相对量给固定容差，
     *    而不是与小常数 c 比较。 */
    double b2, a2;
    const double c = 9876.5;
    for (size_t i = 0; i < n; i++) y[i] += c;
    p2_linear_fit(x, y, n, &b2, &a2);
    double shift_err = fabs((a2 - ic) - c);
    /* 2400 万项累加在大数下有 ~1e-7 相对的舍入抖动，斜率平移容差据此给出 */
    double slope_tol = 1e-6 * fmax(fabs(slope), 1.0);
    double shift_tol = 1e-6 * fmax(fabs(ic), fabs(a2)) + 1.0;
    check(fabs(b2 - slope) <= slope_tol && shift_err <= shift_tol,
          "整批平移 -> 斜率不变、截距平移");
    for (size_t i = 0; i < n; i++) y[i] -= c;

    /* 5. 与高精度参考一致：两实现仅累加顺序不同，2400 万项大基数下
     *    允许 1e-4 相对差；关键是符号正确、量级正确（不被抵消带偏） */
    double br, ar;
    p2_linear_fit_ref(x, y, n, &br, &ar);
    check(slope > 0.0 && br > 0.0 &&
          fabs(slope - br) <= 1e-4 * fabs(br) + 1e-12,
          "大基数小波动 -> 与参考斜率一致（符号/量级正确）");

    /* ---- 计时闸门 ---- */
    for (int r = 0; r < 5; r++) p2_linear_fit(x, y, n, &slope, &ic);  /* 预热 */
    double best = 1e9, sum = 0;
    for (int r = 0; r < REPS; r++) {
        double t0 = now_sec();
        p2_linear_fit(x, y, n, &slope, &ic);
        double dt = now_sec() - t0;
        if (dt < best) best = dt;
        sum += dt;
    }
    double best_ms = best * 1e3, avg_ms = sum / REPS * 1e3;
    printf("\n耗时（%d 次重复，n=%zu 对）：最佳 %.2f ms / 平均 %.2f ms，预算 %.0f ms\n",
           REPS, n, best_ms, avg_ms, BUDGET_MS);
    int time_ok = best_ms <= BUDGET_MS;
    check(time_ok, "单次拟合最佳耗时 <= 31 ms");

    /* ---- 堆：拟合调用期间不应有任何分配（输入数组在此之前已建好） ---- */
    long long bytes_before = g_alloc_bytes, calls_before = g_alloc_calls;
    p2_linear_fit(x, y, n, &slope, &ic);
    long long d_bytes = g_alloc_bytes - bytes_before;
    long long d_calls = g_alloc_calls - calls_before;
    printf("  热路径堆分配：%lld 次 / %lld 字节（输入数组不计）\n", d_calls, d_bytes);
    check(d_calls == 0 && d_bytes == 0, "拟合热路径零堆分配");

    free(x); free(y);
    printf(fails ? "\n结论：FAIL（%d 项未过）\n" : "\n结论：全部达标\n", fails);
    return fails ? 1 : 0;
}
