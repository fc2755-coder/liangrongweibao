#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性构建：WorkBuddy 页面源码 → 静态站点（index.html + data.js）"""
import io
import re
import os

SRC = "两融维保比例跟踪看板.html"

html = io.open(SRC, encoding="utf-8").read()

# 1) 提取 DATA → data.js（已存在则保留，其内容可能已被 update_data.py 更新）
m = re.search(r"var DATA = (\{.*?\});\n", html, re.S)
data_js = ""
if not os.path.exists("data.js"):
    data_js = "var DATA = " + m.group(1) + ";\n"
    io.open("data.js", "w", encoding="utf-8").write(data_js)

# 1.1) 口径与来源（DATA.sources）收敛为对外简洁版，始终覆盖写入
import json
_dj = io.open("data.js", encoding="utf-8").read()
_d = json.loads(re.search(r"var DATA = (\{.*\});\s*$", _dj, re.S).group(1))
_d["sources"] = [
    {"k": "维保比例", "v": "中证数据官网公布的账户加权平均维持担保比例，日度，2015-07-29 起。"},
    {"k": "中证全指", "v": "000985.CSI 收盘价，日度。"},
    {"k": "融资融券余额", "v": "沪深京三市融资融券余额（亿元），日度。"},
    {"k": "融资净买入", "v": "全市场两融标的个股融资净买入合计（亿元），juzi（聚源）个股明细聚合，不含 ETF 等品种，与官方余额口径存在水平差；2015-07-29 起回填。"},
    {"k": "阈值 290/230", "v": "经验阈值：历史上跌破 230% 多对应系统性出清末段，触及 290% 多对应情绪过热阶段。"},
    {"k": "前瞻收益", "v": "信号触发后未来 20 / 60 个交易日中证全指累计涨跌幅（收盘价口径，未计分红与交易成本）。"},
    {"k": "实时推算", "v": "当日官方值发布前，页面大卡基于维保比例与指数的历史统计关系给出推算值，非官方发布，仅供内部参考。"},
    {"k": "分位数", "v": "当前值在 2015 年以来全样本中的历史百分位。"},
]
_WIN = [
    ("全样本 2015-07-29 起", "2015-07-29", None),
    ("2015H2–2018 出清与熊市", "2015-07-29", "2018-12-28"),
    ("2019–2021 结构牛", "2019-01-01", "2021-12-31"),
    ("2022–2023 调整市", "2022-01-02", "2023-12-29"),
    ("2024–至今 新一轮牛熊", "2024-01-02", None),
]
if len(_d.get("stats", [])) != len(_WIN):
    _d["stats"] = _d["stats"][:len(_WIN)]
for _s, (_l, _st, _en) in zip(_d.get("stats", []), _WIN):
    _s["label"], _s["start"] = _l, _st
    if _en:
        _s["end"] = _en
for _n in _d.get("notes", []):
    if _n.get("t") == "口径与缺口":
        _n["s"] = "官方维保比例由中证数据网站 T+1 日发布（T 指交易日）；当日盘中大卡为模型实时推算，非官方发布值。前瞻收益为收盘价口径，未计分红与交易成本。"
    if _n.get("t") == "杠杆环境":
        _n["s"] = _n["s"].replace("融资余额 ", "融资融券余额 ", 1)
io.open("data.js", "w", encoding="utf-8").write("var DATA = " + json.dumps(_d, ensure_ascii=False) + ";\n")

# 1.2) echarts 瘦身：内嵌 ~1MB echarts 提取为外链 echarts.min.js（页面从 1MB 降到 30KB 级）
_ech_done = False
for _m in re.finditer(r'<script[^>]*>', html):
    _q2 = html.find("</script>", _m.end())
    if _q2 < 0:
        continue
    _blk = html[_m.end():_q2]
    if "echarts" in _blk[:3000] and len(_blk) > 500000:
        io.open("echarts.min.js", "w", encoding="utf-8", newline="").write(_blk + "\n")
        html = html[:_m.start()] + '<script src="echarts.min.js"></script>' + html[_q2 + 9:]
        _ech_done = True
        break
assert _ech_done, "echarts 内嵌块定位失败"

# 1.3) 访问统计（发布应用规范，async 不阻塞渲染）
_ANA = '<script async src="https://cdn.jsdelivr.net/npm/@tencent-ai/workbuddy-analytics@latest/lib/analytics.global.js"></script>'
if "workbuddy-analytics" not in html:
    assert "</title>" in html, "</title> 未找到"
    html = html.replace("</title>", "</title>\n" + _ANA, 1)

