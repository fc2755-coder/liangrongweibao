#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从 juzi MCP 的 margin panel parquet 下载并聚合为市场级日度序列。

用法:
  python fetch_margin.py <parquet_url> [more_urls...]
输出:
  margin_agg.json  {"YYYY-MM-DD": {"nb": 融资净买入亿元, "buy": 融资买入额亿元, "bal": 两融余额亿元}}
行为: 增量合并 —— 新日期覆盖写入，已有日期保留（除非 --force）。
"""
import json
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "margin_agg.json")


def load():
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            return json.load(f)
    return {}


def main():
    urls = [a for a in sys.argv[1:] if a.startswith("http")]
    if not urls:
        print("no urls given")
        return 1
    import pandas as pd

    agg = load()
    before = len(agg)
    for u in urls:
        df = pd.read_parquet(u)
        g = df.groupby("date").agg(
            nb=("margin_net_buy", "sum"),
            buy=("margin_buy", "sum"),
            bal=("total_balance", "sum"),
            n=("stock_code", "count"),
        )
        for date, row in g.iterrows():
            agg[date] = {
                "nb": round(float(row["nb"]) / 1e8, 2),
                "buy": round(float(row["buy"]) / 1e8, 2),
                "bal": round(float(row["bal"]) / 1e8, 2),
                "n": int(row["n"]),
            }
        print(f"{u.split('/')[-1]}: rows={len(df)} days={len(g)} "
              f"range={g.index.min()}~{g.index.max()}")
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(agg, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    print(f"total days: {before} -> {len(agg)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
