"""冲煮复盘合成数据：壶结构、出杯温/入口温、上杯顺序与失温场景。

与盲杯主数据集相互独立：盲杯仍由 generate.py 生成（400 万条流式测温），
本模块构造带壶号（pot_id）的复盘场次，刻意埋入五类可考现象：

1. 同温区两壶的上杯顺序混杂（一壶全部先喝、一壶只剩迟到评委记录）；
2. 封存换序试饮（同一批评委换序对调）与一杯真降温干预；
3. 30 份已知失温样本：15 壶温不足 + 15 桌边放凉，生成端保留真值标签；
4. 一壶被冲淡，酸感带固定标定降幅，证据须可追回原壶；
5. 一壶真偏酸，用于检验“控制入口温区后的残差”才是复冲触发依据。

温度通道区分出杯温（pour_temp_c，壶温）与入口温（entry_temp_c，评委
入口时温度）；入口温 = 出杯温 − 冷却系数 × 端杯耗时，因此两类失温在
轨迹斜率上可拆。
"""
import numpy as np

from . import config as C

CUP_DTYPE = np.dtype([
    ("cup_id", np.int64),
    ("pot_id", "U8"),
    ("bean", "U4"),
    ("judge_id", "U6"),
    ("serve_order", np.int64),
    ("pour_temp_c", np.float64),
    ("entry_temp_c", np.float64),
    ("entry_tier", "U5"),
    ("hold_sec", np.float64),
    ("cool_per_sec", np.float64),
    ("acid_score", np.float64),
    ("case_label", "U24"),
])

TRACK_DTYPE = np.dtype([
    ("track_id", np.int64),
    ("pot_id", "U8"),
    ("second", np.int64),
    ("temp_c", np.float64),
])

# tier -> 温度中心，用于入口温落点
_CENTER = {"cold": 55.0, "mid": 65.0, "hot": 75.0}
# 每 1℃ 入口温对应的酸感梯度（与 TIER_BASE 跨区斜率一致：1.5 级 / 10℃）
_ACID_PER_C = 0.15
# 迟到/先喝带来的真实顺序效应（后喝者在失酸后显得更不酸）
_ORDER_EFFECT = 0.45


def _entry_tier(entry_temp):
    for tier, (lo, hi) in zip(C.TIERS, C.TIER_BOUNDS):
        if lo <= entry_temp < hi:
            return tier
    return "none"


def _acid(base_temp, entry_temp, bean, rng, pot_effect=0.0, order_effect=0.0):
    # 以 65℃ 为酸感锚点，沿实测入口温走温度梯度
    score = 5.0 + (entry_temp - base_temp) * _ACID_PER_C
    if bean == "high":
        score += C.BLIND_DELTA
    score += pot_effect + order_effect + rng.normal(0.0, C.NOISE_SD)
    return round(float(np.clip(score, 0.0, 10.0)), 4)


# 每壶：(壶号, 入口温区, 豆构成, 出杯温, 冷却系数, 壶效应, 顺序画像, 标签)
# 顺序画像：balanced=均衡；early=全部先喝；late=只剩迟到评委
def _pot_plan():
    return [
        ("P01", "cold", "both", 57.0, 0.020, 0.0, "balanced", "control"),
        ("P02", "cold", "both", 56.0, 0.022, 0.0, "balanced", "control"),
        ("P03", "mid", "both", 67.0, 0.020, 0.0, "balanced", "control"),
        ("P04", "mid", "both", 66.0, 0.024, 0.0, "balanced", "control"),
        ("P05", "hot", "both", 77.0, 0.020, 0.0, "balanced", "control"),
        ("P06", "hot", "both", 76.0, 0.022, 0.0, "balanced", "control"),
        # 同温区顺序混杂对（中温）：P07 全先喝，P08 只剩迟到评委
        ("P07", "mid", "both", 67.0, 0.020, 0.0, "early", "order_early"),
        ("P08", "mid", "both", 67.0, 0.020, 0.0, "late", "order_late"),
        # 同温区顺序混杂对（热杯）
        ("P09", "hot", "both", 77.0, 0.020, 0.0, "early", "order_early"),
        ("P10", "hot", "both", 77.0, 0.020, 0.0, "late", "order_late"),
        # 冲淡壶：酸感整体下移标定降幅
        ("P11", "mid", "both", 66.0, 0.020, -C.DILUTE_DROP_CALIB, "balanced", "diluted"),
        # 真偏酸壶（温度正常，残差偏酸 → 应触发复冲）
        ("P12", "hot", "both", 76.0, 0.020, C.EXTRA_ACID_BATCH, "balanced", "extra_acid"),
        # 壶温本来就不足（出杯温低、冷却正常）
        ("P13", "cold", "both", 66.0, 0.022, 0.0, "balanced", "brew_deficit_pot"),
        # 桌边放凉（出杯温正常、端杯久、冷却快）
        ("P14", "mid", "both", 67.0, C.COOL_FAST, 0.0, "balanced", "table_cool_pot"),
        # 混合失温壶：出杯温不足叠加快冷却，所有杯仍落在冷杯温区（单区）
        ("P15", "cold", "both", 60.0, C.COOL_FAST, 0.0, "balanced", "mixed_loss_pot"),
        ("P16", "hot", "both", 76.0, 0.020, 0.0, "balanced", "control"),
    ]