# 2) 先在原始文本上完成锚点替换（依赖未清洗的属性做定位）：
#    去掉 inject.js、去掉内嵌 DATA 行、在应用脚本前挂 data.js
out = html
out = out.replace('<script data-page-node-id="an4m06X4pRFAn6FWLWGxi6" src="/page/page_comm/inject.js"></script>\n', "")
out = out.replace(m.group(0), "")
out = out.replace(
    '<script data-page-node-id="4gP0F9SLT2q9fJdVC7ikZV" data-pnid-children="Hptee5hPkje9fSCotuxgjO">',
    '<script src="data.js"></script>\n<script>', 1)
assert '<script src="data.js"></script>\n<script>' in out, "data.js 挂载点未找到"

# 2.1) echarts 加载失败兜底：库缺失时用空实现顶住，保证数值/表格照常渲染（仅图表留空）
_GUARD = ("if(typeof echarts==='undefined'){window.echarts={init:function(){"
          "return{setOption:function(){},resize:function(){},dispose:function(){},on:function(){}};}};}")
out = out.replace('<script src="data.js"></script>\n<script>',
                  '<script src="data.js"></script>\n<script>' + _GUARD, 1)

# 3) 清洗宿主属性
out = re.sub(r'\s*data-page-node-id="[^"]*"', "", out)
out = re.sub(r'\s*data-pnid-children="[^"]*"', "", out)
out = re.sub(r"<!--pnid:[^>]*-->", "", out)

# 3.5) 命名统一：主标题 + 左「实时推算维持担保比例」/ 右「官网公布平均维持担保比例」
TITLES = [
    ("<title>两融维持担保比例 · 杠杆账户风险与指数前瞻</title>", "<title>两融维保比例与市场走势：监测看板（模型实时更新）</title>"),
    ("<h1>融资融券 · 两融维持担保比例与市场走势</h1>", "<h1>两融维保比例与市场走势：监测看板（模型实时更新）</h1>"),
    ("<h3>盘后推算维持担保比例", "<h3>全市场两融维保比例"),
    ("模型推算 · 非官方发布值",
     '<span class="tag warn" style="color:#d93025;font-size:15px;font-weight:700;padding:2px 10px">模型实时推算</span>'),
    ('<h3>最新平均维持担保比例 <span class="tag">官网公布值</span>',
     '<h3>全市场两融维保比例 <span class="tag" style="font-size:15px;font-weight:700;padding:2px 10px">官方公布值</span>'),
    ("'盘后推算 '+E.date):'无盘后推算'", "'实时推算 '+E.date):'无实时推算'"),
    ("'弹性模型推算 · 官方值待 T+1 发布'", "'实时推算 · 官方值待 T+1 发布'"),
    ("/* ---------- 盘后推算（可交互） ---------- */",
     "/* ---------- 实时推算（可交互情景假设） ---------- */"),
    ("<b>盘后推算</b>", "<b>实时推算</b>"),
    ("E.date+' 中证全指收盘 '+E.csi_close.toFixed(2)+\n ' 为 MCP 实取（'+(E.source||'juzi')+'）；该日官方维保比例尚未发布，页面大卡为弹性模型推算，±1σ '",
     "E.date+' 中证全指 '+E.csi_close.toFixed(2)+'（腾讯行情实时快照，'+E.fetched_at+' 刷新）；该日官方维保比例尚未发布，页面大卡为弹性模型实时推算，±1σ '"),
    ("'当前无最新盘后行情，未提供推算值。'", "'当前无行情数据，未提供推算值。'"),
    # 去除 ±σ 误差区间与 RMSE 等标识（用户要求：不展示误差讨论）
    ("'　<span class=\"muted\" style=\"font-weight:400\">±1σ '+(wb-M.rmse_250).toFixed(2)+'~'+(wb+M.rmse_250).toFixed(2)+'%</span>'", "''"),
    ("kv('±1.96σ 区间',(wb-1.96*M.rmse_250).toFixed(2)+'~'+(wb+1.96*M.rmse_250).toFixed(2)+'%')+", ""),
    ("'　R²='+M.r2_250.toFixed(4)+'　RMSE='+M.rmse_250.toFixed(3)+'pp'", "'　R²='+M.r2_250.toFixed(4)"),
]
SOFT = [
    ("<code>python update_weibao.py</code>：取最新盘后指数 → 重算分析层 → 重建本页与 Excel 底稿；已到最新交易日则跳过取数，重复运行安全。前置条件：主看板每日 10:00 自动化先跑完（官方维保比例为 T-1）。",
     "官方值主通道：WorkBuddy 自动化（交易日 09:45）经 iFinD EDB（S016720337 维保比例 / S019833832 两融余额）写入 official.json 后运行 <code>python update_data.py --edb official.json</code> 并推送；兜底通道：GitHub Actions 每 30 分钟抓中证数据官网 xlsx。"),
    ("<code>data/weibao.csv</code>（官方维保，T+1）、<code>data/csiall.parquet</code>（中证全指）、<code>data/margin_bal.csv</code>（融资余额）、<code>data/weibao_market.json</code>（最新盘后行情）、<code>data/weibao_dash.json</code>（本页分析层）。",
     "本页唯一数据文件为 <code>data.js</code>：序列/KPI/统计/回归模型/推算值均由 <code>update_data.py</code> 每次全量重算写入。"),
    ("'均值','中位','标准差','最高'", "'均值','中位','最高'"),
    ("s.median.toFixed(2),s.std.toFixed(2),", "s.median.toFixed(2),"),
    ("页面大卡为弹性模型实时推算，±1σ '+\n E.lo68.toFixed(2)+'~'+E.hi68.toFixed(2)+'%，非官方值。'", "页面大卡为弹性模型实时推算，非官方值。'"),
    ("放宽误差", ""),
    ("全样本 2015-07-29 起；「2018 起」为参考图口径，便于逐项对齐。",
     "全样本 2015-07-29 起；其余区间按完整牛熊周期划分，互不重叠。"),
    # 阈值事件图：颜色改按事件类型区分（橙红=过热 / 蓝=底部），方向表收益正负
    ("每根柱为一个非重叠事件簇（间隔 &gt;30 自然日）；正收益红、负收益绿（A 股习惯）。",
     "每根柱为一个非重叠事件簇（间隔 &gt;30 自然日）；<b>橙红＝过热 (&gt;290)、蓝色＝底部 (&lt;230)</b>；深色＝首触后 20 日、浅色＝60 日；柱向上＝正收益、向下＝负收益。"),
    ("color:e.fwd20>=0?RED:GREEN", "color:e.is_lo?'#2563eb':'#d9741a'"),
    ("color:e.fwd60>=0?'rgba(217,43,43,.45)':'rgba(10,157,88,.45)'",
     "color:e.is_lo?'rgba(37,99,235,.45)':'rgba(217,116,26,.45)'"),
]

