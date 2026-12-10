/* 堆占用探针：在独立进程里分配 n 个 double 的输入并调用 p2_median
 * （混合内核：大规模走直方图顶桶，堆上至多一块 <=n 的桶缓冲；
 * 重度聚集时回退一块 n 的工作副本），用 getrusage 峰值 RSS 对照
 * 输入字节数给出总量口径倍数。每种形态单独进程运行，避免 ru_maxrss
 * 跨用例累加。用法：./build/plain/heap_probe [n] [mod|equal] */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include "perf2.h"

int main(int argc, char **argv) {
    size_t n = (argc > 1) ? (size_t)strtoull(argv[1], NULL, 10) : 10000000;
    int equal = (argc > 2 && strcmp(argv[2], "equal") == 0);

    double *a = (double *)malloc(n * sizeof(double));
    if (!a) { perror("malloc"); return 1; }
    for (size_t i = 0; i < n; i++)
        a[i] = equal ? 42.5 : (double)((i * 37) % 1000); /* 触页 */

    double m = p2_median(a, n);

    struct rusage ru;
    getrusage(RUSAGE_SELF, &ru);
    double input_bytes = (double)n * sizeof(double);
    double rss_bytes = (double)ru.ru_maxrss * 1024.0; /* Linux ru_maxrss 单位 KiB */
    printf("HEAP_PROBE kind=%s n=%zu input_bytes=%.0f median=%.1f maxrss_kb=%ld "
           "rss_over_input=%.3f\n",
           equal ? "all-equal" : "mod1000", n, input_bytes, m,
           ru.ru_maxrss, rss_bytes / input_bytes);
    free(a);
    return 0;
}