def _make_cups(rng):
    rows = []
    cup_id = 0
    plan = _pot_plan()
    judges = [f"J{i}" for i in range(1, 7)]
    panel = judges[: C.ORDER_JUDGES]

    def cup_quota(pot_id):
        # 溯源/复冲关键壶加倍杯量，收紧残差标准误，保证标定核对可复现
        return 24 if pot_id in ("P11", "P12") else 12

    def add(pot_id, bean, judge, order, pour, cool, hold, pot_effect,
            order_effect, label):
        nonlocal cup_id
        entry = pour - cool * hold
        entry = round(float(entry), 3)
        tier = _entry_tier(entry)
        score = _acid(65.0, entry, bean, rng, pot_effect, order_effect)
        rows.append((
            cup_id, pot_id, bean, judge, order,
            round(float(pour), 3), entry, tier,
            round(float(hold), 2), round(float(cool), 4), score, label,
        ))
        cup_id += 1

    for pot_id, tier_name, beans, pour0, cool0, pot_eff, order_profile, label in plan:
        cups_per_bean = cup_quota(pot_id)
        for bean in ("high", "low"):
            for _ in range(cups_per_bean):
                pour = pour0 + rng.normal(0.0, 0.8)
                if order_profile == "early":
                    judge = panel[rng.integers(0, C.ORDER_JUDGES)]
                    order, hold, order_effect = 1, rng.uniform(20, 40), 0.0
                elif order_profile == "late":
                    judge = panel[rng.integers(0, C.ORDER_JUDGES)]
                    order, hold = 4, rng.uniform(150, 200)
                    order_effect = -_ORDER_EFFECT
                else:
                    judge = judges[rng.integers(0, len(judges))]
                    order = int(rng.integers(1, 5))
                    hold = rng.uniform(30, 120)
                    order_effect = 0.0
                add(pot_id, bean, judge, order, pour, cool0, hold,
                    pot_eff, order_effect, label)

    heat_loss = _add_heat_loss(rng, add, cup_id)
    cup_id += len(heat_loss)
    sealed = _add_sealed_crossover(rng, add, cup_id)
    cup_id += len(sealed)
    intervention = _add_intervention(rng, add, cup_id)
    cup_id += len(intervention)

    cups = np.array(rows, dtype=CUP_DTYPE)
    return cups, sealed, intervention


def _add_heat_loss(rng, add, next_id):
    """30 份已知失温：15 壶温不足（出杯温低）+ 15 放凉（端杯久）。"""
    rows_meta = []
    n_each = C.HEAT_LOSS_SAMPLES // 2

    # 壶温不足：出杯温 64–68℃（低于 POUR_LOW=70），冷却正常、耗时短
    for i in range(n_each):
        pour = rng.uniform(64.0, 68.0)
        cool = rng.uniform(0.018, 0.028)
        hold = rng.uniform(30, 60)
        bean = "high" if i % 2 == 0 else "low"
        add("P13", bean, f"H{i+1:02d}", 1, pour, cool, hold,
            0.0, 0.0, "brew_deficit")
        rows_meta.append((next_id + i, "P13", "brew_deficit"))

    # 放凉：出杯温正常（>=72），端杯久、冷却快，入口温必须跌破冷杯下界
    base = n_each
    for i in range(n_each):
        pour = rng.uniform(72.0, 78.0)
        cool = rng.uniform(C.COOL_FAST, 0.085)
        hold = rng.uniform(230, 280)
        bean = "high" if i % 2 == 0 else "low"
        add("P14", bean, f"H{base+i+1:02d}", 4, pour, cool, hold,
            0.0, 0.0, "table_cool")
        rows_meta.append((next_id + base + i, "P14", "table_cool"))
    return rows_meta


