#ifndef PERF3_H
#define PERF3_H
#include <stddef.h>

/*
 * 最大标准分（max |z|）：max_i |a[i] - mean| / sd，sd 为样本标准差。
 * O(n) 两遍扫描，除入参外零堆分配。
 * n < 2 或 sd <= 0（全部相同的数）时返回 0.0。
 */
double p3_zscore_max(const double *a, size_t n);

/*
 * 批量版：k 条等长曲线，每条 n 个点，数据按行主序连续存放
 * （data[i*n + j] 为第 i 条曲线的第 j 个点），结果逐条写入 out（长度 k）。
 * 一次调用扫完整批，函数内部零堆分配。
 * 返回 0 表示正常；n < 2 时返回 -1 且 out 全部置 0。
 */
int p3_zscore_max_batch(const double *data, size_t k, size_t n, double *out);

#endif