# 3.9b) drawEvents 图例颜色与逐柱配色无法对应（柱色按事件类型逐点设置），隐藏图例避免误导
m7 = re.search(r"(function drawEvents\(\)\{.*?)legend:\{data:\['未来20日','未来60日'\],top:4,textStyle:\{color:'#5b6785'\}\},", out, re.S)
if m7:
    out = out.replace(m7.group(0), m7.group(1) + "legend:{show:false},")

for old, new in TITLES:
    assert old in out, "锚点缺失: " + old[:50]
    out = out.replace(old, new)
for old, new in SOFT:
    out = out.replace(old, new)


# 3.7) 总览页精简：删除 历史分布/散点/滚动β 三卡；「核心结论」卡整个删除
m2 = re.search(r'  <div class="two">\s*<div class="card"><h3>历史分布</h3>.*?</div>\s*</div>\s*<div class="card"><h3>60 日滚动相关性与滚动 β</h3>.*?id="c_roll"></div></div>\n', out, re.S)
assert m2, "总览待删块未找到"
out = out.replace(m2.group(0), "")

m3 = re.search(r'  <div class="card"><h3>核心结论</h3>.*?id="notes"></div></div>\n', out, re.S)
assert m3, "核心结论卡未找到"
out = out.replace(m3.group(0), "")

# 连带删除 notes 容器的顶层渲染语句（否则脚本在此抛 null 错误，后续图表初始化全部中断）
m3b = re.search(r"document\.getElementById\('notes'\)\.innerHTML=.*?join\(''\);\n", out, re.S)
assert m3b, "notes 渲染语句未找到"
out = out.replace(m3b.group(0), "")

# 3.8) 清除失去容器的死代码：drawRoll / drawDist / drawScatter 函数及初始化调用
m4 = re.search(r'\n/\* -+ 图4 滚动相关 / beta -+ \*/\nfunction drawRoll\(\)\{.*?\n\}\n', out, re.S)
assert m4, "drawRoll 函数未找到"
out = out.replace(m4.group(0), "\n")
m5 = re.search(r'\n/\* -+ 图2[^*]*\*/\nfunction drawDist\(\)\{.*?\n\}\n', out, re.S)
if m5:
    out = out.replace(m5.group(0), "\n")
m6 = re.search(r'\n/\* -+ 图3[^*]*\*/\nfunction drawScatter\(\)\{.*?\n\}\n', out, re.S)
if m6:
    out = out.replace(m6.group(0), "\n")
out = out.replace("drawMain();drawDist();drawScatter();drawRoll();drawEvents();",
                  "drawMain();drawEvents();")

