"""合成盲杯记录：杯子主表与 400 万条流式测温记录。

测温记录表刻意混入越界/掉线点与窗口外点，由下游管道负责清洗；
杯子主表的 acid_score 只在生成端用于构造真值，分析端必须从
清洗后的实测杯均温重新归区并核对。
"""
import numpy as np

from . import config as C


def _build_cups(rng):
    rows = []
    cup_id = 0

    def add(dataset, bean, plan, extra_acid=0.0):
        nonlocal cup_id
        for tier, counts in plan.items():
            for _ in range(counts[bean]):
                center = C.TIER_CENTER[tier]
                temp_mean = center + rng.normal(0.0, 1.4)
                temp_mean = float(np.clip(temp_mean, *C.TIER_BOUNDS[C.TIERS.index(tier)]))
                base = C.TIER_BASE[tier]
                effect = C.BLIND_DELTA if bean == "high" else 0.0
                score = base + effect + extra_acid + rng.normal(0.0, C.NOISE_SD)
                rows.append((
                    cup_id, dataset, bean, tier,
                    temp_mean, round(float(np.clip(score, 0.0, 10.0)), 4),
                ))
                cup_id += 1

    add("group1", "high", C.GROUP1_CUPS)
    add("group1", "low", C.GROUP1_CUPS)
    add("group2", "high", C.GROUP2_CUPS)
    add("group2", "low", C.GROUP2_CUPS)
    add("acid_batch", "high", C.ACID_CUPS, extra_acid=C.EXTRA_ACID_BATCH)
    add("acid_batch", "low", C.ACID_CUPS)

    # 独立控温试饮：平衡设计，热杯边缘温段追加补测
    for rep in range(C.CONTROL_REPEAT):
        for tier in C.TIERS:
            for bean in ("high", "low"):
                for _ in range(C.CONTROL_CELL):
                    center = C.TIER_CENTER[tier]
                    temp_mean = float(np.clip(center + rng.normal(0.0, 1.0),
                                              *C.TIER_BOUNDS[C.TIERS.index(tier)]))
                    effect = C.BLIND_DELTA if bean == "high" else 0.0
                    score = C.TIER_BASE[tier] + effect + rng.normal(0.0, C.NOISE_SD)
                    rows.append((
                        cup_id, "control", bean, tier,
                        temp_mean, round(float(np.clip(score, 0.0, 10.0)), 4),
                    ))
                    cup_id += 1
    hot_extra_half = C.CONTROL_HOT_EXTRA // 2
    for bean in ("high", "low"):
        for _ in range(hot_extra_half):
            temp_mean = float(np.clip(75.0 + rng.normal(0.0, 1.0), 70.0, 80.0))
            effect = C.BLIND_DELTA if bean == "high" else 0.0
            score = 6.5 + effect + rng.normal(0.0, C.NOISE_SD)
            rows.append((
                cup_id, "control", bean, "hot",
                temp_mean, round(float(np.clip(score, 0.0, 10.0)), 4),
            ))
            cup_id += 1

    dtype = np.dtype([
        ("cup_id", np.int64), ("dataset", "U10"), ("bean", "U4"),
        ("nominal_tier", "U4"), ("true_mean_temp", np.float64),
        ("acid_score", np.float64),
    ])
    cups = np.array(rows, dtype=dtype)
    return cups


def _build_readings(cups, rng):
    n_cups = cups.shape[0]
    target = C.TARGET_RECORDS
    n_per = target // n_cups
    remainder = target - n_per * n_cups
    counts = np.full(n_cups, n_per, dtype=np.int64)
    counts[:remainder] += 1  # 余量均摊到前几杯，总量精确 400 万
    total = int(counts.sum())

    cup_ids = np.repeat(cups["cup_id"], counts).astype(np.int64)
    means = np.repeat(cups["true_mean_temp"], counts)

    temps = means + rng.normal(0.0, 2.2, total)
    # 九成读数落在品鉴窗口内，一成在窗口外，比例与 WINDOW_MISS_RATE 对齐
    seconds = rng.uniform(C.VALID_WINDOW[0], C.VALID_WINDOW[1], total)
    out_window = rng.random(total) < C.WINDOW_MISS_RATE
    seconds[out_window] = rng.uniform(241.0, 300.0, out_window.sum())

    # 传感器掉线/越界：NaN 或物理上不可能的温度
    invalid = rng.random(total) < C.INVALID_RATE
    bad_kind = rng.random(invalid.sum())
    n_bad = invalid.sum()
    temps[invalid] = np.where(
        bad_kind < 0.5, np.nan,
        np.where(bad_kind < 0.75, rng.uniform(-50.0, 0.0, n_bad),
                 rng.uniform(120.0, 200.0, n_bad)),
    )

    dtype = np.dtype([
        ("cup_id", np.int64), ("second", np.float64),
        ("temp_c", np.float64),
    ])
    return _pack(cup_ids, seconds, temps, dtype)


def _pack(cup_ids, seconds, temps, dtype):
    out = np.empty(cup_ids.shape[0], dtype=dtype)
    out["cup_id"] = cup_ids
    out["second"] = seconds
    out["temp_c"] = temps
    return out


def synthesize(seed=C.RANDOM_SEED):
    rng = np.random.default_rng(seed)
    cups = _build_cups(rng)
    readings = _build_readings(cups, rng)
    return cups, readings
