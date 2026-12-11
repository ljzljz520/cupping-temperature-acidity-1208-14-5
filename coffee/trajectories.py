"""四核并行的多轨温度轨迹归约与点击定位。

120 段轨迹按 track_id 切成四片，ProcessPoolExecutor 四个 worker 同时把
逐秒采样点归约成每段的汇总轨迹（均值/最小/最大/有效点数），主进程只合并
小段结果。点击定位走原始采样点的分块索引，保证 P95 延迟预算。
"""
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import cpu_count

import numpy as np

from . import config as C

_SECONDS = C.TRACK_SECONDS
_SHARED = {}


def _init(tracks):
    _SHARED["tracks"] = tracks


def _reduce_chunk(track_ids):
    tracks = _SHARED["tracks"]
    out = []
    for tid in track_ids:
        seg = tracks[tracks["track_id"] == tid]
        valid = seg[~np.isnan(seg["temp_c"])]
        if valid.shape[0] == 0:
            continue
        pot_id = str(seg["pot_id"][0])
        # 按秒归约（每秒一个采样点，缺失秒用 NaN 留空，不外推）
        by_sec = np.full(_SECONDS, np.nan)
        for row in valid:
            by_sec[int(row["second"])] = row["temp_c"]
        out.append({
            "track_id": int(tid),
            "pot_id": pot_id,
            "mean": round(float(np.nanmean(by_sec)), 3),
            "min": round(float(np.nanmin(by_sec)), 3),
            "max": round(float(np.nanmax(by_sec)), 3),
            "valid_points": int(valid.shape[0]),
            "series": [None if np.isnan(v) else round(float(v), 2)
                       for v in by_sec],
        })
    return out


def aggregate_tracks(tracks, workers=C.TRACK_WORKERS):
    workers = min(workers, cpu_count())
    ids = sorted(set(int(t) for t in tracks["track_id"].tolist()))
    chunks = [ids[i::workers] for i in range(workers)]
    chunks = [c for c in chunks if c]
    if len(chunks) <= 1 or workers == 1:
        _init(tracks)
        parts = [_reduce_chunk(c) for c in chunks]
    else:
        with ProcessPoolExecutor(
                max_workers=len(chunks),
                initializer=_init, initargs=(tracks,)) as pool:
            parts = list(pool.map(_reduce_chunk, chunks))
    summary = [row for part in parts for row in part]
    summary.sort(key=lambda r: r["track_id"])
    return summary


def build_locate_index(tracks):
    """点击定位索引：track_id -> 原始采样点在数组中的行号区间。

    轨迹按 track_id 连续生成，用每段起止行号做 O(1) 定位，再在小段内按
    秒取最近采样点；前端计时的就是这条路径。
    """
    order = np.argsort(tracks["track_id"], kind="stable")
    sorted_ids = tracks["track_id"][order]
    boundaries = {}
    unique_ids = np.unique(sorted_ids)
    starts = np.searchsorted(sorted_ids, unique_ids, side="left")
    ends = np.searchsorted(sorted_ids, unique_ids, side="right")
    for tid, s, e in zip(unique_ids, starts, ends):
        boundaries[int(tid)] = (int(order[s]), int(order[e - 1]) + 1)
    return {
        "order": order,
        "boundaries": boundaries,
    }


def locate_raw_point(tracks, index, track_id, second):
    """把一次点击（轨迹段 + 秒）定位到原始采样点行，返回原始读数。"""
    lo, hi = index["boundaries"][int(track_id)]
    order = index["order"][lo:hi]
    seg = tracks[order]
    # 段内按秒找最近点（段长固定 180，向量化一次比较）
    diffs = np.abs(seg["second"].astype(np.int64) - int(second))
    local = int(np.argmin(diffs))
    row = seg[local]
    return {
        "row_index": int(order[local]),
        "track_id": int(row["track_id"]),
        "pot_id": str(row["pot_id"]),
        "second": int(row["second"]),
        "temp_c": None if np.isnan(row["temp_c"]) else round(float(row["temp_c"]), 3),
    }


def click_p95_latency_ms(tracks, index, clicks):
    """对一组点击实测定位延迟，返回 P95（毫秒）与每次延迟。"""
    import time
    times = []
    for track_id, second in clicks:
        t0 = time.perf_counter()
        locate_raw_point(tracks, index, track_id, second)
        times.append((time.perf_counter() - t0) * 1000.0)
    p95 = float(np.percentile(times, 95))
    return {"p95_ms": round(p95, 3), "budget_ms": C.CLICK_P95_BUDGET_MS,
            "within_budget": p95 <= C.CLICK_P95_BUDGET_MS,
            "samples": len(times)}