# 3.10) 口径与来源页收敛为对外简洁版（不暴露内部方法/管线/脚本）
# a) gaps 渲染块整体替换
m8 = re.search(r"getElementById\('gaps'\)\.innerHTML=.*?';\n", out, re.S)
assert m8, "gaps 渲染块未找到"
gaps_new = ("getElementById('gaps').innerHTML=\n"
    " '<div class=\"srcline\"><b>官方值</b><span>由中证数据网站 T+1 日发布，T 指交易日。</span></div>'+\n"
    " '<div class=\"srcline\"><b>实时推算</b><span>当日盘中两融维保比例系模型实时推算，非官方发布值，仅供参考。</span></div>'+\n"
    " '<div class=\"srcline\"><b>已知局限</b><span>前瞻收益为收盘价口径，未计分红与交易成本。</span></div>';\n")
out = out.replace(m8.group(0), gaps_new)

# b) 每日更新卡收敛为一行
m9 = re.search(r'  <div class="card"><h3>每日更新</h3>.*?</div>\n</div>\n\n<div class="footer">', out, re.S)
assert m9, "每日更新卡未找到"
out = out.replace(m9.group(0),
    '  <div class="card"><h3>每日更新</h3>\n'
    '    <div class="srcline"><b>更新频率</b><span>本页数据随交易日自动更新；官方维保比例数据为 T+1 发布，T 指交易日。</span></div>\n'
    '  </div>\n</div>\n\n<div class="footer">')

# c) footer 数据源行简化
out = out.replace("<div><b>数据源</b>中证数据（账户加权发布值）· iFinD EDB S016720337 · 橘子 juzi 000985.CSI</div>",
                  "<div><b>数据源</b>中证数据 · 同花顺 iFinD</div>")

# 3.11) 2026-12-06 改版：卡片行重排 + 面板合并 + footer 删除
# a) 页头副标题去掉（官方值 T-1）
out = out.replace("'（官方值 T-1）｜样本区间 ", "'｜样本区间 ")

# b) 右卡：hint 改同花顺公布值；Kv 行重排
out = out.replace("'官网公布值（'+K.official_date+'）· 账户加权'", "'官方公布值 · 收盘值 · 非实时'")
out = out.replace("全样本分位 '+K.pct_all.toFixed(1)+'%</span>'", "2015年7月以来分位 '+K.pct_all.toFixed(1)+'%</span>'")
_old_offkv = """ kv('指数较前一交易日', '<span class="'+cls(K.ret)+'">'+fmt(K.ret,2,true)+'%</span>')+
 kv('比例较期间均值', '<span class="'+cls(K.vs_mean)+'">'+fmt(K.vs_mean,2,true)+' pp</span>')+
 kv('距 290% 过热线', K.to_290.toFixed(2)+' pp')+
 kv('距 230% 底部线', K.to_230.toFixed(2)+' pp')+
 kv('全样本分位 / 2018起分位', K.pct_all.toFixed(1)+'% / '+K.pct_2018.toFixed(1)+'%')+
 kv('数据状态', '<span class="tag">已对齐 T-1</span>');"""
_new_offkv = """ kv('中证全指当日涨跌幅', '<span class="'+cls(K.ret)+'">'+fmt(K.ret,2,true)+'%</span>')+
 kv('历史分位数（2015年以来）', K.pct_all.toFixed(1)+'%');"""
assert _old_offkv in out, "offKv 块未找到"
out = out.replace(_old_offkv, _new_offkv)

# c) estModel 行（HTML + JS）删除
out = out.replace('\n      <span class="muted" id="estModel" style="font-size:11px"></span>', "")
out = out.replace(" document.getElementById('estModel').textContent=M.formula+'　R²='+M.r2_250.toFixed(4);\n", "")

# d) 页签减为 4 个
out = out.replace("['总览','阈值信号','前瞻检验','资金面联动','最近明细','口径与来源']",
                  "['总览','阈值信号','前瞻检验','资金面联动']")

# e) 总览删「分阶段区间统计」卡
mst = re.search(r'  <div class="card"><h3>分阶段区间统计</h3>.*?id="t_stats"></div></div>\n', out, re.S)
assert mst, "分阶段区间统计卡未找到"
out = out.replace(mst.group(0), "")

# f) p4（最近明细）/ p5（口径与来源）内容移入 p0 末尾，面板壳删除
i0 = out.find('<div class="panel on" id="p0">')
i1 = out.find('<div class="panel" id="p1">')
i4 = out.find('<div class="panel" id="p4">')
i5 = out.find('<div class="panel" id="p5">')
ifoot = out.find('<div class="footer">')
assert 0 < i0 < i1 < i4 < i5 < ifoot, "面板边界异常"
seg0 = out[i0:i1]
seg4 = out[i4:i5]
seg5 = out[i5:ifoot]
inner4 = seg4[seg4.find('>') + 1:seg4.rfind('</div>')]
inner5 = seg5[seg5.find('>') + 1:seg5.rfind('</div>')]
out = out.replace(seg4, "").replace(seg5, "")
at = seg0.rfind('</div>')
out = out.replace(seg0, seg0[:at] + inner4.rstrip() + '\n' + inner5.rstrip() + '\n  ' + seg0[at:])

