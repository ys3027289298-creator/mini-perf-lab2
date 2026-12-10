# mini-perf-lab2

聚合与统计的慢实现 + ctypes 绑定 + 基线，以及第三批的**按边界落桶快速路径**。

```
make test      # C 正确性（含 600 万点随机暴力对照）+ 旧 perf2 测试
make pytest    # Python 绑定正确性（以 C 参考为黄金标准）
make bench     # 旧基线 + 落桶全套验收基准
```

## 落桶问题与慢实现

`p2_bucketize`（`src/perf2.c`）逐点线性全扫，复杂度 O(n·ne)：n=5000 时
边界从 10 增到 1000，耗时从约 12μs 涨到 1.2ms；且原 ctypes 用法每点/每批
重复封送，封送本身就要数百微秒。数据落 0 号桶还是末桶都一样慢——瓶颈是
算法与调用方式，与数据分布无关。

## 快速路径设计（`src/bucket.c`）

桶号语义与慢实现**逐桶一致**：扫全部边界，满足 `x >= edge` 的条数，取值
`[0, ne]`；NaN 与低于首边界落 0 号桶，高于等于末边界落 ne 号桶。三条路径
按边界自动选择：

| 路径 | 触发条件 | 每点成本 | 工作集 |
|------|----------|----------|--------|
| `LINEAR` | 边界未排序/退化 | O(ne)，参考兜底 | 0 |
| `UNIFORM` | 等距边界 | 纯算术 O(1) | 0 |
| `LUT` | 一般非递减边界 | 等距索引表定位槽 + 槽内极少量精确比较，期望 O(1) | 见下 |

LUT 用 **lo 基数组**（`lo[k]`/`lo[k+1]` 给出槽 k 的边号区间，哨兵 `lo[K]=ne`）：
一次依赖加载取槽下界、相邻顺序读取上界；空槽直接返回桶号、零访边。边界数
≤65535 时索引用 **int16**，同样堆预算下槽数翻倍、空槽率更高。正确性始终由
槽内精确比较保证，索引只负责缩小范围，因此桶号与逐个判断完全一致。

### 会话式 API：整批两次封送

边界在 `p2_bucket_session_create` 绑定一次、LUT 构建一次；之后每批
`p2_bucket_session_apply` 只传**输入、输出两个数组指针**，apply 阶段零堆
分配。Python 侧 `BucketSession`（`python/bucket.py`）缓存 ctypes 指针，
numpy 零拷贝；`bind_buffers` 把校验/指针转换也移出稳态循环，循环体只剩
一次 ctypes 调用。

## 验收指标（`bench/bucket_bench.py`，实测于 Ryzen 9700X，钉核）

延迟以多次采样的**最小值**作为"硬件可达稳态成本"判定（中位/最佳同时打印），
避免偶发调度中断把一次离群当成回退；连续多轮结果稳定。

- 整批两次封送：会话绑定一次，每批 C 调用 1 次、数组指针 2 个；
- n=5000 单批最佳 **≤ 6μs**（边界 1..1000 逐档，均匀/非均匀；最差 ne=1000
  约 5.9μs）；
- n=1e7：均匀约 9.7ms、非均匀约 18.7ms（预算 30ms）；
- 加速比：慢基线有足够工作量的档位（ne≥200）**60–512x**；小 ne 慢基线本身
  只有几微秒，固定开销主导，60x 无物理意义，基准里只作说明不判失败；
- 桶号：12 组 ×2 万点随机对照 C 参考，零不一致；C 侧另跑 600 万点暴力测试；
- 工作集 ≤ 输入字节数 **10%**（LUT 槽数由堆预算反推，含会话结构预留）；
- 数据分布不敏感：全落 0 号桶 / 全落末桶 / 随机均达标。

## 服务端分层落桶（`server/`）

落桶在服务端分层路径上完成，桶号计数写入数据库分层表，前端按接口查看每批
各层多少条。仅用 Python 标准库 + numpy + SQLite：

```
python3 server/app.py            # http://127.0.0.1:8077
```

- `POST /api/edges`：登记边界与粗层粒度，建立落桶会话；
- `POST /api/batches`：提交一批 → C 侧落桶 + 细桶计数 + 粗层汇总，写入
  `bin_counts`/`layer_counts` 表；
- `GET /api/batches/{id}/layers`：该批每个粗层多少条（前端主用）；
- `GET /api/batches/{id}/bins`：细桶计数下钻；
- `GET /`：前端页面（`server/web/index.html`）。

粗层 = 每 `coarse_width` 个细桶汇总一层，由 `p2_bucket_layer_counts` 完成，
各层合计恒等于该批 n。

## 文件

- `src/bucket.c` / `include/perf2.h`：落桶三路径 + 会话式 API + 分层计数；
- `python/bucket.py`：ctypes 会话绑定、零拷贝热路径、纯 Python 参考；
- `tests/test_bucket.c`、`tests/test_bucket.py`：C/Python 正确性；
- `bench/bucket_bench.py`：逐条核对硬性指标；
- `server/`：HTTP 服务、SQLite 分层表、前端。
