"""命令行入口：合成数据 → 双核清洗归区 → 标定核对 → 交互出图。"""
import argparse
import json
import os
import time

from . import generate
from .pipeline import run_pipeline
from .render import render
from .review import run_review


def main():
    ap = argparse.ArgumentParser(description="杯温×酸感交互对照图")
    ap.add_argument("--out", default="output/cup_temp_acidity.html")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--bench", action="store_true",
                    help="只计时筛算到出图的总耗时并输出 JSON")
    ap.add_argument("--no-review", action="store_true",
                    help="跳过冲煮复盘单与多轨轨迹（仅出盲杯对照）")
    ap.add_argument("--save-records", default=None,
                    help="可选：把清洗汇总另存为 JSON")
    args = ap.parse_args()

    cups, readings = generate.synthesize()
    n_records = readings.shape[0]

    t0 = time.perf_counter()
    artifacts = run_pipeline(cups, readings, workers=args.workers)
    if not args.no_review:
        review_art = run_review(workers=4)
        artifacts["review"] = review_art["review"]
        artifacts["track_summary"] = review_art["track_summary"]
        artifacts["click_latency"] = review_art["click_latency"]
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    render(artifacts, args.out)
    elapsed = time.perf_counter() - t0

    summary = {
        "records": n_records,
        "cups": cups.shape[0],
        "elapsed_sec": round(elapsed, 4),
        "clean": artifacts["clean"],
        "datasets": [
            {
                "dataset": r["dataset"],
                "support": r["support"],
                "missing": r["missing"],
                "raw_delta": round(r["raw"]["delta"], 4),
                "std_delta": round(r["standardized"]["delta"], 4),
                "flip": r["flip"],
                "between": round(r["between_total"], 4),
                "within": round(r["within_total"], 4),
            }
            for r in artifacts["results"]
        ],
        "detection": artifacts["detection"],
        "all_checks_pass": all(c["pass"] for c in artifacts["checks"]),
        "html": args.out,
    }
    if not args.no_review:
        summary["review"] = {
            "pots": len(artifacts["review"]["pots"]),
            "rebrews": [r["pot_id"] for r in artifacts["review"]["rebrews"]],
            "diluted_pot": artifacts["review"]["diluted"]["pot_id"],
            "diluted_drop": artifacts["review"]["diluted"]["estimated_drop"],
            "heat_loss_all_correct":
                artifacts["review"]["heat_confusion"]["all_correct"],
            "click_p95_ms": artifacts["click_latency"]["p95_ms"],
        }
    if args.save_records:
        with open(args.save_records, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.bench:
        print(f"FILTER_TO_RENDER_SECONDS={elapsed:.4f}")


if __name__ == "__main__":
    main()
