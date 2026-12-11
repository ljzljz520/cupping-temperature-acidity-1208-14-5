"""两核机器上的性能基准：对比单线程/双线程并校验 1.6 秒预算。

说明：本负载是流式测温的布尔掩码 + bincount 归约，属于内存带宽受限
任务，NumPy 逐元素 ufunc 虽释放 GIL，但双线程不会超过单线程的
内存通道吞吐；两条路径都保留，实测均远低于预算。
"""
import statistics
import time

from coffee import generate
from coffee.pipeline import run_pipeline
from coffee.render import render

BUDGET_SEC = 1.6
RUNS = 7


def main():
    cups, readings = generate.synthesize()
    assert readings.shape[0] == 4_000_000

    results = {}
    for workers in (2, 1):
        elapsed = []
        for _ in range(RUNS):
            t0 = time.perf_counter()
            artifacts = run_pipeline(cups, readings, workers=workers)
            render(artifacts, "/tmp/bench_coffee.html")
            elapsed.append(time.perf_counter() - t0)
        results[workers] = (min(elapsed), statistics.median(elapsed))

    print(f"records={readings.shape[0]:,}  runs={RUNS}  budget={BUDGET_SEC}s")
    for w, (mn, md) in results.items():
        print(f"workers={w}: min={mn*1000:7.1f}ms  median={md*1000:7.1f}ms  "
              f"headroom={BUDGET_SEC/mn:5.1f}x")
    assert results[2][0] < BUDGET_SEC, "双核路径超出 1.6 秒预算"
    print("PASS: 两核筛完 400 万条到出图全程 < 1.6s")


if __name__ == "__main__":
    main()
