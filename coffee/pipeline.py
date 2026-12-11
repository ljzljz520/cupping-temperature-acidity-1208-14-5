"""测温记录清洗、实测归区与盲杯差值统计。

并行策略：400 万条记录放入共享内存，两个 fork 出来的进程各处理
一半切片，只回传按杯聚合的微小求和向量，主进程合并后再做统计。
"""
import math
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import cpu_count

import numpy as np

from . import config as C

# 线程共享的只读视图（NumPy 逐元素 ufunc 释放 GIL，两核可真正并行）
_SHARED = {}

PHYSICAL_RANGE = (0.0, 100.0)


def _filter_chunk(sl):
    readings = _SHARED["readings"]
    n_cups = _SHARED["n_cups"]
    sub = readings[sl]
    temp = sub["temp_c"]
    ok = (
        ~np.isnan(temp)
        & (temp >= PHYSICAL_RANGE[0])
        & (temp <= PHYSICAL_RANGE[1])
        & (sub["second"] >= C.VALID_WINDOW[0])
        & (sub["second"] <= C.VALID_WINDOW[1])
    )
    ids = sub["cup_id"][ok]
    sums = np.bincount(ids, weights=temp[ok], minlength=n_cups)
    counts = np.bincount(ids, minlength=n_cups)
    return sums, counts


def _worker_init(readings, n_cups):
    _SHARED["readings"] = readings
    _SHARED["n_cups"] = n_cups


