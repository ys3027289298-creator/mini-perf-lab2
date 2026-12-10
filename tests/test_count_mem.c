/* p2_count_eq / p2_count_batches 的堆行为核查：链接 -Wl,--wrap=malloc,--wrap=free。
 *
 * 任务卡观测：采样下堆占用始终约一成（计数内核不需要计数表/哈希表，
 * 只有一次顺序扫描）。快路径内核本身零堆分配：输入由调用方提供，
 * 除循环变量与 AVX 向量状态外没有任何动态内存。
 * 本测试在调用前后统计 malloc/free 次数与存活块数，要求调用期间
 * 分配 0 次、free 0 次、存活块数不变。
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include "perf2.h"

void *__real_malloc(size_t);
void __real_free(void *);

static size_t g_allocs = 0;
static size_t g_frees = 0;
static size_t g_live = 0;

void *__wrap_malloc(size_t sz) {
    void *p = __real_malloc(sz);
    if (p) { g_allocs++; g_live++; }
    return p;
}
void __wrap_free(void *p) {
    if (p) { g_frees++; g_live--; __real_free(p); }
}

int main(void) {
    setbuf(stdout, NULL);
    int fails = 0;

    /* 预热：让 CPU 特性派发等一次性初始化在计数窗口外完成。 */
    int warm[16] = {1, 2, 3};
    p2_count_eq(warm, 16, 3);

    size_t ns[] = {1, 8, 32, 5000, 100000, 1000000};
    for (unsigned ni = 0; ni < sizeof(ns) / sizeof(ns[0]); ni++) {
        size_t n = ns[ni];
        int *a = (int *)malloc(n * sizeof(int));
        if (!a) { printf("OOM\n"); return 2; }
        for (size_t i = 0; i < n; i++) a[i] = (int)((i * 37) % 1000);

        g_allocs = g_frees = 0;
        size_t live_before = g_live;

        size_t c = p2_count_eq(a, n, 3);

        if (g_allocs != 0) {
            printf("FAIL count_eq n=%zu: 内核期间 malloc %zu 次（应为 0）\n", n, g_allocs);
            fails++;
        }
        if (g_frees != 0) {
            printf("FAIL count_eq n=%zu: 内核期间 free %zu 次（应为 0）\n", n, g_frees);
            fails++;
        }
        if (g_live != live_before) {
            printf("FAIL count_eq n=%zu: 存活块 %zu -> %zu\n", n, live_before, g_live);
            fails++;
        }
        size_t want = 0;
        for (size_t i = 0; i < n; i++) if (a[i] == 3) want++;
        if (c != want) {
            printf("FAIL count_eq n=%zu: 结果 %zu != 暴力 %zu\n", n, c, want);
            fails++;
        }
        free(a);
    }

    /* 批次内核：B=100 段，偏移/目标/输出均由调用方提供 */
    enum { B = 100 };
    size_t per = 5000;
    int *data = (int *)malloc(B * per * sizeof(int));
    size_t *off = (size_t *)malloc((B + 1) * sizeof(size_t));
    int *targets = (int *)malloc(B * sizeof(int));
    size_t *counts = (size_t *)malloc(B * sizeof(size_t));
    if (!data || !off || !targets || !counts) { printf("OOM\n"); return 2; }
    off[0] = 0;
    for (size_t b = 0; b < B; b++) {
        for (size_t i = 0; i < per; i++)
            data[b * per + i] = (int)((i * 37 + b * 131) % 1000);
        off[b + 1] = (b + 1) * per;
        targets[b] = (int)((b * 7 + 3) % 1000);
    }

    g_allocs = g_frees = 0;
    size_t live_before = g_live;
    p2_count_batches(data, off, targets, B, counts);
    if (g_allocs != 0 || g_frees != 0 || g_live != live_before) {
        printf("FAIL count_batches: alloc=%zu free=%zu live %zu->%zu（应全 0/不变）\n",
               g_allocs, g_frees, live_before, g_live);
        fails++;
    }
    for (size_t b = 0; b < B; b++) {
        size_t want = 0;
        int v = targets[b];
        for (size_t i = 0; i < per; i++)
            if (data[b * per + i] == v) want++;
        if (counts[b] != want) {
            printf("FAIL count_batches b=%zu: %zu != %zu\n", b, counts[b], want);
            fails++;
            break;
        }
    }

    free(data); free(off); free(targets); free(counts);

    if (fails) { printf("test_count_mem: %d 项失败\n", fails); return 1; }
    printf("test_count_mem: 通过（count_eq / count_batches 调用期间 0 次堆分配，"
           "无泄漏，结果与暴力参照一致）\n");
    return 0;
}
