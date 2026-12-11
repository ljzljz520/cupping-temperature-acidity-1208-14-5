"""温区-酸感交互对照的固定标定常量。"""

TIERS = ("cold", "mid", "hot")
TIER_CN = {"cold": "冷杯", "mid": "中温杯", "hot": "热杯"}

# 温区由实测杯均温落点决定，单位摄氏度
TIER_BOUNDS = ((50.0, 60.0), (60.0, 70.0), (70.0, 80.0))
TIER_CENTER = {"cold": 55.0, "mid": 65.0, "hot": 75.0}

# 盲样标定的温度基线酸感（两种豆共用）与豆间固定差值（高酸豆 - 低酸豆）
TIER_BASE = {"cold": 3.5, "mid": 5.0, "hot": 6.5}
BLIND_DELTA = 0.60       # 每一档温区内部的盲杯标定差值
CALIB_TOL = 0.10         # 重核对时允许的最大偏差（分）
NOISE_SD = 0.30          # 酸感评分噪声

# 真偏酸批次相对盲杯标定的额外豆效应，及检出阈值
EXTRA_ACID_BATCH = 0.50
DETECT_MIN = 0.30       # 超出该增幅即判为偏酸批次

# 盲杯记录：每档两组的杯数（组1：高酸豆占冷杯，低酸豆占热杯）
GROUP1_CUPS = {
    "cold": {"high": 270, "low": 90},
    "mid": {"high": 180, "low": 180},
    "hot": {"high": 150, "low": 330},
}

# 组2：热杯缺高酸豆观测，仅冷/中温段构成共同可测温段；
# 高酸豆进一步压向冷杯、低酸豆压向中温杯，使共同温段总表也翻面
GROUP2_CUPS = {
    "cold": {"high": 380, "low": 80},
    "mid": {"high": 70, "low": 260},
    "hot": {"high": 0, "low": 90},
}

# 真偏酸批次（沿用组1的温区构成，便于同构成对照）
ACID_CUPS = {
    "cold": {"high": 270, "low": 90},
    "mid": {"high": 180, "low": 180},
    "hot": {"high": 150, "low": 330},
}

# 独立控温试饮：每格 60 杯，另对边缘缺样温段（热杯）安排补测
CONTROL_CELL = 60
CONTROL_REPEAT = 2
CONTROL_HOT_EXTRA = 120

# 400 万条测温记录的规模参数（实际由 TARGET_RECORDS 精确封顶）
TARGET_RECORDS = 4_000_000
INVALID_RATE = 0.025          # 传感器越界/掉线记录比例
WINDOW_MISS_RATE = 0.10       # 有效杯中落在品鉴窗口外的比例
VALID_WINDOW = (60.0, 240.0)  # 入杯后秒数

RANDOM_SEED = 20261211
