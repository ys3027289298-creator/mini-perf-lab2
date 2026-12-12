/* p2_linear_fit 正确性专项测试。
 *
 * 五条验收不变量（与需求逐条对应）：
 *   1. 斜率与两批数走向一致：一起涨 -> 正，一起降 -> 负
 *   2. 两批完全相同时残差为零（slope=1, intercept=0，逐点残差=0）
 *   3. 截距落在质心：intercept = mean(y) - slope*mean(x)
 *   4. 整批平移后斜率不变（y 整体加常数，slope 不动、intercept 同步平移）
 *   5. 大基数小波动下数值仍正确（对照 p2_linear_fit_ref，不能被抵消带偏）
 * 另含边界：n=0/1、n 不被 4 整除（tail）、常数列（Sxx=0）。
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "perf2.h"

static int fails = 0;

static void check(int cond, const char *name) {
    printf("  [%s] %s\n", cond ? "PASS" : "FAIL", name);
    if (!cond) fails++;
}

int main(void) {
    setbuf(stdout, NULL);

    /* 1. 走向一致：一起涨斜率为正 */
    {
        size_t n = 1000;
        double *x = malloc(n * sizeof(double));
        double *y = malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) { x[i] = (double)i + sin(i); y[i] = 3.0 * i + cos(i); }
        double b, a;
        p2_linear_fit(x, y, n, &b, &a);
        check(b > 0.0, "一起涨 -> 斜率为正");
        /* 一起降：y 反向，斜率为负 */
        for (size_t i = 0; i < n; i++) y[i] = -2.0 * x[i] + 10.0;
        p2_linear_fit(x, y, n, &b, &a);
        check(b < 0.0, "一起降 -> 斜率为负");
        free(x); free(y);
    }

    /* 2. 两批完全相同：slope=1 intercept=0，逐点残差为零 */
    {
        size_t n = 777;   /* 刻意不被 4 整除，覆盖 tail */
        double *x = malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) x[i] = 1e6 + (double)(i * 13 % 997) * 0.5;
        double b, a;
        p2_linear_fit(x, x, n, &b, &a);
        double maxres = 0.0;
        for (size_t i = 0; i < n; i++) {
            double r = fabs(x[i] - (b * x[i] + a));
            if (r > maxres) maxres = r;
        }
        check(fabs(b - 1.0) < 1e-12 && fabs(a) < 1e-6 && maxres == 0.0,
              "两批相同 -> slope=1/intercept=0/残差全零");
        free(x);
    }

    /* 3. 截距过质心 */
    {
        size_t n = 4096;
        double *x = malloc(n * sizeof(double));
        double *y = malloc(n * sizeof(double));
        srand(7);
        for (size_t i = 0; i < n; i++) { x[i] = (rand() % 1000) * 0.01; y[i] = 5.0 * x[i] + 3.0 + (rand() % 100) * 0.01; }
        double b, a, mx = 0, my = 0;
        p2_linear_fit(x, y, n, &b, &a);
        for (size_t i = 0; i < n; i++) { mx += x[i]; my += y[i]; }
        mx /= n; my /= n;
        check(fabs(a - (my - b * mx)) < 1e-9, "截距 = mean(y) - slope*mean(x)");
        free(x); free(y);
    }

    /* 4. 整批平移 y：斜率不变，截距恰好平移同一常数 */
    {
        size_t n = 5000;
        double *x = malloc(n * sizeof(double));
        double *y = malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) { x[i] = (double)(i % 127); y[i] = 1.5 * x[i] + 2.0; }
        double b1, a1, b2, a2;
        p2_linear_fit(x, y, n, &b1, &a1);
        double c = 12345.5;
        for (size_t i = 0; i < n; i++) y[i] += c;
        p2_linear_fit(x, y, n, &b2, &a2);
        p2_linear_fit(x, y, n, &b2, &a2);
        check(fabs(b1 - b2) <= 1e-6 * fmax(fabs(b1), 1.0) &&
              fabs((a2 - a1) - c) <= 1e-6 * fmax(fabs(a1), fabs(a2)) + 1e-7,
              "整批平移 -> 斜率不变、截距平移同一常数");
        free(x); free(y);
    }

    /* 5. 大基数小波动：与高精度参考一致，斜率符号/量级不被抵消带偏 */
    {
        size_t n = 1000003;   /* 质数，不被 4 整除 */
        double *x = malloc(n * sizeof(double));
        double *y = malloc(n * sizeof(double));
        srand(11);
        for (size_t i = 0; i < n; i++) {
            x[i] = 1e9 + (double)(i % 97) * 0.3 + (rand() % 100) * 1e-3;
            y[i] = 5e9 + 2.0 * x[i] + (rand() % 100) * 1e-3;
        }
        double b, a, br, ar;
        p2_linear_fit(x, y, n, &b, &a);
        p2_linear_fit_ref(x, y, n, &br, &ar);
        check(b > 0.0 && fabs(b - br) <= 1e-6 * fabs(br) + 1e-12,
              "大基数小波动 -> 斜率为正且与参考一致");
        check(fabs(a - ar) <= 1e-6 * fabs(ar) + 1.0, "大基数小波动 -> 截距与参考一致");
        free(x); free(y);
    }

    /* 边界：n=0 / n=1 / 常数列 */
    {
        double b, a;
        double one[1] = {42.0};
        p2_linear_fit(one, one, 0, &b, &a);
        check(b == 0.0 && a == 0.0, "n=0 -> 0,0 不崩溃");
        p2_linear_fit(one, one, 1, &b, &a);
        check(b == 0.0 && fabs(a - 42.0) < 1e-9, "n=1 -> slope=0, intercept=y");
        size_t n = 100;
        double *cx = malloc(n * sizeof(double));
        double *cy = malloc(n * sizeof(double));
        for (size_t i = 0; i < n; i++) { cx[i] = 7.0; cy[i] = (double)i; }
        p2_linear_fit(cx, cy, n, &b, &a);
        check(b == 0.0, "常数列 Sxx=0 -> slope=0 不除零");
        free(cx); free(cy);
    }

    printf(fails ? "\n%d 项 FAIL\n" : "\n全部通过\n", fails);
    return fails ? 1 : 0;
}
