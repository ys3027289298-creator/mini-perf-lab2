#include "perf3.h"
#include <math.h>

/*
 * 关闭 FMA 收缩：参考实现里 (a[i]-m) 与自身相乘是两次独立运算，
 * 收缩成 fma 会改变末位，无法保证逐项结果差不超过最后一位（1 ULP）。
 * Clang 认标准 pragma；GCC 不认它，改由 Makefile 的 -ffp-contract=off 关闭。
 */
#if defined(__clang__)
#pragma STDC FP_CONTRACT OFF
#endif

double p3_zscore_max(const double *a, size_t n) {
    if (n < 2) return 0.0;

    /* 第一遍：均值，求和顺序与参考实现逐项累加完全一致 */
    double s = 0.0;
    for (size_t i = 0; i < n; i++) s += a[i];
    double m = s / (double)n;

    /*
     * 第二遍：离均差平方和 + 最大绝对离均差，同一次遍历完成。
     * 平方先存进 d2 再累加，保证乘法不被收缩，运算顺序对齐参考公式。
     */
    double ss = 0.0;
    double max_abs = 0.0;
    for (size_t i = 0; i < n; i++) {
        double d = a[i] - m;
        double d2 = d * d;
        ss += d2;
        double ad = fabs(d);
        if (ad > max_abs) max_abs = ad;
    }

    /* 样本方差/标准差，与 p2_variance 的 n-1 口径一致 */
    double sd = sqrt(ss / (double)(n - 1));
    if (sd <= 0.0) return 0.0;          /* 全部相同的数：标准分定义为 0 */

    /* 只做一次除法，结果与逐项算 |a[i]-m|/sd 再取最大逐位相同 */
    return max_abs / sd;
}

int p3_zscore_max_batch(const double *data, size_t k, size_t n, double *out) {
    if (n < 2) {
        for (size_t i = 0; i < k; i++) out[i] = 0.0;
        return -1;
    }
    for (size_t row = 0; row < k; row++) {
        const double *a = data + row * n;

        double s = 0.0;
        for (size_t j = 0; j < n; j++) s += a[j];
        double m = s / (double)n;

        double ss = 0.0;
        double max_abs = 0.0;
        for (size_t j = 0; j < n; j++) {
            double d = a[j] - m;
            double d2 = d * d;
            ss += d2;
            double ad = fabs(d);
            if (ad > max_abs) max_abs = ad;
        }

        double sd = sqrt(ss / (double)(n - 1));
        out[row] = (sd <= 0.0) ? 0.0 : max_abs / sd;
    }
    return 0;
}
