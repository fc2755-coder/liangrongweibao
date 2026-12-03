#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性构建：WorkBuddy 页面源码 → 静态站点（index.html + data.js）"""
import io
import re

SRC = "两融维保比例跟踪看板.html"

html = io.open(SRC, encoding="utf-8").read()

# 1) 提取 DATA → data.js（已存在则保留，其内容可能已被 update_data.py 更新）
import os
m = re.search(r"var DATA = (\{.*?\});\n", html, re.S)
data_js = ""
if not os.path.exists("data.js"):
    data_js = "var DATA = " + m.group(1) + ";\n"
    io.open("data.js", "w", encoding="utf-8").write(data_js)

# 2) 先在原始文本上完成锚点替换（依赖未清洗的属性做定位）：
#    去掉 inject.js、去掉内嵌 DATA 行、在应用脚本前挂 data.js
out = html
out = out.replace('<script data-page-node-id="an4m06X4pRFAn6FWLWGxi6" src="/page/page_comm/inject.js"></script>\n', "")
out = out.replace(m.group(0), "")
out = out.replace(
    '<script data-page-node-id="4gP0F9SLT2q9fJdVC7ikZV" data-pnid-children="Hptee5hPkje9fSCotuxgjO">',
    '<script src="data.js"></script>\n<script>', 1)

# 3) 清洗宿主属性
out = re.sub(r'\s*data-page-node-id="[^"]*"', "", out)
out = re.sub(r'\s*data-pnid-children="[^"]*"', "", out)
out = re.sub(r"<!--pnid:[^>]*-->", "", out)

# 3.5) 卡片命名：左「实时推算维持担保比例」/ 右「官网公布平均维持担保比例」
TITLES = [
    ("<h3>盘后推算维持担保比例", "<h3>实时推算维持担保比例"),
    ('<h3>最新平均维持担保比例 <span class="tag">官网公布值</span>',
     '<h3>官网公布平均维持担保比例 <span class="tag">官网公布值</span>'),
    ("'盘后推算 '+E.date):'无盘后推算'", "'实时推算 '+E.date):'无实时推算'"),
    ("'弹性模型推算 · 官方值待 T+1 发布'", "'实时推算 · 官方值待 T+1 发布'"),
    ("/* ---------- 盘后推算（可交互） ---------- */",
     "/* ---------- 实时推算（可交互情景假设） ---------- */"),
    ("<b>盘后推算</b>", "<b>实时推算</b>"),
    ("'当前无最新盘后行情，未提供推算值。'", "'当前无行情数据，未提供推算值。'"),
]
for old, new in TITLES:
    out = out.replace(old, new)

# 5) 注入盘中实时模块（置于 </body> 前）
LIVE = r"""
<script>
/* ===== 盘中实时推算 · 数据源 腾讯行情 qt.gtimg.cn（script 标签直连，无跨域） ===== */
(function(){
  var M = DATA.model, S = DATA.series;
  var baseWb = S.wb[S.wb.length-1], baseDate = S.dates[S.dates.length-1];
  var stat = document.createElement('div');
  stat.style.cssText = 'font-size:12px;margin-top:10px;font-weight:700;color:#5b6785';
  var estModel = document.getElementById('estModel');
  if (estModel) estModel.parentNode.appendChild(stat);

  function bjt(){ var d = new Date();
    return new Date(d.getTime() + (d.getTimezoneOffset() + 480) * 60000); }
  function tradingNow(){ var d = bjt(), t = d.getHours()*60 + d.getMinutes();
    return d.getDay() >= 1 && d.getDay() <= 5 && t >= 9*60+15 && t <= 15*60+10; }

  function setStat(txt, live){ stat.innerHTML = (live ?
      '<span style="color:#0a9d58">● 实时</span> ' :
      '<span style="color:#8792a8">○ 行情</span> ') + txt; }

  function render(q){
    var r = (q.csi / q.prev - 1) * 100;
    var dw = M.alpha_250 + M.beta_250 * r, wb = baseWb + dw;
    var inT = tradingNow();
    document.getElementById('estVal').textContent = wb.toFixed(2);
    document.getElementById('estDelta').innerHTML =
      '<span class="' + cls(dw) + '">较官方基准 ' + fmt(dw,2,true) + ' pp</span>' +
      '　<span class="muted" style="font-weight:400">±1σ ' + (wb - M.rmse_250).toFixed(2) +
      '~' + (wb + M.rmse_250).toFixed(2) + '%</span>';
    document.getElementById('estKv').innerHTML =
      kv('中证全指（实时 ' + q.t + '）', q.csi.toFixed(2)) +
      kv('较昨收 ' + q.prev.toFixed(2), '<span class="' + cls(r) + '">' + fmt(r,2,true) + '%</span>') +
      kv('上证指数（实时）', q.sh.toFixed(2)) +
      kv('基准官方维保（' + baseDate + '）', baseWb.toFixed(2) + '%') +
      kv('推算模型', 'Δ维保 = ' + M.alpha_250.toFixed(4) + ' + ' + M.beta_250.toFixed(4) + ' × 涨跌幅') +
      kv('数据来源', '腾讯行情 qt.gtimg.cn' + (inT ? ' · 盘中自动刷新' : ''));
    var h = document.getElementById('estHint');
    if (h) h.textContent = inT ? '盘中实时推算 · 官方值待 T+1 发布' : '实时行情推算 · 官方值待 T+1 发布';
    setStat(q.t + ' · 中证全指 ' + q.csi.toFixed(2) + '（' + fmt(r,2,true) + '%）· 每15秒刷新', inT);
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
        render({ csi: parseFloat(fc[3]), prev: parseFloat(fc[4]),
                 t: t.slice(8,10) + ':' + t.slice(10,12) + ':' + t.slice(12,14),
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
print("index.html:", len(out), "bytes; data.js:", len(data_js), "bytes")
