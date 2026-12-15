"""无需密钥的固定流程。保留输入快照，支持离线重算。"""

import argparse
import json
from pathlib import Path

import pandas as pd

import tools


def replay(folder):
    meta = json.loads((folder / "report.json").read_text(encoding="utf8"))
    frame = pd.read_csv(folder / "prices.csv", index_col="date", parse_dates=True)
    assert (
        len(frame) == meta["days"] + 1
        and frame.index.is_unique
        and frame.index.is_monotonic_increasing
    )
    assert (
        str(frame.index[0].date()) == meta["start"]
        and str(frame.index[-1].date()) == meta["end"]
    )
    assert list(frame) == [row["code"] for row in meta["comparison"]]
    for row in meta["comparison"]:
        if row != dict(code=row["code"], **tools.stats(frame[row["code"]])):
            raise ValueError("快照与报告不符")
    return meta


def live(names, folder):
    codes = []
    labels = {}
    for name in names:
        hit = tools.search_stock(name)
        print(f"[search_stock] {name} → {hit['matches']}")
        if hit["count"] != 1:
            raise ValueError("匹配不唯一或未找到，请改用六位代码")
        item = hit["matches"][0]
        codes.append(item["code"])
        labels[item["code"]] = item["name"]
    print("[compare_stocks] 检查交易日期与价格，计算60日指标")
    folder.mkdir(exist_ok=True)
    report = tools.compare_stocks(codes, 60, _save=folder / "prices.csv")
    report["labels"] = labels
    folder.mkdir(exist_ok=True)

    (folder / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
    )
    return report


def show(report):
    print(report["source"], report["start"], "至", report["end"])
    print("股票         5日      20日     60日    年化波动  最大回撤")
    for r in report["comparison"]:
        values = [
            r[k]
            for k in (
                "return_5d_pct",
                "return_20d_pct",
                "return_60d_pct",
                "annualized_vol_pct",
                "max_drawdown_pct",
            )
        ]
        print(
            report["labels"][r["code"]].ljust(5, "　")
            + " ".join(f"{v:7.2f}%" for v in values)
        )
    print("仅描述历史表现。波动与回撤按60日计算。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="*")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    print("离线复核" if args.replay else "实时取数 · 固定流程 · 未调用大模型")
    try:
        show(
            replay(Path("sample"))
            if args.replay
            else live(args.names or ["茅台", "五粮液"], Path("latest"))
        )
    except Exception as e:
        raise SystemExit(f"未生成对比：{type(e).__name__} {e}")
