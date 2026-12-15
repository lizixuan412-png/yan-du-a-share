from pathlib import Path
from math import ceil, floor
import pandas as pd
from tools import stats


def chart(frame, path):
    data = (frame / frame.iloc[0] - 1) * 100
    lo = floor(data.min().min() / 5) * 5
    hi = max(lo + 5, ceil(data.max().max() / 5) * 5)

    def y(v):
        return 340 - 250 * (v - lo) / (hi - lo)

    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 395" style="background:white;font:14px sans-serif" fill="#243953">',
        '<text x="64" y="32" font-size="21">累计涨跌幅 · 前复权</text>',
    ]
    for i in range(6):
        v = lo + (hi - lo) * i / 5
        parts.append(
            f'<path d="M65 {y(v)}H865" stroke="#dae2e8"/><text x="8" y="{y(v) + 4}">{v:g}%</text>'
        )
        date = frame.index[round(i * (len(frame) - 1) / 5)]
        parts.append(
            f'<text x="{65 + i * 160}" y="373" text-anchor="middle">{date:%Y-%m-%d}</text>'
        )
    for i, c in enumerate(data):
        color = [
            "#007364",
            "#b74612",
            "#593fb1",
            "#0958ab",
            "#ad2169",
            "#426422",
            "#765435",
            "#545959",
        ][i]
        pts = " ".join(
            f"{65 + 800 * j / (len(data) - 1):.2f},{y(v):.2f}"
            for j, v in enumerate(data[c])
        )
        parts.append(
            f'<polyline points="{pts}" stroke="{color}" stroke-width="2.5" fill="none"/><text fill="{color}" x="{65 + i * 100}" y="63">{c}</text>'
        )
    path.write_text("".join(parts) + "</svg>", encoding="utf8")


def render(folder, question, answer, events, model):
    lines = [
        "# " + question,
        model + " · 模型解读，请以工具数据为准",
        answer,
        "## 本地核算",
    ]
    for e in events:
        if "snapshot" not in e:
            continue
        path = folder / e["snapshot"]
        frame = pd.read_csv(path, index_col="date", parse_dates=True)
        r = e["result"]
        if (
            len(frame) != r["days"] + 1
            or not frame.index.is_unique
            or not frame.index.is_monotonic_increasing
        ):
            raise ValueError("日期校验失败")
        rows = [
            "| 代码 | 窗口涨跌幅 | 年化波动 | 最大回撤 | 峰值 → 谷值 |\n|---|---:|---:|---:|---|"
        ]
        for item in r["comparison"]:
            code = item["code"]
            if {"code": code, **stats(frame[code])} != item:
                raise ValueError("复算不一致")
            ret = item[f"return_{r['days']}d_pct"]
            rows.append(
                f"| {code} | {ret:.2f}% | {item['annualized_vol_pct']:.2f}% | {item['max_drawdown_pct']:.2f}% | {item['peak']} → {item['trough']} |"
            )
        chart(frame, path.with_suffix(".svg"))
        lines.extend(
            [
                f"{r['source']} · {r['days']} 日 · {r['start']} 至 {r['end']}",
                "\n".join(rows),
                f"![累计涨跌幅]({path.stem}.svg)",
                f"[查看价格快照]({path.name})",
            ]
        )
    lines.append("[工具输入与原始结果](tools.json) · [终端记录](run.txt)")
    (folder / "report.md").write_text("\n\n".join(lines), encoding="utf8")
    from html import escape

    html = [
        '<!doctype html><html lang="zh"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; img-src &#39;self&#39;; style-src &#39;unsafe-inline&#39;"><meta name="viewport" content="width=device-width,initial-scale=1"><title>投研报告</title><style>body{max-width:900px;margin:4% auto;padding:0 5%;font:16px/1.85 system-ui;color:#193449}small,a{color:#007568}img{width:100%}h1{line-height:1.35}article{overflow:auto}table{width:100%;border-collapse:collapse}th,td{padding:9px;border-bottom:1px solid #dae3ea}th{background:#eff6f5}strong{color:#00675c}b{color:#00675c}</style><small>股票研究　/　'
        + escape(model)
        + "</small><h1>"
        + escape(question)
        + "</h1>"
    ]
    import mistune

    md = mistune.create_markdown(escape=True, plugins=["table"])
    html.append("<article>" + md(answer) + "</article>")
    for e in events:
        if "snapshot" in e:
            file = Path(e["snapshot"])
            html.append(
                f'<h2>本地复算 · {e["result"]["days"]} 日</h2><img src="{file.stem}.svg"><a href="{file.name}">价格明细</a> · '
            )
    html.append(
        '<a href="tools.json">工具数据</a> · <a href="run.txt">调用记录</a></html>'
    )
    (folder / "report.html").write_text("".join(html), encoding="utf8")
