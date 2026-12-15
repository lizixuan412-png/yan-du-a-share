import json
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import numpy as np
import pandas as pd


def now():
    return datetime.now(timezone(timedelta(hours=8)))


def symbol(code):
    if not isinstance(code, str) or not re.fullmatch(r"(60|68|00|30|92)[0-9]{4}", code):
        raise ValueError("需要沪深或92开头的六位A股代码")
    return (
        "sh" if code.startswith("6") else "bj" if code.startswith("9") else "sz"
    ) + code


@lru_cache(maxsize=1)
def names(date):
    import akshare as ak

    return ak.stock_info_a_code_name()[["code", "name"]].drop_duplicates()


def search_stock(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("请输入简称")
    name = name.strip()
    df = names(now().date())
    df = df.copy()
    df["name"] = df.name.str.replace(r"\s+", "", regex=True)
    name = "".join(name.split())
    hit = df[df.name.str.contains(name, regex=False, na=False) | (df.code == name)]
    if (hit.name == name).any():
        hit = hit[hit.name == name]
    return {
        "source": "AKShare 股票名录",
        "count": len(hit),
        "matches": hit.head(8).to_dict("records"),
    }


def get_basic_info(code):
    import akshare as ak

    symbol(code)
    r = ak.stock_profile_cninfo(symbol=code).iloc[0]
    if str(r["A股代码"]).zfill(6) != code:
        raise ValueError("代码不符")
    return {
        "source": "AKShare 巨潮资讯",
        "code": code,
        **{
            k: str(r[k])
            for k in ["公司名称", "A股简称", "所属行业", "上市日期", "主营业务"]
            if pd.notna(r[k])
        },
    }


def get_recent_news(code, n=5):
    import akshare as ak

    symbol(code)
    if type(n) != int or not 1 <= n <= 10:
        raise ValueError("新闻条数应为1至10")
    df = ak.stock_news_em(symbol=code).copy()
    df["发布时间"] = pd.to_datetime(df["发布时间"], errors="coerce")
    df = df.dropna(subset=["发布时间", "新闻标题"])
    df = df[df["发布时间"] <= now().replace(tzinfo=None)]
    df = df.sort_values("发布时间", ascending=False).drop_duplicates("新闻标题")
    return {
        "source": "AKShare 东方财富关键词搜索，相关性待核实",
        "code": code,
        "news": df[["发布时间", "新闻标题", "文章来源", "新闻链接"]]
        .head(n)
        .to_dict("records"),
    }


def clean(rows, cutoff):
    df = pd.DataFrame(
        [r[:6] for r in rows],
        columns=["date", "open", "close", "high", "low", "volume"],
    )
    df.index = pd.to_datetime(df.pop("date"), format="%Y-%m-%d")
    if df.index.hasnans:
        raise ValueError("日期为空")
    df = df.loc[df.index <= cutoff].sort_index().astype(float)
    if (
        df.empty
        or df.index.has_duplicates
        or not np.isfinite(df.values).all()
        or (df <= 0).any().any()
    ):
        raise ValueError("空数据、重复日期或无效价格及成交量")
    if (df.high < df[["open", "close"]].max(axis=1)).any() or (
        df.low > df[["open", "close"]].min(axis=1)
    ).any():
        raise ValueError("高低价异常")
    return df.close


def quotes(ticker, cutoff):
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={ticker},day,,,640,qfq"
    with urllib.request.urlopen(url, timeout=12) as response:
        data = json.load(response)["data"][ticker]
    key = "day" if ticker == "sh000001" else "qfqday"
    if key not in data:
        raise ValueError(f"{ticker} 缺少指定复权口径")
    return clean(data[key], cutoff)


def aligned(s, dates):
    missing = dates.difference(s.index)
    if len(missing):
        raise ValueError(
            "缺报、停牌或上市不足，缺少 " + ",".join(missing.strftime("%Y-%m-%d"))
        )
    if s.index[-1] > dates[-1]:
        raise ValueError("指数行情滞后")
    return s.loc[dates]


def stats(s):
    r = s.pct_change(fill_method=None).iloc[1:]
    dd = s / s.cummax() - 1
    trough = dd.idxmin()
    return {
        "qfq_close": float(s.iloc[-1]),
        "observations": len(s),
        **{
            f"return_{n}d_pct": round(float(s.iloc[-1] / s.iloc[-1 - n] - 1) * 100, 2)
            for n in sorted({5, 20, 60, len(r)})
            if n <= len(r)
        },
        "annualized_vol_pct": round(float(r.std(ddof=1) * np.sqrt(252)) * 100, 2),
        "max_drawdown_pct": round(float(dd.min()) * 100, 2),
        "peak": str(s.loc[:trough].idxmax().date()),
        "trough": str(trough.date()),
    }


def panel(codes, days, save=None):
    if type(days) != int or not 10 <= days <= 500:
        raise ValueError("窗口应为10至500")
    stamp = now()
    cutoff = pd.Timestamp(stamp.date()) - pd.Timedelta(days=int(stamp.hour < 16))
    dates = quotes("sh000001", cutoff).tail(days + 1).index
    if len(dates) != days + 1 or (cutoff - dates[-1]).days > 10:
        raise ValueError("指数行情不足或过期")
    frame = pd.DataFrame(index=dates)
    for code in codes:
        try:
            frame[code] = aligned(quotes(symbol(code), cutoff), dates)
        except ValueError as e:
            raise ValueError(f"{code} {e}") from e
    if save:
        frame.to_csv(save, index_label="date")
    return {
        "source": "腾讯行情 前复权，以上证指数交易日为准",
        "retrieved": stamp.isoformat(timespec="seconds"),
        "start": str(dates[0].date()),
        "end": str(dates[-1].date()),
        "days": days,
        "comparison": [dict(code=c, **stats(frame[c])) for c in codes],
    }


def compare_stocks(codes, days=60, *, _save=None):
    if not isinstance(codes, list) or not 2 <= len(codes) <= 8:
        raise ValueError("请提供2至8只股票")
    for c in codes:
        symbol(c)
    if len(set(codes)) != len(codes):
        raise ValueError("代码重复")
    return panel(codes, days, _save)


def get_price_stats(code, days=120):
    symbol(code)
    result = panel([code], days)
    result.update(result.pop("comparison")[0])
    return result


def _fn(name, desc, props, required):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


TOOL_SCHEMAS = [
    _fn(
        "search_stock",
        "按公司名称搜索 A 股代码。用户给的是名称时，必须先调用它。",
        {"name": {"type": "string", "description": "公司名称或关键词，如 茅台"}},
        ["name"],
    ),
    _fn(
        "get_basic_info",
        "获取公司基本信息（简称、行业、主营业务、上市时间）。",
        {"code": {"type": "string", "description": "6 位股票代码"}},
        ["code"],
    ),
    _fn(
        "get_price_stats",
        "获取近期行情统计：5/20/60 日涨幅、年化波动率、最大回撤。",
        {
            "code": {"type": "string"},
            "days": {"type": "integer", "description": "回看交易日数，默认 120"},
        },
        ["code"],
    ),
    _fn(
        "get_recent_news",
        "获取个股最近的新闻标题。",
        {
            "code": {"type": "string"},
            "n": {"type": "integer", "description": "条数，默认 5"},
        },
        ["code"],
    ),
    _fn(
        "compare_stocks",
        "对比多只股票近 60 个交易日的涨幅、波动率和最大回撤。",
        {
            "days": {"type": "integer", "minimum": 10, "maximum": 500},
            "codes": {
                "type": "array",
                "items": {"type": "string"},
                "description": "股票代码列表，最多 8 只",
            },
        },
        ["codes"],
    ),
]

REGISTRY = {
    f.__name__: f
    for f in (
        search_stock,
        get_basic_info,
        get_price_stats,
        get_recent_news,
        compare_stocks,
    )
}


def get_market_overview():
    """腾讯指数快照，与已收盘的个股日线分开。"""
    indices = {
        "sh000001": "上证指数",
        "sz399001": "深证成指",
        "sz399006": "创业板指",
        "sh000300": "沪深300",
        "sh000905": "中证500",
        "sh000688": "科创50",
    }
    with urllib.request.urlopen(
        "https://qt.gtimg.cn/q=" + ",".join(indices), timeout=12
    ) as response:
        raw = response.read().decode("gb18030", "replace")
    rows = []
    for line in raw.splitlines():
        key = line.partition("=")[0].removeprefix("v_")
        if key not in indices:
            continue
        f = line.split("~")
        if len(f) < 35 or f[2] != key[2:]:
            raise ValueError("指数行情格式异常")
        price, prev, pct, high, low = map(float, [f[3], f[4], f[32], f[33], f[34]])
        if not (
            0 < low <= price <= high
            and prev > 0
            and abs((price / prev - 1) * 100 - pct) < 0.03
        ):
            raise ValueError("指数价格校验失败")
        stamp = datetime.strptime(f[30], "%Y%m%d%H%M%S")
        rows.append(
            dict(
                name=indices[key],
                time=stamp.isoformat(sep=" "),
                points=price,
                previous=prev,
                change_pct=pct,
                high=high,
                low=low,
            )
        )
    if len({r["name"] for r in rows}) != 6 or len({r["time"][:10] for r in rows}) != 1:
        raise ValueError("指数缺失或日期不一致")
    current = now()
    status = (
        "历史快照"
        if rows[0]["time"][:10] != str(current.date())
        else (
            "盘中快照，非收盘"
            if min(r["time"][11:] for r in rows) < "15:00:00"
            else "收盘后快照"
        )
    )
    return dict(
        source="腾讯行情，北京时间",
        retrieved=current.isoformat(timespec="seconds"),
        status=status,
        indices=rows,
    )


REGISTRY["get_market_overview"] = get_market_overview
TOOL_SCHEMAS.append(
    _fn(
        "get_market_overview",
        "今日A股市场大盘六个指数快照，含涨跌幅、高低点与时间",
        {},
        [],
    )
)
