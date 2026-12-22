#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
两融维保比例跟踪看板 · 数据更新脚本
====================================
用途：盘中/盘后更新 data.js（页面唯一数据源）。GitHub Actions 定时运行，也可本地 `python update_data.py` 手动跑。

数据源（均为公开接口，无 MCP 依赖）：
  1. 官方「平均维持担保比例」(T+1 上午~傍晚发布):
     中证数据 csdata.cn 「融资融券市场每日数据统计」列表页 → xlsx 附件
  2. 中证全指(000985)/上证指数(000001)/沪深300(000300):
     腾讯行情 qt.gtimg.cn 实时快照 + proxy.finance.qq.com 日线补缺

更新内容：
  - series 追加新公布的官方交易日（wb / bal_yi 来自官网 xlsx，csi 来自日线），并重算
    dwb / ret / ma20 / roll_corr(60) / roll_beta(60) 等派生列（算法与原底稿逐值核对一致）
  - kpi / stats / model(250d+全样本回归) / recent / estimate 全部重算
  - dist / quantiles / robust / tests / events / ev_sum / notes / sources 为长周期统计快照，
    保持原值不变（README 已披露）

仅用 Python 标准库。
"""
import argparse
import io
import json
import math
import os
import re
import sys
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
CSDATA_LIST = "https://www.csdata.cn/cmsmc/cgfb/rzrqsj/rzrqscmrsjtj/d2bb5c19-%d.html"
QT_URL = "https://qt.gtimg.cn/q=sh000001,sh000985,sh000300"
KLINE_URLS = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000985,day,,,%d,qfq",
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param=sh000985,day,,,%d,qfq",
)
DATA_JS = "data.js"
BJT = timezone(timedelta(hours=8))


def http_get(url, binary=False, timeout=30, retries=3):
    last = None
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
            return raw if binary else raw.decode("utf-8", "replace")
        except Exception as e:
            last = e
    raise last


def now_bj():
    return datetime.now(BJT)


# ---------------------------------------------------------------- 官方数据
def fetch_official_list(pages=3):
    """抓列表页，返回 [(date 'YYYY-MM-DD', xlsx_url), ...] 按日期降序。"""
    out = []
    for p in range(1, pages + 1):
        try:
            html = http_get(CSDATA_LIST % p)
        except Exception as e:
            print(f"[warn] csdata 列表页 {p} 抓取失败: {e}")
            continue
        for item in html.split("<li"):
            m = re.search(r"融资融券市场(?:每日数据统计|历史数据)(\d{8})", item)
            u = re.search(r'<a[^>]*href="([^"]+\.xlsx)"', item)
            if m and u:
                url = u.group(1)
                if url.startswith("/"):
                    url = "https://www.csdata.cn" + url
                d = m.group(1)
                out.append((f"{d[:4]}-{d[4:6]}-{d[6:]}", url))
    seen, uniq = set(), []
    for d, u in out:
        if d not in seen:
            seen.add(d)
            uniq.append((d, u))
    return uniq


def load_edb_official(path):
    """iFinD EDB 通道：官方值 JSON，格式 [{"date":"YYYY-MM-DD","wb":xx.xxxx,"bal_yi":xxxx.xx}]"""
    entries = json.load(io.open(path, encoding="utf-8"))
    out = []
    for e in entries:
        out.append((e["date"], {"wb": round(float(e["wb"]), 4),
                                "bal_yi": round(float(e["bal_yi"]), 2) if e.get("bal_yi") is not None else None}))
    out.sort(key=lambda x: x[0])
    return out


def parse_official_xlsx(raw):
    """解析官网 xlsx（sheet1），返回 {wb: %, bal_yi: 亿}。"""
    z = zipfile.ZipFile(io.BytesIO(raw))
    xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    sst = []
    if "xl/sharedStrings.xml" in z.namelist():
        ss = z.read("xl/sharedStrings.xml").decode("utf-8")
        sst = [re.sub(r"<[^>]+>", "", s) for s in re.findall(r"<si>(.*?)</si>", ss, re.S)]
    label, wb, bal = None, None, None
    for row in re.findall(r"<row[^>]*>.*?</row>", xml, re.S):
        cells = re.findall(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', row, re.S)
        b_val = c_val = None
        for col, attrs, inner in cells:
            v = re.sub(r"<[^>]+>", "", inner or "")
            if attrs.find('t="s"') >= 0 and v != "":
                v = sst[int(v)]
            if col == "B":
                b_val = v.strip()
            elif col == "C":
                try:
                    c_val = float(v)
                except ValueError:
                    c_val = None
        if b_val and c_val is not None:
            if "平均维持担保比例" in b_val:
                wb = c_val * 100 if c_val < 10 else c_val
            elif b_val == "融资融券余额（亿）":
                bal = c_val
    if wb is None:
        raise ValueError("xlsx: 未找到平均维持担保比例")
    return {"wb": round(wb, 4), "bal_yi": round(bal, 2) if bal else None}


# ---------------------------------------------------------------- 腾讯行情
def fetch_realtime():
    """返回 {code: {price, prev, t}}，code ∈ sh000001/sh000985/sh000300。"""
    txt = None
    for u in ("https://qt.gtimg.cn/q=sh000001,sh000985,sh000300",
              "http://qt.gtimg.cn/q=sh000001,sh000985,sh000300"):
        try:
            txt = http_get(u)
            break
        except Exception as e:
            print(f"[warn] 实时行情源失败 {u.split(':')[0]}: {e}")
    if txt is None:
        raise RuntimeError("实时行情数据源均失败")
    out = {}
    for m in re.finditer(r'v_(sh\d+)="([^"]*)"', txt):
        f = m.group(2).split("~")
        if len(f) > 32:
            out[m.group(1)] = {
                "price": float(f[3]), "prev": float(f[4]),
                "t": f[30],  # YYYYMMDDHHMMSS
            }
    return out


def fetch_kline(n=40):
    """日线（含最近 n 个交易日），返回 {date: close} 升序。"""
    txt = None
    for u in KLINE_URLS:
        try:
            txt = http_get(u % n)
            break
        except Exception as e:
            print(f"[warn] 日线源失败 {u.split('/')[2]}: {e}")
    if txt is None:
        raise RuntimeError("所有指数日线数据源均失败")
    js = json.loads(txt)
    code = list(js["data"].keys())[0]
    out = {}
    for bar in js["data"][code].get("day", []):
        out[bar[0]] = float(bar[2])
    return out


# ---------------------------------------------------------------- 派生计算
def derive(series):
    n = len(series["dates"])
    wb, csi = series["wb"], series["csi"]
    dwb, ret = [None], [None]
    for i in range(1, n):
        dwb.append(wb[i] - wb[i - 1] if wb[i] is not None and wb[i - 1] is not None else None)
        ret.append((csi[i] / csi[i - 1] - 1) * 100
                   if csi[i] is not None and csi[i - 1] is not None else None)
    ma20 = [None] * 19
    for i in range(19, n):
        w = wb[i - 19:i + 1]
        ma20.append(sum(w) / 20 if all(x is not None for x in w) else None)
    rc, rb = [None] * 59, [None] * 59
    for i in range(59, n):
        xs, ys = [], []
        for j in range(i - 59, i + 1):
            if ret[j] is not None and dwb[j] is not None:
                xs.append(ret[j]); ys.append(dwb[j])
        if len(xs) >= 55:
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            cov = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
            vx = sum((a - mx) ** 2 for a in xs)
            vy = sum((b - my) ** 2 for b in ys)
            rc.append(cov / math.sqrt(vx * vy) if vx > 0 and vy > 0 else None)
            rb.append(cov / vx if vx > 0 else None)
        else:
            rc.append(None); rb.append(None)
    series["dwb"] = [None if x is None else round(x, 4) for x in dwb]
    series["ret"] = [None if x is None else round(x, 4) for x in ret]
    series["ma20"] = [None if x is None else round(x, 4) for x in ma20]
    series["roll_corr"] = [None if x is None else round(x, 4) for x in rc]
    series["roll_beta"] = [None if x is None else round(x, 4) for x in rb]


def regress(ys, xs):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
    vx = sum((a - mx) ** 2 for a in xs)
    vy = sum((b - my) ** 2 for b in ys)
    beta = cov / vx
    alpha = my - beta * mx
    r2 = (cov * cov) / (vx * vy) if vx > 0 and vy > 0 else 0.0
    rmse = math.sqrt(sum((y - (alpha + beta * x)) ** 2 for x, y in zip(xs, ys)) / n)
    return alpha, beta, r2, rmse


def pct_rank(series_vals, v):
    vals = [x for x in series_vals if x is not None]
    below = sum(1 for x in vals if x < v)
    return below / (len(vals) - 1) * 100 if len(vals) > 1 else 50.0


def qtile(sorted_vals, q):
    n = len(sorted_vals)
    pos = q / 100 * (n - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, n - 1)
    f = pos - lo
    return sorted_vals[lo] * (1 - f) + sorted_vals[hi] * f


def merge_margin(d):
    """合并 margin_agg.json（juzi MCP 个股聚合，fetch_margin.py 生成）→ S['mnb']（融资净买入，亿元）。

    口径：沪深京两融标的个股合计（不含 ETF 等），与官方「沪深京三市两融余额」存在约
    1400 亿水平差，仅用于净买入方向与规模展示，不替代官方余额。"""
    path = os.path.join(os.path.dirname(os.path.abspath(DATA_JS)), "margin_agg.json")
    if not os.path.exists(path):
        print("[info] margin_agg.json 不存在，跳过净买入合并")
        return
    with open(path, encoding="utf-8") as f:
        agg = json.load(f)
    S = d["series"]
    S["mnb"] = [agg[x]["nb"] if x in agg else None for x in S["dates"]]
    got = sum(1 for x in S["mnb"] if x is not None)
    print(f"[ok] 净买入合并：{got}/{len(S['dates'])} 天有 juzi 数据")


def recompute_kpi(d):
    S, K = d["series"], d["kpi"]
    n = len(S["dates"])
    wb, csi, bal = S["wb"], S["csi"], S["bal_yi"]
    cur = wb[-1]
    vals = [x for x in wb if x is not None]
    r2018 = [x for i, x in enumerate(wb) if x is not None and S["dates"][i] >= "2018-01-02"]
    d1 = [x for x in S["dwb"][1:] if x is not None]
    r1 = [x for x in S["ret"][1:] if x is not None]
    mx, my = sum(r1) / len(r1), sum(d1) / len(d1)
    cov = sum((a - mx) * (b - my) for a, b in zip(r1, d1))
    vx = sum((a - mx) ** 2 for a in r1)
    vy = sum((b - my) ** 2 for b in d1)
    mxl, myl = sum(csi) / n, sum(wb) / n
    covl = sum((a - mxl) * (b - myl) for a, b in zip(csi, wb))
    vxl = sum((a - mxl) ** 2 for a in csi)
    vyl = sum((b - myl) ** 2 for b in wb)
    rc_valid = [x for x in S["roll_corr"] if x is not None]
    bmax = max(b for b in bal if b is not None)
    bmax_date = S["dates"][bal.index(bmax)]
    last_bal = next(b for b in reversed(bal) if b is not None)
    last_w = next((x for x in reversed(S["width"]) if x is not None), None)
    last_c = next((x for x in reversed(S["conc"]) if x is not None), None)
    K.update({
        "official_date": S["dates"][-1], "wb": cur, "dwb": S["dwb"][-1],
        "ret": S["ret"][-1], "csi": csi[-1],
        "pct_all": round(pct_rank(wb, cur), 4),
        "pct_2018": round(pct_rank(r2018, cur), 4),
        "mean_all": round(sum(vals) / len(vals), 4),
        "vs_mean": round(cur - sum(vals) / len(vals), 4),
        "to_290": round(290 - cur, 4), "to_230": round(cur - 230, 4),
        "max": max(vals), "max_date": S["dates"][wb.index(max(vals))],
        "min": min(vals), "min_date": S["dates"][wb.index(min(vals))],
        "corr_change": round(cov / math.sqrt(vx * vy), 4),
        "corr_level": round(covl / math.sqrt(vxl * vyl), 4),
        "roll_corr_last": S["roll_corr"][-1],
        "roll_corr_mean": round(sum(rc_valid) / len(rc_valid), 4),
        "roll_corr_min": round(min(rc_valid), 4),
        "bal_yi": last_bal, "bal_peak": bmax, "bal_peak_date": bmax_date,
        "bal_drawdown": round((last_bal / bmax - 1) * 100, 4),
        "width": last_w, "conc": last_c,
        "n_days": n, "first_date": S["dates"][0],
    })
    mnb = S.get("mnb") or []
    mv = [(i, x) for i, x in enumerate(mnb) if x is not None]
    if mv:
        K["mnb_last"] = mv[-1][1]
        K["mnb_date"] = S["dates"][mv[-1][0]]
        K["mnb_5d"] = round(sum(x for _, x in mv[-5:]), 2)
        K["mnb_20d"] = round(sum(x for _, x in mv[-20:]), 2)


def recompute_stats(d, prev_last=None):
    S = d["series"]
    last = S["dates"][-1]
    for st in d["stats"]:
        # 滚动窗口（end 距最新官方日 45 天内）自动延伸到最新；固定历史窗口不动
        y, m, dd = map(int, st["end"].split("-"))
        end_dt = datetime(y, m, dd)
        if (datetime.strptime(last, "%Y-%m-%d") - end_dt).days <= 45:
            st["end"] = last
        idx = [i for i, x in enumerate(S["dates"]) if st["start"] <= x <= st["end"]]
        wb = [S["wb"][i] for i in idx]
        vals0 = [x for x in wb if x is not None]
        vals = sorted(vals0)
        csi = [S["csi"][i] for i in idx]
        mean = sum(vals0) / len(vals0)
        wmin, wmax = min(vals), max(vals)
        # 水平相关：窗口内 wb vs csi
        mxl, myl = sum(csi) / len(csi), sum(wb) / len(wb)
        covl = sum((a - mxl) * (b - myl) for a, b in zip(csi, wb))
        vxl = sum((a - mxl) ** 2 for a in csi)
        vyl = sum((b - myl) ** 2 for b in wb)
        st.update({
            "n": len(idx), "mean": round(mean, 4),
            "median": round(qtile(vals, 50), 4),
            "std": round(math.sqrt(sum((x - mean) ** 2 for x in vals0) / (len(vals0) - 1)), 4),
            "max": wmax, "max_date": S["dates"][idx[wb.index(wmax)]],
            "min": wmin, "min_date": S["dates"][idx[wb.index(wmin)]],
            "p10": round(qtile(vals, 10), 4), "p25": round(qtile(vals, 25), 4),
            "p75": round(qtile(vals, 75), 4), "p90": round(qtile(vals, 90), 4),
            "corr_level": round(covl / math.sqrt(vxl * vyl), 4) if vxl > 0 and vyl > 0 else None,
        })
        # corr_change：窗口内 Δ维保 vs 指数日收益（与全样本口径一致）
        pairs = [(S["ret"][i], S["dwb"][i]) for i in idx
                 if i > 0 and S["ret"][i] is not None and S["dwb"][i] is not None]
        if pairs:
            xs2 = [p[0] for p in pairs]; ys2 = [p[1] for p in pairs]
            mx2, my2 = sum(xs2) / len(xs2), sum(ys2) / len(ys2)
            c2 = sum((a - mx2) * (b - my2) for a, b in zip(xs2, ys2))
            v2x = sum((a - mx2) ** 2 for a in xs2)
            v2y = sum((b - my2) ** 2 for b in ys2)
            st["corr_change"] = round(c2 / math.sqrt(v2x * v2y), 4) if v2x > 0 and v2y > 0 else None


def recompute_model(d):
    S, M = d["series"], d["model"]
    n = len(S["dates"])
    pairs = [(S["ret"][i], S["dwb"][i]) for i in range(1, n)
             if S["ret"][i] is not None and S["dwb"][i] is not None]
    xs_all = [p[0] for p in pairs]; ys_all = [p[1] for p in pairs]
    xs250, ys250 = xs_all[-250:], ys_all[-250:]
    a1, b1, r21, e1 = regress(ys250, xs250)
    aa, bb, r2a, ea = regress(ys_all, xs_all)
    M.update({
        "alpha_all": round(aa, 4), "beta_all": round(bb, 4),
        "r2_all": round(r2a, 4), "rmse_all": round(ea, 4),
        "alpha_250": round(a1, 4), "beta_250": round(b1, 4),
        "r2_250": round(r21, 4), "rmse_250": round(e1, 4),
        "n_all": len(xs_all), "n_250": 250,
        "formula": f"Δ维保(pp) = {a1:.4f} + {b1:.4f} × 中证全指日涨跌幅(%)",
    })


def recompute_recent(d, n_recent=62):
    S = d["series"]
    n = len(S["dates"])
    rec = []
    for i in range(n - 1, max(n - 1 - n_recent, 0), -1):
        if S["wb"][i] is None:
            continue
        flag = ""
        if S["wb"][i] > 290:
            flag = "过热 >290"
        elif S["wb"][i] < 230:
            flag = "底部 <230"
        rec.append({
            "date": S["dates"][i], "wb": S["wb"][i],
            "dwb": None if S["dwb"][i] is None else round(S["dwb"][i], 2),
            "csi": S["csi"][i],
            "ret": None if S["ret"][i] is None else round(S["ret"][i], 2),
            "bal_yi": None if S["bal_yi"][i] is None else round(S["bal_yi"][i], 1),
            "pct": round(pct_rank(S["wb"], S["wb"][i]), 4),
            "flag": flag,
        })
    d["recent"] = rec


def build_estimate(d, rt):
    S, M = d["series"], d["model"]
    csi_now, csi_prev = rt["sh000985"]["price"], rt["sh000985"]["prev"]
    r = (csi_now / csi_prev - 1) * 100
    base_wb, base_date = S["wb"][-1], S["dates"][-1]
    dw_m = M["alpha_250"] + M["beta_250"] * r
    dw_a = M["alpha_all"] + M["beta_all"] * r
    t = rt["sh000985"]["t"]
    ts = f"{t[0:4]}-{t[4:6]}-{t[6:8]} {t[8:10]}:{t[10:12]}" if len(t) >= 12 else t
    edate = f"{t[0:4]}-{t[4:6]}-{t[6:8]}" if len(t) >= 8 else now_bj().strftime("%Y-%m-%d")
    d["estimate"] = {
        "date": edate,
        "csi_close": round(csi_now, 4), "csi_prev_close": round(csi_prev, 4),
        "ret_pct": round(r, 4),
        "sh_close": round(rt["sh000001"]["price"], 4),
        "hs300_close": round(rt["sh000300"]["price"], 4) if "sh000300" in rt else None,
        "base_wb": base_wb, "base_date": base_date,
        "dwb_main": round(dw_m, 4), "wb_main": round(base_wb + dw_m, 4),
        "dwb_alt": round(dw_a, 4), "wb_alt": round(base_wb + dw_a, 4),
        "lo68": round(base_wb + dw_m - M["rmse_250"], 4),
        "hi68": round(base_wb + dw_m + M["rmse_250"], 4),
        "lo95": round(base_wb + dw_m - 1.96 * M["rmse_250"], 4),
        "hi95": round(base_wb + dw_m + 1.96 * M["rmse_250"], 4),
        "source": "腾讯行情 qt.gtimg.cn 实时快照（sh000985/sh000001/sh000300）",
        "fetched_at": ts or now_bj().strftime("%Y-%m-%d %H:%M"),
        "is_official": False,
    }


# ---------------------------------------------------------------- 主流程
def load_data():
    txt = io.open(DATA_JS, encoding="utf-8").read()
    return json.loads(re.search(r"^var DATA = (\{.*\});\s*$", txt, re.S).group(1))


def save_data(d):
    d["meta"].update({
        "official_date": d["series"]["dates"][-1],
        "market_date": d["estimate"]["date"] if d.get("estimate") else d["meta"]["market_date"],
        "generated_at": now_bj().strftime("%Y-%m-%d %H:%M"),
        "n_days": len(d["series"]["dates"]),
        "first_date": d["series"]["dates"][0],
        "last_date": d["series"]["dates"][-1],
        "has_estimate": bool(d.get("estimate")),
    })
    js = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    io.open(DATA_JS, "w", encoding="utf-8").write("var DATA = " + js + ";\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edb", help="iFinD EDB 官方值 JSON 路径（缺省走 csdata 官网抓取）")
    args = ap.parse_args()

    d = load_data()
    S = d["series"]
    last_official = S["dates"][-1]
    prev_last = last_official
    print(f"[info] 当前官方数据截至 {last_official}（{len(S['dates'])} 天）")

    # 1) 官方新数据（EDB 优先，否则 csdata 官网）
    appended = 0
    if args.edb:
        entries = [(dt, v) for dt, v in load_edb_official(args.edb) if dt > last_official]
        entries.sort()
        kline = None
        for dt, off in entries:
            if kline is None:
                kline = fetch_kline(60)
            if dt not in kline:
                print(f"[warn] {dt} 不在指数日线中（非交易日?），跳过")
                continue
            S["dates"].append(dt)
            S["wb"].append(off["wb"])
            S["csi"].append(kline[dt])
            S["bal_yi"].append(off["bal_yi"])
            S["conc"].append(None)
            S["width"].append(None)
            appended += 1
            print(f"[ok] EDB 追加官方 {dt}: 维保 {off['wb']}%  两融余额 {off['bal_yi']} 亿")
        # 回填：EDB JSON 中已有日期若缺 bal_yi（此前发布时余额未出），用 EDB 值补上
        for dt, off in load_edb_official(args.edb):
            if dt in S["dates"] and off["bal_yi"] is not None:
                idx = S["dates"].index(dt)
                if S["bal_yi"][idx] is None:
                    S["bal_yi"][idx] = off["bal_yi"]
                    print(f"[ok] EDB 回填 {dt} 两融余额 {off['bal_yi']} 亿")
    else:
        new_days = [(dt, u) for dt, u in fetch_official_list() if dt > last_official]
        new_days.sort()
        if new_days:
            kline = fetch_kline(60)
            for dt, url in new_days:
                if dt not in kline:
                    print(f"[warn] {dt} 不在指数日线中（非交易日?），跳过")
                    continue
                off = parse_official_xlsx(http_get(url, binary=True))
                S["dates"].append(dt)
                S["wb"].append(off["wb"])
                S["csi"].append(kline[dt])
                S["bal_yi"].append(off["bal_yi"] if off["bal_yi"] else None)
                S["conc"].append(None)   # 官网 xlsx 无此口径，保持空值
                S["width"].append(None)
                appended += 1
                print(f"[ok] 追加官方 {dt}: 维保 {off['wb']}%  两融余额 {off['bal_yi']} 亿")
    if not appended:
        print("[info] 无新官方数据")

    # 1.5) 回填：EDB 通道追加的日子缺 bal_yi 时，用 csdata 最新 xlsx 补上
    if any(b is None for b in S["bal_yi"][-10:]):
        try:
            entries = fetch_official_list(pages=1)
            if entries:
                dt, url = entries[0]
                idx = S["dates"].index(dt) if dt in S["dates"] else -1
                if idx >= 0 and S["bal_yi"][idx] is None:
                    off = parse_official_xlsx(http_get(url, binary=True))
                    S["bal_yi"][idx] = off["bal_yi"]
                    print(f"[ok] 回填 {dt} 两融余额 {off['bal_yi']} 亿（csdata）")
        except Exception as e:
            print(f"[warn] 余额回填失败（不影响主流程）: {e}")

    # 2) 重算派生列与统计
    merge_margin(d)
    derive(S)
    recompute_kpi(d)
    recompute_stats(d, prev_last)
    recompute_model(d)
    recompute_recent(d)

    # 3) 实时/收盘行情推算
    try:
        rt = fetch_realtime()
        if "sh000985" in rt:
            build_estimate(d, rt)
            print(f"[ok] 行情快照 {d['estimate']['fetched_at']} 中证全指 {d['estimate']['csi_close']} "
                  f"→ 推算维保 {d['estimate']['wb_main']}%")
    except Exception as e:
        print(f"[warn] 实时行情失败，保留原推算: {e}")

    save_data(d)
    print(f"[done] data.js 已更新：官方 {d['meta']['official_date']}，"
          f"生成时间 {d['meta']['generated_at']}，新增 {appended} 天")


if __name__ == "__main__":
    sys.exit(main())