# g) footer 整块删除（保留 wrap 收尾 </div>）
jf = out.find('<div class="footer">')
assert jf > 0, "footer 未找到"
jscript = out.find('<script', jf)  # 兼容 <script src=...> 外链形态
segf = out[jf:jscript]
assert segf.endswith('</div>\n\n'), "footer 尾部结构异常"
out = out[:jf] + '</div>\n\n' + out[jscript:]

# h) footLine 顶层渲染语句删除（容器已删，防 null 崩溃）
mf = re.search(r"document\.getElementById\('footLine'\)\.textContent=.*?';\n", out, re.S)
assert mf, "footLine 渲染语句未找到"
out = out.replace(mf.group(0), "")

# i) t_stats 顶层渲染语句删除（分阶段区间统计卡已删）
mt = re.search(r"document\.getElementById\('t_stats'\)\.innerHTML=tbl\(.*?s\.corr_level\.toFixed\(3\),s\.corr_change\.toFixed\(4\)\];\}\)\);\n", out, re.S)
assert mt, "t_stats 渲染语句未找到"
out = out.replace(mt.group(0), "")

# 3.12) 2026-12-06 二轮微调：副标题顺序 / 右卡 delta 日期化
# a) 静态副标题：实时推算日期提前，去掉「数据截至」
_old_hdr = """ '数据截至 '+K.official_date+'｜样本区间 '+K.first_date+' ~ '+K.official_date+
 '｜'+K.n_days.toLocaleString()+' 个交易日｜'+(E?('实时推算 '+E.date):'无实时推算');"""
_new_hdr = """ '实时推算 '+(E?E.date:'—')+'｜样本区间 '+K.first_date+' ~ '+(E?E.date:K.official_date)+
 '｜'+K.n_days.toLocaleString()+' 个交易日';"""
assert _old_hdr in out, "静态 hdrSub 未找到"
out = out.replace(_old_hdr, _new_hdr)

# b) 右卡 delta：日期前置标明哪一天 + 交代官方口径；灰色分位后缀删除
_old_od = """'<span class="'+cls(K.dwb)+'">较前一交易日 '+fmt(K.dwb,2,true)+' pp</span>'"""
_new_od = """'<span class="'+cls(K.dwb)+'">'+K.official_date+' 收盘 · 官方公布值 · 较前一交易日 '+fmt(K.dwb,2,true)+' pp</span>'"""
assert _old_od in out, "offDelta 未找到"
out = out.replace(_old_od, _new_od)
_old_tail = """'+\n '　<span class="muted" style="font-weight:400">2015年7月以来分位 '+K.pct_all.toFixed(1)+'%</span>';"""
_new_tail = """';"""
assert _old_tail in out, "offDelta 分位后缀未找到"
out = out.replace(_old_tail, _new_tail)

# d) 总览四张迷你卡（期间均值/最高/最低/日变化相关性）：标签做成与页签同规格的蓝底徽章
_old_lab = """'<div class="mini"><div class="lab">'+x[0]+'</div><div class="val" '+"""
_new_lab = """'<div class="mini"><div class="lab" style="display:inline-block;background:#2f47a8;color:#fff;font-size:13px;font-weight:600;padding:3px 12px;border-radius:8px">'+x[0]+'</div><div class="val" '+"""
assert _old_lab in out, "mini4 lab 未找到"
out = out.replace(_old_lab, _new_lab)

# e) 总览主图标题与图例：去掉双轴表述
out = out.replace("比例 × 中证全指（双轴，刻度各自独立）", "全市场两融维保比例与中证全指走势对比")
out = out.replace("红＝平均维持担保比例（左轴）；蓝＝中证全指 000985.CSI（右轴）。阴影为 290/230 阈值区，可缩放。",
                  "红线＝全市场两融维保比例；蓝线＝中证全指 000985.CSI。阴影为 290/230 阈值区，可缩放。")

# f) 主图：删 20 日均线；红/绿加深
out = out.replace("legend:{data:['维持担保比例','中证全指','20日均线'],top:4,",
                  "legend:{data:['维持担保比例','中证全指'],top:4,")
_m20 = re.search(r",\n   \{name:'20日均线'.*?itemStyle:\{color:'#9aa8d8'\}\}\n  \]\},true\);", out, re.S)
assert _m20, "20日均线 series 未找到"
out = out.replace(_m20.group(0), "\n  ]},true);")
_old_red = """   {name:'维持担保比例',type:'line',data:S.wb,yAxisIndex:0,showSymbol:false,sampling:'lttb',
    lineStyle:{color:RED,width:1.6},itemStyle:{color:RED},"""
_new_red = """   {name:'维持担保比例',type:'line',data:S.wb,yAxisIndex:0,showSymbol:false,sampling:'lttb',
    lineStyle:{color:'#b91c1c',width:1.8},itemStyle:{color:'#b91c1c'},"""
