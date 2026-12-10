#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <limits.h>
#include "perf2.h"

static int fails = 0;

static void ok(const char *what, int cond) {
    printf("  %-58s %s\n", what, cond ? "PASS" : "FAIL");
    if (!cond) fails++;
}

static double ref_chi(const int *o, const int *e, size_t k) {
    double s = 0;
    for (size_t i = 0; i < k; i++) {
        if (e[i] <= 0) continue;
        long double d = (long double)o[i] - (long double)e[i];
        s += (double)(d * d / (long double)e[i]);
    }
    return s;
}

int main(void) {
    setbuf(stdout, NULL);
    puts("== chi-square: 边界 ==");

    /* 1) O 与 E 逐桶相等 -> 精确 0 */
    int e30[10], o30[10];
    for (int i = 0; i < 10; i++) { e30[i] = 30; o30[i] = 30; }
    ok("O==E (10 桶 x 30) == +0.0", p2_chi_square(o30, e30, 10) == 0.0);
    ok("O==E 结果带正确号（不是 -0.0）",
       signbit(p2_chi_square(o30, e30, 10)) == 0);

    int k1o[1] = {7}, k1e[1] = {7};
    ok("O==E 单桶 == 0", p2_chi_square(k1o, k1e, 1) == 0.0);

    /* 2) E==0 的桶跳过，不是 inf/NaN */
    int zo[5] = {5, 0, 0, 7, 9}, ze[5] = {0, 0, 10, 0, 9};
    double z = p2_chi_square(zo, ze, 5);
    ok("E==0 的桶被跳过（有限值，非 inf）", isfinite(z));
    /* 只剩 i=2（O=0,E=10）与 i=4（O=9,E=9）两桶：10 + 0 */
    ok("E==0 的桶不贡献误差（等于只算 E>0 的两桶）", fabs(z - 10.0) < 1e-15);
    int allzero_e[3] = {1, 2, 3}, allzero[3] = {0, 0, 0};
    ok("全部 E==0 -> 0，不是 inf", p2_chi_square(allzero_e, allzero, 3) == 0.0);
    int nego[2] = {4, 2}, nege[2] = {-1, 0};
    ok("E<=0 全部跳过 -> 0", p2_chi_square(nego, nege, 2) == 0.0);

    /* 3) 结果非负（含一侧为负、极大计数） */
    int no1[4] = {0, 1, 0, 1}, ne1[4] = {10, 10, 10, 10};
    ok("O 小于 E 时结果非负", p2_chi_square(no1, ne1, 4) >= 0.0);
    int no2[4] = {10, 10, 10, 10}, ne2[4] = {0, 1, 0, 1};
    ok("O 大于 E 时结果非负", p2_chi_square(no2, ne2, 4) >= 0.0);
    int oov[1] = {INT_MAX}, eov[1] = {1};
    double ov = p2_chi_square(oov, eov, 1);
    ok("O=INT_MAX, E=1 不给负数（不整型溢出）", ov > 0 && isfinite(ov));
    int omin[1] = {INT_MIN}, emin[1] = {INT_MAX};
    double sm = p2_chi_square(omin, emin, 1);
    ok("O=INT_MIN, E=INT_MAX 不给负数", sm >= 0 && isfinite(sm));

    /* 4) 桶数 10..1000 时前三条都成立 */
    int sweep_bad[3] = {0, 0, 0};
    for (size_t k = 10; k <= 1000; k = k < 100 ? k + 1 : k * 10) {
        int *eo = (int *)malloc(k * sizeof(int));
        int *ee = (int *)malloc(k * sizeof(int));
        if (!eo || !ee) { puts("  alloc fail"); fails++; break; }
        for (size_t i = 0; i < k; i++) { eo[i] = (int)(i + 1); ee[i] = (int)(i + 1); }
        sweep_bad[0] |= p2_chi_square(eo, ee, k) != 0.0;
        for (size_t i = 0; i < k; i++) { eo[i] = (int)(i + 1); ee[i] = (i % 7 == 0) ? 0 : (int)(i + 1); }
        double r2 = p2_chi_square(eo, ee, k);
        sweep_bad[1] |= !(isfinite(r2) && fabs(r2 - ref_chi(eo, ee, k)) < 1e-12);
        for (size_t i = 0; i < k; i++) {
            eo[i] = (int)((i * 37) % 11);
            ee[i] = (int)((i * 53) % 17) - 3;
        }
        double r3 = p2_chi_square(eo, ee, k);
        sweep_bad[2] |= !(r3 >= 0.0 && isfinite(r3));
        free(eo); free(ee);
    }
    ok("k=10..100：O==E 全为 0", !sweep_bad[0]);
    ok("k=10..100：E=0 桶跳过且与参考一致", !sweep_bad[1]);
    ok("k=10..100：非负且有限", !sweep_bad[2]);
    ok("k=1000：O==E 为 0 / E=0 跳过 / 非负", !sweep_bad[0] && !sweep_bad[1] && !sweep_bad[2]);

    /* 参照实现：随机形状、正负混合，逐项与 long double 参考比对 */
    puts("== chi-square: 与参考实现比对 ==");
    unsigned s = 12345;
    int bad = 0;
    for (int t = 0; t < 200; t++) {
        size_t k = 1 + (size_t)(t * 7 % 400);
        int *o = (int *)malloc(k * sizeof(int));
        int *e = (int *)malloc(k * sizeof(int));
        if (!o || !e) { bad++; break; }
        for (size_t i = 0; i < k; i++) {
            s = s * 1103515245u + 12345u;
            o[i] = (int)(s % 2001) - 1000;
            s = s * 1103515245u + 12345u;
            e[i] = (int)(s % 2001) - 1000;
        }
        double got = p2_chi_square(o, e, k);
        double want = ref_chi(o, e, k);
        double tol = 1e-12 * (1.0 + fabs(want));
        if (!(isfinite(got) && fabs(got - want) <= tol)) {
            bad++;
            printf("  mismatch k=%zu got=%.17g want=%.17g\n", k, got, want);
        }
        free(o); free(e);
    }
    ok("200 组随机形状与 long double 参考一致", bad == 0);

    /* k=0 的退化输入 */
    int dummy = 0;
    ok("k==0 返回 0", p2_chi_square(&dummy, &dummy, 0) == 0.0);

    printf("\n%s (%d 项失败)\n", fails ? "FAILED" : "ALL PASS", fails);
    return fails ? 1 : 0;
}
