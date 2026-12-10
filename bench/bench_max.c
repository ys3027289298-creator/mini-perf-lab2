/* 最大值专项基准：旧实现（整份拷贝 + qsort）对照新实现（线性扫描）。
 *
 * 验收判据：
 *   1. 结果与逐个比较完全一致；全部相同时返回那个值；空数组返回 0
 *   2. 5000 个求一次 ≤ 3µs
 *   3. 一千万个 ≤ 5ms
 *   4. 加速比 ≥ 300x
 *   5. 堆占用 ≤ 输入的一成（新实现预期为 0）
 *
 * 堆计量：--wrap=malloc/calloc/realloc 拦截本进程内全部动态分配，
 * perf2.o 静态链入，所以库内部的 malloc 同样被计数。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "perf2.h"

/* ---------- 堆分配计量 ---------- */
static long long g_alloc_total;   /* 累计申请字节 */
static long long  g_alloc_calls;

void *__real_malloc(size_t);
void *__real_calloc(size_t, size_t);
void  __real_free(void *);
void *__real_realloc(void *, size_t);

#define COUNT_ALLOC(n) do { \
    g_alloc_total += (long long)(n); g_alloc_calls++; } while (0)

void *__wrap_malloc(size_t n) { COUNT_ALLOC(n); return __real_malloc(n); }
void *__wrap_calloc(size_t k, size_t n) { COUNT_ALLOC(k * n); return __real_calloc(k, n); }
void *__wrap_realloc(void *p, size_t n) { COUNT_ALLOC(n); return __real_realloc(p, n); }
void __wrap_free(void *p) { __real_free(p); }

/* ---------- 计时 ---------- */
static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static int cmp_double(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

/* 重复 reps 次，返回中位数与最小值（微秒） */
static void bench(void (*fn)(void *arg), void *arg, int reps,
                  double *median_us, double *min_us) {
    double *t = (double *)malloc((size_t)reps * sizeof(double));
    for (int r = 0; r < reps; r++) {
        double t0 = now_sec();
        fn(arg);
        t[r] = (now_sec() - t0) * 1e6;
    }
    qsort(t, (size_t)reps, sizeof(double), cmp_double);
    *min_us = t[0];
    *median_us = t[reps / 2];
    free(t);
}

/* ---------- 三个实现 ---------- */
static int cmp_i(const void *a, const void *b) {
    int x = *(const int *)a, y = *(const int *)b;
    return (x > y) - (x < y);
}

/* 旧实现：整份拷贝 + 全排序 */
static long max_old(const int *a, size_t n) {
    if (!n) return 0;
    int *c = (int *)malloc(n * sizeof(int));
    if (!c) return 0;
    memcpy(c, a, n * sizeof(int));
    qsort(c, n, sizeof(int), cmp_i);
    long r = c[n - 1];
    free(c);
    return r;
}

/* 参照：逐个比较（判据要求新实现与此完全一致） */
static long max_ref(const int *a, size_t n) {
    if (!n) return 0;
    long m = a[0];
    for (size_t i = 1; i < n; i++)
        if ((long)a[i] > m) m = a[i];
    return m;
}

struct call { const int *a; size_t n; long out; };
static void call_old(void *p) { struct call *c = p; c->out = max_old(c->a, c->n); }
static void call_new(void *p) { struct call *c = p; c->out = p2_max_int(c->a, c->n); }

/* ---------- 数据生成 ---------- */
static int *gen(size_t n, unsigned seed) {
    int *a = (int *)malloc(n * sizeof(int));
    unsigned s = seed;
    for (size_t i = 0; i < n; i++) {
        s = s * 1103515245u + 12345u;
        a[i] = (int)(s >> 1) % 1000000 - 500000;   /* 含负数 */
    }
    return a;
}

static long long heap_delta(void (*fn)(void *), struct call *c) {
    long long before = g_alloc_total;
    fn(c);
    return g_alloc_total - before;
}

int main(void) {
    setbuf(stdout, NULL);

    /* ---------- 正确性小档 ---------- */
    int fails = 0;
    int sample[10] = {3, 1, 4, 1, 5, 9, 2, 6, 5, 3};
    struct call cs = {sample, 10, 0};
    if (p2_max_int(sample, 10) != max_ref(sample, 10)) { printf("FAIL 随机样例\n"); fails++; }
    int equal[8] = {7, 7, 7, 7, 7, 7, 7, 7};
    if (p2_max_int(equal, 8) != 7) { printf("FAIL 全相同应返回 7\n"); fails++; }
    int neg[5] = {-5, -1, -9, -2, -100};
    if (p2_max_int(neg, 5) != -1) { printf("FAIL 负数集应返回 -1\n"); fails++; }
    if (p2_max_int(NULL, 0) != 0) { printf("FAIL 空数组应返回 0\n"); fails++; }
    int extremes[3] = {-2147483647 - 1, 2147483647, 0};
    if (p2_max_int(extremes, 3) != 2147483647L) { printf("FAIL INT_MAX 边界\n"); fails++; }
    (void)cs;
    if (fails == 0) printf("正确性：随机/全相同/负数/空/边界 全部通过\n\n");

    static const size_t scales[] = {5000, 50000, 500000, 5000000, 10000000};
    static const int    reps[]   = {1000,  200,   50,     10,      10};

    printf("%10s %12s %12s %9s %14s %14s %s\n",
           "n", "old_med(us)", "new_med(us)", "speedup", "heap_old", "heap_new", "correct");
    int all_pass = 1;
    for (size_t k = 0; k < sizeof(scales) / sizeof(scales[0]); k++) {
        size_t n = scales[k];
        int *a = gen(n, 42u + (unsigned)k);
        struct call c = {a, n, 0};

        long r_ref = max_ref(a, n);
        long r_old = max_old(a, n);
        long r_new = p2_max_int(a, n);
        int ok = (r_ref == r_old && r_old == r_new);

        double old_med, old_min, new_med, new_min;
        bench(call_old, &c, reps[k], &old_med, &old_min);
        bench(call_new, &c, reps[k], &new_med, &new_min);

        long long h_old = heap_delta(call_old, &c);
        long long h_new = heap_delta(call_new, &c);
        double ratio_old = (double)h_old / (double)(n * sizeof(int));
        double ratio_new = (double)h_new / (double)(n * sizeof(int));

        double speed = old_med / new_med;
        /* 时间预算：5k 档 3µs、1e7 档 5ms，中间档线性插值 */
        double budget_us = 3.0 + (double)(n - 5000) / (10000000.0 - 5000.0) * (5000.0 - 3.0);

        printf("%10zu %12.2f %12.3f %8.1fx %7lldB(%4.0f%%) %7lldB(%4.0f%%) %s\n",
               n, old_med, new_med, speed,
               h_old, ratio_old * 100.0, h_new, ratio_new * 100.0,
               ok ? "OK" : "FAIL");
        printf("           min: old=%.2fus new=%.3fus | 预算 %.2fus -> %s | "
               "堆<=10%% -> %s | 加速>=300x -> %s\n",
               old_min, new_min, budget_us,
               new_med <= budget_us ? "PASS" : "FAIL",
               ratio_new <= 0.10 ? "PASS" : "FAIL",
               speed >= 300.0 ? "PASS" : "FAIL");

        if (!ok || new_med > budget_us || ratio_new > 0.10 || speed < 300.0)
            all_pass = 0;
        free(a);
    }

    printf("\n总结：%s\n", all_pass ? "全部判据通过" : "存在未达标项（见上表 FAIL）");
    return all_pass ? 0 : 1;
}