assert _old_red in out, "主图红线未找到"
out = out.replace(_old_red, _new_red)
out = out.replace("{yAxis:230,label:{formatter:'230 底部',color:GREEN},lineStyle:{color:GREEN,type:'dashed'}}]:[];",
                  "{yAxis:230,label:{formatter:'230 底部',color:'#087a44'},lineStyle:{color:'#087a44',type:'dashed'}}]:[];")
out = out.replace("{yAxis:210},{yAxis:230,itemStyle:{color:'rgba(10,157,88,.07)'}}", "{yAxis:210},{yAxis:230,itemStyle:{color:'rgba(8,122,68,.12)'}}")

# g) mini4 移入右卡空白区（2×2）；迷你卡改浅描边
_old_m4 = """<table class="kv" id="offKv"></table>
  </div>
</div>

<div class="grid4" id="mini4"></div>"""
_new_m4 = """<table class="kv" id="offKv"></table>
    <div class="grid4" id="mini4" style="grid-template-columns:1fr 1fr;margin-top:30px"></div>
  </div>
</div>"""
assert _old_m4 in out, "mini4 容器未找到"
out = out.replace(_old_m4, _new_m4)
out = out.replace("""'<div class="mini"><div class="lab" style=""",
                  """'<div class="mini" style="border:1px solid #eef1f8;box-shadow:none"><div class="lab" style=""")

# i) 迷你卡文案：区间说明/最高值/最低值/相关性副标
out = out.replace("['期间均值',K.mean_all.toFixed(2)+'%','2015-07-29 起全样本']",
                  "['期间均值',K.mean_all.toFixed(2)+'%','2015/7/29至最新收盘日']")
out = out.replace("['期间最高',K.max.toFixed(2)+'%',K.max_date]",
                  "['期间最高值',K.max.toFixed(2)+'%',K.max_date]")
out = out.replace("['期间最低',K.min.toFixed(2)+'%',K.min_date]",
                  "['期间最低值',K.min.toFixed(2)+'%',K.min_date]")
out = out.replace("['日变化相关性',K.corr_change.toFixed(4),'Δ维保 vs 指数日收益']",
                  "['日变化相关性',K.corr_change.toFixed(4),'中证全指日收益率']")

# 3.13) 2026-12-22 迷你卡扩为 2×3：新增「当日融资净买入」「近5日融资净买入」（juzi 个股聚合口径）
#       数据字段 K.mnb_last / mnb_date / mnb_5d / mnb_20d 由 update_data.py 合并 margin_agg.json 产出
_m4block = re.search(r"document\.getElementById\('mini4'\)\.innerHTML = \[.*?\.join\(''\);", out, re.S)
assert _m4block, "mini4 渲染块未找到"
_m4new = """var mnbFmt=function(v){return (v==null)?'—':((v>0?'+':'')+v.toFixed(1)+' 亿');};
document.getElementById('mini4').innerHTML = [
 ['期间均值',K.mean_all.toFixed(2)+'%','2015/7/29至最新收盘日'],
 ['期间最高值',K.max.toFixed(2)+'%',K.max_date],
 ['期间最低值',K.min.toFixed(2)+'%',K.min_date],
 ['日变化相关性',K.corr_change.toFixed(4),'中证全指日收益率'],
 ['当日融资净买入',mnbFmt(K.mnb_last),(K.mnb_date||'—')+' 收盘 · juzi个股口径'],
 ['近5日融资净买入',mnbFmt(K.mnb_5d),'近20日累计 '+mnbFmt(K.mnb_20d)]
].map(function(x,i){var pos=(i>=4&&x[1].charAt(0)==='+'),neg=(i>=4&&x[1].charAt(0)==='-');
 return '<div class="mini" style="border:1px solid #eef1f8;box-shadow:none"><div class="lab" style="display:inline-block;background:#2f47a8;color:#fff;font-size:13px;font-weight:600;padding:3px 12px;border-radius:8px">'+x[0]+'</div><div class="val" '+
  ((i===1||pos)?'style="color:#d92b2b"':((i===2||neg)?'style="color:#0a9d58"':''))+'>'+x[1]+'</div><div class="ext">'+x[2]+'</div></div>';}).join('');"""
out = out.replace(_m4block.group(0), _m4new)
assert "mnbFmt" in out and "当日融资净买入" in out, "mini4 净买入卡注入失败"

# j) 页头副标题：数据区间 起止日期（斜杠无前导零），累计N个交易日（无千分位逗号）
#    fd() 定义必须与调用一同注入，且整句带 assert——此前靠二次锚点插入，前缀一变即静默失配（2026-12-06 右卡空白事故）
_old_hdr2 = """document.getElementById('hdrSub').textContent =
 '实时推算 '+(E?E.date:'—')+'｜样本区间 '+K.first_date+' ~ '+(E?E.date:K.official_date)+
 '｜'+K.n_days.toLocaleString()+' 个交易日';"""
