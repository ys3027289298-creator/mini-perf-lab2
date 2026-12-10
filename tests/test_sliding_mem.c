/* p2_sliding_mean 的堆行为核查：链接 -Wl,--wrap=malloc,--wrap=free。
 *
 * 题目约束："额外内存不超过一份输入"。快路径内核本身不申请堆：
 *   - 输入 a 与输出 out 由调用方提供（out 最多 n-w+1 个 double，<= 一份输入）；
 *   - 内核状态只有一个滑动和 double（O(1)），不需要环形缓冲
 *     （离开/进入的值都能从输入数组按索引直接取到）。
 * 本测试在调用前后统计 malloc/free 次数与存活块数，要求调用期间
 * 分配 0 次、存活块峰值不增加、返回后无泄漏。
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include "perf2.h"

void *__real_malloc(size_t);
void __real_free(void *);

static size_t g_allocs = 0;
static size_t g_frees = 0;
static size_t g_live = 0;
static size_t g_live_max = 0;

void *__wrap_malloc(size_t sz) {
    void *p = __real_malloc(sz);
    if (p) { g_allocs++; g_live++; if (g_live > g_live_max) g_live_max = g_live; }
    return p;
}
void __wrap_free(void *p) {
    if (p) { g_frees++; g_live--; __real_free(p); }
}

int main(void) {
    setbuf(stdout, NULL);
    int fails = 0;
    size_t ns[] = {1, 2, 32, 5000, 100000};
    size_t ws[] = {1, 8, 32, 1024};

    for (unsigned ni = 0; ni < sizeof(ns) / sizeof(ns[0]); ni++) {
        size_t n = ns[ni];
        double *a = (double *)malloc(n * sizeof(double));
        double *out = (double *)malloc(n * sizeof(double)); /* 按最大可能 m 分配 */
        if (!a || !out) { printf("OOM\n"); return 2; }
        for (size_t i = 0; i < n; i++) a[i] = (double)((i * 37) % 1000);

        for (unsigned wi = 0; wi < sizeof(ws) / sizeof(ws[0]); wi++) {
            size_t w = ws[wi];
            if (w > n) continue;
            size_t live_before = g_live;
            g_allocs = g_frees = 0;
            g_live_max = g_live;

            p2_sliding_mean(a, n, w, out);

            if (g_allocs != 0) {
                printf("FAIL n=%zu w=%zu: 内核期间 malloc %zu 次（应为 0）\n", n, w, g_allocs);
                fails++;
            }
            if (g_frees != 0) {
                printf("FAIL n=%zu w=%zu: 内核期间 free %zu 次（应为 0）\n", n, w, g_frees);
                fails++;
            }
            if (g_live != live_before) {
                printf("FAIL n=%zu w=%zu: 存活块从 %zu 变为 %zu\n", n, w, live_before, g_live);
                fails++;
            }
            /* 结果抽查：首项与末项等于直接窗口均值 */
            double s0 = 0; for (size_t j = 0; j < w; j++) s0 += a[j];
            size_t m = n - w + 1;
            double se = 0; for (size_t j = 0; j < w; j++) se += a[n - w + j];
            if (out[0] != s0 / (double)w || out[m - 1] != se / (double)w) {
                printf("FAIL n=%zu w=%zu: 端点结果错误 %.17g/%.17g\n", n, w, out[0], out[m-1]);
                fails++;
            }
        }
        free(a); free(out);
    }

    if (fails) { printf("test_sliding_mem: %d 项失败\n", fails); return 1; }
    printf("test_sliding_mem: 通过（p2_sliding_mean 零堆分配，额外状态 O(1)）\n");
    return 0;
}