def _add_sealed_crossover(rng, add, next_id):
    """封存换序试饮：3 名评委 × 2 序，对两豆各做一轮换序对。

    同一评委在两轮里上杯顺序对调；封存杯不带顺序效应，顺序效应只由
    上杯位置注入，复盘端用配对差值把顺序混杂与温区差异拆开。
    """
    meta = []
    cid = next_id
    panel = [f"J{i}" for i in range(1, C.ORDER_JUDGES + 1)]
    pair_specs = [("P07", "P08", "mid"), ("P09", "P10", "hot")]
    for pot_a, pot_b, tier_name in pair_specs:
        center = _CENTER[tier_name]
        for judge in panel:
            for bean in ("high", "low"):
                # 第一轮：A 先 B 后；第二轮：B 先 A 后
                for round_no, (first_pot, second_pot) in enumerate(
                        ((pot_a, pot_b), (pot_b, pot_a)), start=1):
                    for pos, pot_id in ((1, first_pot), (2, second_pot)):
                        pour = center + 2.0 + rng.normal(0.0, 0.6)
                        hold = 40.0 if pos == 1 else 160.0
                        order_effect = -_ORDER_EFFECT if pos == 2 else 0.0
                        add(pot_id, bean, judge, pos, pour, 0.02, hold,
                            0.0, order_effect, "sealed_crossover")
                        meta.append({
                            "cup_id": cid, "pair": (pot_a, pot_b),
                            "round": round_no, "judge": judge,
                            "bean": bean, "position": pos, "pot_id": pot_id,
                        })
                        cid += 1
    return meta


def _add_intervention(rng, add, next_id):
    """一杯真降温干预 + 同评委同豆对照杯，用于验证能否改正式曲线。"""
    meta = []
    cid = next_id
    judge = "J1"
    for bean in ("high", "low"):
        base_pour = 76.0
        # 对照：正常热杯入口
        add("P16", bean, judge, 1, base_pour, 0.02, 40.0,
            0.0, 0.0, "intervention_control")
        control_entry = base_pour - 0.02 * 40.0
        meta.append({"cup_id": cid, "kind": "control", "bean": bean,
                     "pot_id": "P16", "entry_temp": control_entry})
        cid += 1
        # 干预：额外静置使入口温下调 COOL_INTERVENTION_DELTA
        target_entry = control_entry - C.COOL_INTERVENTION_DELTA
        extra_hold = C.COOL_INTERVENTION_DELTA / 0.02
        add("P16", bean, judge, 1, base_pour, 0.02, 40.0 + extra_hold,
            0.0, 0.0, "cool_intervention")
        meta.append({"cup_id": cid, "kind": "intervention", "bean": bean,
                     "pot_id": "P16", "entry_temp": target_entry})
        cid += 1
    return meta


def _make_tracks(cups, rng):
    """120 段温度轨迹：每段 180 个采样点，壶号可回溯。"""
    pot_ids = sorted(set(cups["pot_id"]))
    pot_pour = {}
    for pid in pot_ids:
        sel = cups[cups["pot_id"] == pid]
        pot_pour[pid] = float(sel["pour_temp_c"].mean())

    n = C.TRACK_COUNT
    total = n * C.TRACK_SECONDS
    track_ids = np.repeat(np.arange(n, dtype=np.int64), C.TRACK_SECONDS)
    # 轨迹轮转分配到各壶，保证每壶都有多段
    track_pot = np.array([pot_ids[i % len(pot_ids)] for i in range(n)])
    pot_per_row = np.repeat(track_pot, C.TRACK_SECONDS)
    seconds = np.tile(np.arange(C.TRACK_SECONDS, dtype=np.int64), n)
    base = np.repeat(np.array([pot_pour[p] for p in track_pot]), C.TRACK_SECONDS)
    # 自然冷却 + 测量噪声，偶发一个 NaN 掉线点（由下游清洗）
    cool = np.where(np.isin(pot_per_row, ["P14", "P15"]), C.COOL_FAST, 0.02)
    temps = base - cool * seconds + rng.normal(0.0, 0.6, total)
    drop_idx = rng.choice(total, size=max(1, total // 200), replace=False)
    temps[drop_idx] = np.nan

    tracks = np.empty(total, dtype=TRACK_DTYPE)
    tracks["track_id"] = track_ids
    tracks["pot_id"] = pot_per_row
    tracks["second"] = seconds
    tracks["temp_c"] = np.round(temps, 3)
    return tracks, track_pot


def build_review_dataset(seed=C.RANDOM_SEED):
    rng = np.random.default_rng(seed + 17)
    cups, sealed, intervention = _make_cups(rng)
    tracks, track_pot = _make_tracks(cups, rng)
    truth = {
        "heat_loss": {
            "brew_deficit_pot": "P13",
            "table_cool_pot": "P14",
            "diluted_pot": "P11",
            "dilute_drop": C.DILUTE_DROP_CALIB,
            "extra_acid_pot": "P12",
            "order_pairs": [("P07", "P08"), ("P09", "P10")],
        },
        "sealed_crossover": sealed,
        "intervention": intervention,
        "track_pot": {int(i): p for i, p in enumerate(track_pot)},
    }
    return cups, tracks, truth