_new_hdr2 = """function fd(d){var p=d.split('-');return +p[0]+'/'+(+p[1])+'/'+(+p[2]);}
document.getElementById('hdrSub').textContent =
 '数据区间：'+fd(K.first_date)+'-'+fd(E?E.date:K.official_date)+'，累计'+K.n_days+'个交易日';"""
assert _old_hdr2 in out, "静态 hdrSub v2 未找到"
out = out.replace(_old_hdr2, _new_hdr2)
out = out.replace("低' + K.to_290.toFixed(2) + ' pp</span>'", "低' + K.to_290.toFixed(2) + '个百分点</span>'")
out = out.replace("高' + K.to_230.toFixed(2) + ' pp</span>'", "高' + K.to_230.toFixed(2) + '个百分点</span>'")

# k) 「融资余额」→「融资融券余额」（口径一致性：维保比例含融券）；明细表头「全样本分位」→「分位数」
out = out.replace("维保比例 × 融资余额（沪深京三市）", "两融维保比例 VS 全市场融资融券余额")
out = out.replace("左轴维保比例，右轴融资余额（亿元）。", "左轴维保比例，右轴融资融券余额（亿元）。")
out = out.replace("legend:{data:['维持担保比例','融资余额'],top:4", "legend:{data:['维持担保比例','融资融券余额'],top:4")
out = out.replace("name:'融资余额 亿'", "name:'融资融券余额 亿'")
out = out.replace("{name:'融资余额',type:'line',data:S.bal_yi", "{name:'融资融券余额',type:'line',data:S.bal_yi")
out = out.replace("'融资余额(亿)','全样本分位'", "'融资融券余额(亿)','分位数'")

# c) 情景输入 recalc() 的标签与新口径对齐
_old_rc = """ document.getElementById('estDelta').innerHTML='<span class="'+cls(dw)+'">较基准 '+fmt(dw,2,true)+' pp</span>'+
   '';
 document.getElementById('estKv').innerHTML=
   kv('中证全指（'+E.date+' 收盘）',v.toFixed(2))+
   kv('较基准收盘 '+E.csi_prev_close.toFixed(2),'<span class="'+cls(r)+'">'+fmt(r,2,true)+'%</span>')+
   kv('上证指数 / 沪深300',(E.sh_close?E.sh_close.toFixed(2):'—')+' / '+(E.hs300_close?E.hs300_close.toFixed(2):'—'))+
   kv('基准官方维保（'+E.base_date+'）',E.base_wb.toFixed(2)+'%')+
   kv('全样本 β 口径推算',(E.base_wb+M.alpha_all+M.beta_all*r).toFixed(2)+'%')+
   
   kv('行情时间',E.date+'（'+E.fetched_at+'）');"""
_new_rc = """ document.getElementById('estDelta').innerHTML='<span class="'+cls(dw)+'">较昨日收盘推算 '+fmt(dw,2,true)+' pp</span>';
 document.getElementById('estKv').innerHTML=
   kv('中证全指（情景输入）',v.toFixed(2))+
   kv('中证全指较昨收涨跌幅','<span class="'+cls(r)+'">'+fmt(r,2,true)+'%</span>')+
   kv('前一交易日两融维持担保比例',E.base_wb.toFixed(2)+'%');"""
assert _old_rc in out, "recalc 旧块未找到"
out = out.replace(_old_rc, _new_rc)