def clean_and_measure(cups, readings, workers=None):
    """清洗测温流并按实测杯均温重新归区，返回增强后的杯子表与清洗计数。

    两核线程各处理一半切片：布尔掩码、比较与 bincount 均由 NumPy
    在 C 层执行并释放 GIL，全程不复制测温数组。
    """
    workers = workers or min(2, cpu_count())
    n = readings.shape[0]
    halves = [slice(0, n // 2), slice(n // 2, n)]
    _worker_init(readings, cups.shape[0])

    if workers >= 2:
        with ThreadPoolExecutor(max_workers=2) as pool:
            partials = list(pool.map(_filter_chunk, halves))
    else:
        partials = [_filter_chunk(sl) for sl in halves]

    sums = sum(p[0] for p in partials)
    counts = sum(p[1] for p in partials)

    valid_cup = counts > 0
    measured = np.full(cups.shape[0], np.nan)
    measured[valid_cup] = sums[valid_cup] / counts[valid_cup]

    out = cups.copy()
    tier_idx = np.full(out.shape[0], -1, dtype=np.int64)
    for i, (lo, hi) in enumerate(C.TIER_BOUNDS):
        tier_idx[(measured >= lo) & (measured < hi)] = i
    measured_tier = np.array(["none"] * out.shape[0], dtype="U5")
    for i, name in enumerate(C.TIERS):
        measured_tier[tier_idx == i] = name

    rep_dtype = np.dtype([
        ("cup_id", np.int64), ("dataset", "U10"), ("bean", "U4"),
        ("nominal_tier", "U4"), ("measured_tier", "U5"),
        ("measured_temp", np.float64), ("acid_score", np.float64),
    ])
    report = np.empty(out.shape[0], dtype=rep_dtype)
    report["cup_id"] = out["cup_id"]
    report["dataset"] = out["dataset"]
    report["bean"] = out["bean"]
    report["nominal_tier"] = out["nominal_tier"]
    report["measured_tier"] = measured_tier
    report["measured_temp"] = measured
    report["acid_score"] = out["acid_score"]

    clean_info = {
        "total_records": int(n),
        "kept_records": int(counts.sum()),
        "dropped_records": int(n - counts.sum()),
        "cups_with_no_valid_reading": int((~valid_cup).sum()),
    }
    return report, clean_info


def _cell_stats(report, dataset, tier, bean):
    mask = (
        (report["dataset"] == dataset)
        & (report["measured_tier"] == tier)
        & (report["bean"] == bean)
    )
    scores = report["acid_score"][mask]
    n = scores.shape[0]
    if n == 0:
        return {"n": 0, "mean": None, "se": None, "temp_mean": None}
    mean = float(scores.mean())
    se = float(scores.std(ddof=1) / math.sqrt(n)) if n > 1 else None
    temp_mean = float(report["measured_temp"][mask].mean())
    return {"n": n, "mean": mean, "se": se, "temp_mean": temp_mean}


def _common_support(report, dataset):
    support = []
    missing = []
    for tier in C.TIERS:
        has_h = _cell_stats(report, dataset, tier, "high")["n"] > 0
        has_l = _cell_stats(report, dataset, tier, "low")["n"] > 0
        if has_h and has_l:
            support.append(tier)
        else:
            missing.append(tier)
    return support, missing


def analyze_dataset(report, dataset):
    support, missing = _common_support(report, dataset)
    cells = {}
    for tier in C.TIERS:
        cells[tier] = {
            bean: _cell_stats(report, dataset, tier, bean)
            for bean in ("high", "low")
        }

    tier_deltas = {}
    for tier in support:
        h, l = cells[tier]["high"], cells[tier]["low"]
        tier_deltas[tier] = {
            "delta": h["mean"] - l["mean"],
            "se": math.sqrt(h["se"] ** 2 + l["se"] ** 2),
            "n_high": h["n"], "n_low": l["n"],
        }

    # 只在共同可测温段上做总表对照，缺样温段不参与、不外推
    def raw_common_mean(bean):
        vals, ns = [], []
        for tier in support:
            c = cells[tier][bean]
            vals.append(c["mean"] * c["n"])
            ns.append(c["n"])
        return sum(vals) / sum(ns)

    raw_h, raw_l = raw_common_mean("high"), raw_common_mean("low")
    raw_delta = raw_h - raw_l

    # 按同样温区构成做直接标准化（池化杯数作权重）
    weights = {}
    w_sum = 0
    for tier in support:
        w = cells[tier]["high"]["n"] + cells[tier]["low"]["n"]
        weights[tier] = w
        w_sum += w
    weights = {t: w / w_sum for t, w in weights.items()}

    def standardized_mean(bean):
        return sum(weights[t] * cells[t][bean]["mean"] for t in support)

    std_h, std_l = standardized_mean("high"), standardized_mean("low")
    std_delta = std_h - std_l
    std_se = math.sqrt(
        sum(weights[t] ** 2 * tier_deltas[t]["se"] ** 2 for t in support)
    )

    # Kitagawa 分解（组内权重，跨温区各自归一）：
    #   raw Δ = Σ wh·μ_h − Σ wl·μ_l
    #         = Σ(wh−wl)·(μ_h+μ_l)/2          结构（温区占比）项
    #         + Σ(wh+wl)/2·(μ_h−μ_l)          区内酸感项
    # 两项之和逐分等于不分组总均值差。
    n_h_total = sum(cells[t]["high"]["n"] for t in support)
    n_l_total = sum(cells[t]["low"]["n"] for t in support)
    mean_h_overall = sum(
        cells[t]["high"]["mean"] * cells[t]["high"]["n"] for t in support
    ) / n_h_total
    mean_l_overall = sum(
        cells[t]["low"]["mean"] * cells[t]["low"]["n"] for t in support
    ) / n_l_total
    decomposition = []
    between_total = 0.0
    within_total = 0.0
    for tier in support:
        nh, nl = cells[tier]["high"]["n"], cells[tier]["low"]["n"]
        wh = nh / n_h_total
        wl = nl / n_l_total
        mu_h, mu_l = cells[tier]["high"]["mean"], cells[tier]["low"]["mean"]
        between = (wh - wl) * (mu_h + mu_l) / 2.0
        within = ((wh + wl) / 2.0) * (mu_h - mu_l)
        between_total += between
        within_total += within
        decomposition.append({
            "tier": tier,
            "share_high": wh, "share_low": wl,
            "between": between, "within": within,
        })

    # 数值上验证分解恒等式
    assert abs((between_total + within_total) - (mean_h_overall - mean_l_overall)) < 1e-9

    return {
        "dataset": dataset,
        "support": support,
        "missing": missing,
        "cells": cells,
        "tier_deltas": tier_deltas,
        "raw": {"mean_high": raw_h, "mean_low": raw_l, "delta": raw_delta},
        "standardized": {
            "mean_high": std_h, "mean_low": std_l,
            "delta": std_delta, "se": std_se, "weights": weights,
        },
        "decomposition": decomposition,
        "between_total": between_total,
        "within_total": within_total,
        "flip": raw_delta * std_delta < 0,
    }


def analyze_control(report):
    """独立控温试饮：平衡格内差值 + 热杯边缘补测。"""
    out = {"tiers": {}, "hot_extra": None}
    for tier in C.TIERS:
        h = _cell_stats(report, "control", tier, "high")
        l = _cell_stats(report, "control", tier, "low")
        out["tiers"][tier] = {
            "n_high": h["n"], "n_low": l["n"],
            "delta": h["mean"] - l["mean"],
            "se": math.sqrt(h["se"] ** 2 + l["se"] ** 2),
            "mean_high": h["mean"], "mean_low": l["mean"],
            "temp_high": h["temp_mean"], "temp_low": l["temp_mean"],
        }
    # 热杯补测段单独汇总（控制试饮中的热杯总量已含追加杯）
    out["hot_extra"] = {
        "extra_cups_per_bean": C.CONTROL_HOT_EXTRA // 2,
        "note": "对组2缺样的热杯温段做独立补测",
    }
    return out


def calibration_check(results):
    """盲杯记录每档与标准化差值必须卡在盲样标定值 ±0.1 内。

    偏酸批次刻意带有额外豆效应，不参与盲样核对，改由
    detect_acid_batch 单独检验。
    """
    checks = []
    for res in results:
        if res["dataset"] == "acid_batch":
            continue
        for tier, d in res["tier_deltas"].items():
            err = d["delta"] - C.BLIND_DELTA
            checks.append({
                "dataset": res["dataset"], "scope": f"tier:{tier}",
                "estimate": d["delta"], "error": err,
                "pass": abs(err) <= C.CALIB_TOL,
            })
        err = res["standardized"]["delta"] - C.BLIND_DELTA
        checks.append({
            "dataset": res["dataset"], "scope": "standardized",
            "estimate": res["standardized"]["delta"], "error": err,
            "pass": abs(err) <= C.CALIB_TOL,
        })
    return checks


def detect_acid_batch(acid_result):
    lift = acid_result["standardized"]["delta"] - C.BLIND_DELTA
    return {
        "lift": lift,
        "detected": lift >= C.DETECT_MIN,
        "threshold": C.DETECT_MIN,
        "delta_observed": acid_result["standardized"]["delta"],
    }


def run_pipeline(cups, readings, workers=None):
    report, clean_info = clean_and_measure(cups, readings, workers)
    datasets = ["group1", "group2", "acid_batch"]
    results = [analyze_dataset(report, ds) for ds in datasets]
    checks = calibration_check(results)
    if not all(c["pass"] for c in checks):
        failed = [c for c in checks if not c["pass"]]
        raise AssertionError(f"盲样标定核对失败: {failed}")
    control = analyze_control(report)
    detection = detect_acid_batch(next(r for r in results if r["dataset"] == "acid_batch"))
    return {
        "clean": clean_info,
        "results": results,
        "control": control,
        "checks": checks,
        "detection": detection,
        "report": report,
    }