# 4) 注入盘中实时模块（官方缺口自动衔接版）
LIVE = r"""
<script>
/* ===== 盘中实时推算 · 官方缺口自动衔接 · 数据源 腾讯行情 qt.gtimg.cn（script 标签直连） ===== */
(function(){
  var M = DATA.model, S = DATA.series, K = DATA.kpi;
  var N = S.dates.length;
  var baseWb = S.wb[N-1], baseDate = S.dates[N-1];

  function bjt(){ var d = new Date();
    return new Date(d.getTime() + (d.getTimezoneOffset() + 480) * 60000); }
  function tradingNow(){ var d = bjt(), t = d.getHours()*60 + d.getMinutes();
    return d.getDay() >= 1 && d.getDay() <= 5 && t >= 9*60+15 && t <= 15*60+10; }

  function setStat(){}

  /* 官方基准缺口衔接：
     - 昨收 == 内嵌序列最新收盘 → 官方基准即昨收（T+1 已对齐），无缺口；
     - 否则昨收是 baseDate 之后某交易日的收盘：用「昨收/基准日收盘」的指数涨幅
       做一次模型衔接；缺口 >1 个交易日（服务端多日未更新）时合并衔接。 */
  function chainBase(prev, qdate){
    var tol = 0.02;
    if (S.csi[N-1] && Math.abs(prev - S.csi[N-1]) < tol)
      return { wb: baseWb, gap: 0, note: '无缺口（官方基准即昨收）' };
    var rAll = (prev / S.csi[N-1] - 1) * 100;
    var dAll = M.alpha_250 + M.beta_250 * rAll;
    var dd = Math.round((new Date(qdate) - new Date(baseDate)) / 86400000);
    if (dd <= 4)  /* 常态：官方 T+1 未发布，缺 1 个交易日 */
      return { wb: baseWb + dAll, gap: 1,
               note: '缺口 ' + baseDate + ' → 昨收，已按模型衔接（Δ ' + fmt(dAll,2,true) + ' pp）' };
    return { wb: baseWb + dAll, gap: dd,
             note: '服务端数据滞后 ' + dd + ' 天，多日合并衔接' };
  }

  function render(q){
    var r = (q.csi / q.prev - 1) * 100;
    var cb = chainBase(q.prev, q.date);
    var dw = M.alpha_250 + M.beta_250 * r, wb = cb.wb + dw;
    var inT = tradingNow();
    document.getElementById('estVal').textContent = wb.toFixed(2);
    document.getElementById('estDelta').innerHTML =
      '<span class="' + cls(dw) + '">较昨日收盘推算 ' + fmt(dw,2,true) + ' pp</span>';
    document.getElementById('estKv').innerHTML =
      kv('中证全指（实时 ' + q.t + '）', q.csi.toFixed(2)) +
      kv('中证全指实时涨跌幅', '<span class="' + cls(r) + '">' + fmt(r,2,true) + '%</span>') +
      kv('前一交易日两融维持担保比例', baseWb.toFixed(2) + '%') +
      kv('实时维保比例较2015年以来历史均值', '<span class="' + cls(wb - K.mean_all) + '">' + fmt(wb - K.mean_all, 2, true) + ' pp</span>') +
      kv('<span style="color:#d93025;font-weight:700">距290%市场过热线</span>', '<span style="color:#d93025;font-weight:700">低' + K.to_290.toFixed(2) + '个百分点</span>') +
      kv('<span style="color:#d93025;font-weight:700">距230%市场底部线</span>', '<span style="color:#d93025;font-weight:700">高' + K.to_230.toFixed(2) + '个百分点</span>') +
      kv('推算模型', 'Δ市场两融平均维持担保比例(%) = ' + M.alpha_250.toFixed(4) + ' + ' + M.beta_250.toFixed(4) + ' × 中证全指日涨跌幅(%)') +
      kv('数据来源', '中证数据 · 同花顺 · 腾讯行情 https://qt.gtimg.cn/q=sh000985,sh000001');
    var h = document.getElementById('estHint');
    if (h) h.textContent = (inT ? '盘中实时推算' : '实时行情推算') +
      ' · 官方值待 T+1 发布' + (cb.gap > 1 ? ' · 官方数据滞后' : '');
    function fd(d){var p=d.split('-');return +p[0]+'/'+(+p[1])+'/'+(+p[2]);}
    document.getElementById('hdrSub').textContent =
      '数据区间：' + fd(S.dates[0]) + '-' + fd(q.date) + '，累计' + N + '个交易日';
    setStat();
  }

  function live(){
    var s = document.createElement('script');
    s.src = 'https://qt.gtimg.cn/q=sh000001,sh000985&r=' + Math.random();
    s.onload = function(){
      try {
        var csi = window.v_sh000985, sh = window.v_sh000001;
        if (!csi) throw new Error('no data');
        var fc = csi.split('~'), fs = sh ? sh.split('~') : null;
        var t = fc[30];
        if (!t || t.length < 14) throw new Error('bad ts');
        render({ csi: parseFloat(fc[3]), prev: parseFloat(fc[4]),
                 t: t.slice(8,10) + ':' + t.slice(10,12) + ':' + t.slice(12,14),
                 date: t.slice(0,4) + '-' + t.slice(4,6) + '-' + t.slice(6,8),
                 sh: fs ? parseFloat(fs[3]) : NaN });
      } catch(e){ setStat('行情解析失败，将自动重试', false); }
      document.head.removeChild(s);
    };
    s.onerror = function(){ setStat('行情连接失败，将自动重试', false);
      if (s.parentNode) s.parentNode.removeChild(s); };
    document.head.appendChild(s);
  }

  live();
  setInterval(function(){ if (tradingNow()) live(); }, 15000);
  setInterval(live, 60000);  /* 非盘中降频轮询，显示最新收盘快照 */
})();
</script>
"""
out = out.replace("</body></html>", LIVE + "\n</body></html>")

io.open("index.html", "w", encoding="utf-8").write(out)
print("index.html:", len(out), "bytes; data.js:", len(data_js) or "(保留现有)")
