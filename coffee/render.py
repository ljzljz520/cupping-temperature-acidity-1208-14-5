"""把管道结果渲染为单文件交互对照图。

输出 HTML 内嵌全部聚合数据与原生 JS：温区折线（缺样温段断开、
显式标注无观测）、总表/标准化对照、点击温区下钻、Kitagawa
方向反转归因、偏酸批次检出与控温试饮面板。
"""
import json

from . import config as C

TIER_ORDER = list(C.TIERS)
TIER_X = {"cold": 1, "mid": 2, "hot": 3}


def build_payload(artifacts):
    payload = {
        "meta": {
            "blind_delta": C.BLIND_DELTA,
            "calib_tol": C.CALIB_TOL,
            "tier_cn": C.TIER_CN,
            "tier_bounds": {t: list(b) for t, b in zip(C.TIERS, C.TIER_BOUNDS)},
            "tier_center": C.TIER_CENTER,
            "valid_window": list(C.VALID_WINDOW),
            "detect_min": C.DETECT_MIN,
            "rebrew_tol": C.REBREW_ACID_TOL,
            "anti_cheat_max_false": C.ANTI_CHEAT_MAX_FALSE,
            "click_p95_budget": C.CLICK_P95_BUDGET_MS,
        },
        "clean": artifacts["clean"],
        "datasets": [],
        "control": artifacts["control"],
        "checks": artifacts["checks"],
        "detection": artifacts["detection"],
    }
    for res in artifacts["results"]:
        slim = {k: v for k, v in res.items() if k != "cells"}
        slim["cells"] = res["cells"]
        payload["datasets"].append(slim)
    if artifacts.get("review"):
        payload["review"] = artifacts["review"]
        payload["tracks"] = artifacts["track_summary"]
        payload["track_meta"] = {
            "n_tracks": len(artifacts["track_summary"]),
            "workers": C.TRACK_WORKERS,
            "track_seconds": C.TRACK_SECONDS,
            "click_p95_ms": artifacts["click_latency"]["p95_ms"],
        }
    return payload


def render(artifacts, out_path):
    payload = build_payload(artifacts)
    data_json = json.dumps(payload, ensure_ascii=False)
    html = _TEMPLATE.replace("__DATA__", data_json)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(html)
    return out_path


_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>杯温 × 酸感交互对照（盲杯标定）</title>
<style>
  :root { --hi:#c0392b; --lo:#2471a3; --mut:#7f8c8d; --bg:#f7f8fa;
          --line:#dfe4ea; --ok:#1e8449; --warn:#b9770e; --bad:#922b21; }
  * { box-sizing: border-box; }
  body { margin:0; font-family: "PingFang SC","Microsoft YaHei",system-ui,sans-serif;
         background:var(--bg); color:#1c2833; }
  header { padding:16px 24px 8px; }
  h1 { font-size:19px; margin:0 0 4px; }
  .sub { color:var(--mut); font-size:12.5px; }
  .tabs { display:flex; gap:8px; padding:12px 24px 0; flex-wrap:wrap; }
  .tab { border:1px solid var(--line); background:#fff; border-radius:8px 8px 0 0;
         padding:8px 16px; cursor:pointer; font-size:14px; }
  .tab.active { border-bottom-color:#fff; font-weight:600; }
  main { padding:0 24px 28px; }
  .grid { display:grid; grid-template-columns: minmax(420px,1.5fr) minmax(300px,1fr);
          gap:16px; }
  .card { background:#fff; border:1px solid var(--line); border-radius:10px;
          padding:16px; margin-top:14px; }
  .card h2 { font-size:14.5px; margin:0 0 10px; }
  svg { width:100%; height:360px; display:block; }
  .legend { display:flex; gap:18px; font-size:12.5px; margin-top:6px; }
  .dot { display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:5px; }
  .kv { display:grid; grid-template-columns: 1fr auto; gap:6px 14px; font-size:13px; }
  .kv b { font-variant-numeric: tabular-nums; }
  .pill { display:inline-block; padding:2px 9px; border-radius:999px; font-size:12px; }
  .pill.flip { background:#fdebd0; color:var(--warn); }
  .pill.same { background:#e8f8f0; color:var(--ok); }
  .pill.none { background:#ececec; color:var(--mut); }
  table { width:100%; border-collapse:collapse; font-size:12.5px; }
  th,td { padding:7px 8px; border-bottom:1px solid var(--line); text-align:right;
          font-variant-numeric:tabular-nums; }
  th:first-child,td:first-child { text-align:left; }
  tr.drillable { cursor:pointer; }
  tr.drillable:hover { background:#f4f8fc; }
  tr.missing td { color:var(--mut); }
  .bar { height:10px; border-radius:5px; display:inline-block; vertical-align:middle; }
  .bar.between { background:#d68910; }
  .bar.within { background:#1f77b4; }
  .banner { border-radius:8px; padding:10px 14px; font-size:13px; margin-top:10px; }
  .banner.detected { background:#fdedec; border:1px solid #f5b7b1; color:var(--bad); }
  .banner.clean { background:#eafaf1; border:1px solid #abebc6; color:var(--ok); }
  .banner.info { background:#eef2f7; border:1px solid var(--line); color:#34495e; }
  #drill { position:fixed; inset:0; background:rgba(0,0,0,.35); display:none;
           align-items:center; justify-content:center; z-index:9; }
  #drill .modal { background:#fff; border-radius:12px; padding:22px; width:min(560px,92vw); }
  #drill h3 { margin:0 0 10px; font-size:16px; }
  .close { float:right; cursor:pointer; color:var(--mut); font-size:18px; }
  .footnote { font-size:12px; color:var(--mut); margin-top:8px; line-height:1.6; }
  .axis-label { font-size:11.5px; fill:var(--mut); }
  .point { cursor:pointer; }
  .gap-label { font-size:11px; fill:var(--mut); }
  .tag { display:inline-block; padding:1px 7px; border-radius:6px; font-size:11px;
         background:#eef2f7; color:#34495e; margin-right:4px; }
  .tag.rebrew { background:#fdedec; color:var(--bad); }
  .tag.dilute { background:#f4ecf7; color:#6c3483; }
  .tag.loss { background:#fef9e7; color:var(--warn); }
  .tag.order { background:#eaf2f8; color:var(--lo); }
  .tag.ok { background:#e8f8f0; color:var(--ok); }
  #track-svg { height:300px; cursor:crosshair; }
  .track-line { stroke-width:1; fill:none; opacity:.85; }
  #locate-box { font-size:12.5px; font-variant-numeric:tabular-nums; min-height:22px; }
  .perf-good { color:var(--ok); font-weight:600; }
  .perf-bad { color:var(--bad); font-weight:600; }
</style>
</head>
<body>
<header>
  <h1>杯温 × 酸感交互对照图</h1>
  <div class="sub">实测杯均温归区 · 盲杯标定差值固定 +<span id="bd"></span> 分（高酸豆−低酸豆），
    核对容差 ±<span id="tol"></span> 分 · 缺样温段断开不外推</div>
</header>
<div class="tabs" id="tabs"></div>
<main>
  <div class="grid">
    <div>
      <div class="card">
        <h2>温区—酸感折线（点击任意数据点或表格行下钻）</h2>
        <svg id="chart" viewBox="0 0 640 360" preserveAspectRatio="xMidYMid meet"></svg>
        <div class="legend">
          <span><i class="dot" style="background:var(--hi)"></i>高酸豆</span>
          <span><i class="dot" style="background:var(--lo)"></i>低酸豆</span>
          <span><i class="dot" style="background:var(--mut)"></i>无观测（断开，不跨缺样区拟合）</span>
        </div>
      </div>
      <div class="card">
        <h2>方向反转归因（Kitagawa 分解：结构项 vs 区内酸感项）</h2>
        <div id="decomp"></div>
        <div class="footnote">组内权重（wh=该温区高酸杯数/高酸总杯数，wl 同理，各自跨温区归一）。
          结构项 = (wh−wl)×两豆均值中点，区内项 = (wh+wl)/2×区内高酸−低酸差值；
          两项之和逐分等于不分组总均值差。结构项与总表同向且压过区内项时，
          点击可回查具体由哪个温区驱动反转。</div>
      </div>
    </div>
    <div>
      <div class="card">
        <h2>总表与同温区构成对照</h2>
        <div class="kv" id="summary"></div>
      </div>
      <div class="card">
        <h2>分温区差值核对</h2>
        <table id="tier-table"><thead><tr>
          <th>温区（实测均温℃）</th><th>高酸 n</th><th>低酸 n</th>
          <th>高酸均值</th><th>低酸均值</th><th>Δ(高−低)</th>
        </tr></thead><tbody></tbody></table>
      </div>
      <div class="card" id="control-card">
        <h2>独立控温试饮（验证校正后真实酸差与边缘补测）</h2>
        <div id="control"></div>
      </div>
      <div class="card">
        <h2>400 万条测温记录清洗</h2>
        <div class="kv" id="clean-kv"></div>
      </div>
    </div>
  </div>
  <div class="card" id="batch-card"><h2>真偏酸批次检出</h2><div id="batch"></div></div>

  <div class="card" id="review-card">
    <h2>冲煮复盘单（顺壶号：出杯温 → 入口温 → 温区控制后酸感残差 → 复冲登记）</h2>
    <div id="review-banner"></div>
    <table id="review-table"><thead><tr>
      <th>壶号</th><th>杯数</th><th>出杯温℃</th><th>入口温℃</th>
      <th>入口温区</th><th>酸感均值</th><th>温区控制后残差</th>
      <th>标记</th><th>可执行冲煮建议</th>
    </tr></thead><tbody></tbody></table>
    <div class="footnote">复冲触发只认“控制完入口温区后的残差酸感偏差”：温度本身造成的偏差走
      温度处置（提出杯温/缩短端杯），不登记复冲；冲淡走溯源，不触发复冲。</div>
  </div>

  <div class="grid">
    <div class="card">
      <h2>同壶反作弊：只对调壶内各温区杯数分布（壶内真实差异不动）</h2>
      <table id="anticheat-table"><thead><tr>
        <th>壶号</th><th>温区结构</th><th>基准标准化 Δ</th>
        <th>置换最大漂移（级）</th><th>≤0.1 级假改善红线</th>
      </tr></thead><tbody></tbody></table>
      <div id="dilute-box" class="footnote"></div>
    </div>
    <div class="card">
      <h2>30 份已知失温归因（壶温不足 vs 桌边放凉，证据归原壶）</h2>
      <div id="heatloss-kv" class="kv"></div>
      <h2 style="margin-top:14px">上杯顺序混杂与封存换序试饮</h2>
      <div id="order-box"></div>
      <h2 style="margin-top:14px">真降温干预验证</h2>
      <div id="intervention-box"></div>
    </div>
  </div>

  <div class="card">
    <h2>四核多轨温度轨迹（120 段 · 点击任意轨迹定位原始采样点）</h2>
    <svg id="track-svg" viewBox="0 0 900 300" preserveAspectRatio="xMidYMid meet"></svg>
    <div id="locate-box" class="footnote">点击轨迹查看原始采样点…</div>
    <div id="track-perf" class="footnote"></div>
  </div>
</main>

<div id="drill"><div class="modal">
  <span class="close" onclick="closeDrill()">✕</span>
  <h3 id="drill-title"></h3>
  <div id="drill-body" class="kv"></div>
</div></div>

<script>
const DATA = __DATA__;
const TIERS = ["cold","mid","hot"];
const X = {cold:1, mid:2, hot:3};
let current = 0;

document.getElementById("bd").textContent = DATA.meta.blind_delta.toFixed(2);
document.getElementById("tol").textContent = DATA.meta.calib_tol.toFixed(2);

const TAB_NAMES = {group1:"盲杯记录①（高温/低温出杯比例对调）",
                   group2:"盲杯记录②（冷杯偏高酸·热杯偏低酸，热区缺高酸样）",
                   acid_batch:"真偏酸批次（同温区构成）",
                   control:"独立控温试饮"};

function fmt(v, d=2){ return v===null||v===undefined ? "—" : Number(v).toFixed(d); }
function ds(){ return DATA.datasets[current]; }

function renderTabs(){
  const el = document.getElementById("tabs");
  el.innerHTML = "";
  DATA.datasets.forEach((d,i)=>{
    const t = document.createElement("div");
    t.className = "tab" + (i===current?" active":"");
    t.textContent = TAB_NAMES[d.dataset] || d.dataset;
    t.onclick = ()=>{ current=i; renderAll(); };
    el.appendChild(t);
  });
}

function renderChart(){
  const svg = document.getElementById("chart");
  svg.innerHTML = "";
  const W=640,H=360, L=52,R=24,T=22,B=46;
  const pw=W-L-R, ph=H-T-B;
  const x = t => L + (X[t]-1)*(pw/2);
  const yMin=2.5, yMax=7.5;
  const y = v => T + (yMax-v)/(yMax-yMin)*ph;
  const NS="http://www.w3.org/2000/svg";
  const add=(name,attrs)=>{const e=document.createElementNS(NS,name);
    for(const k in attrs)e.setAttribute(k,attrs[k]); svg.appendChild(e); return e;};

  for(let g=3;g<=7;g++){
    add("line",{x1:L,x2:L+pw,y1:y(g),y2:y(g),stroke:"#eef0f3"});
    const t=add("text",{x:L-8,y:y(g)+4,"text-anchor":"end",class:"axis-label"});
    t.textContent=g.toFixed(1);
  }
  add("line",{x1:L,x2:L+pw,y1:T+ph,y2:T+ph,stroke:"#999"});
  add("line",{x1:L,x2:L,y1:T,y2:T+ph,stroke:"#999"});
  TIERS.forEach(t=>{
    const tx=add("text",{x:x(t),y:T+ph+20,"text-anchor":"middle",class:"axis-label"});
    tx.textContent = DATA.meta.tier_cn[t] +
      `（${DATA.meta.tier_bounds[t][0]}–${DATA.meta.tier_bounds[t][1]}℃）`;
  });
  const yl=add("text",{x:16,y:T+ph/2,"text-anchor":"middle",class:"axis-label",
    transform:`rotate(-90 16 ${T+ph/2})`});
  yl.textContent="酸感评分（分）";

  const d = ds();
  const series = {high:[], low:[]};
  TIERS.forEach(t=>{
    const c=d.cells[t];
    ["high","low"].forEach(b=>{
      const cell=c[b];
      if(cell.n>0){
        series[b].push({t, x:x(t), y:y(cell.mean), cell, tier:t});
      }
    });
  });
  const drawLine=(pts,color)=>{
    for(let i=0;i<pts.length-1;i++){
      const a=pts[i],b=pts[i+1];
      const adjacent = TIERS.indexOf(b.tier)-TIERS.indexOf(a.tier)===1;
      if(!adjacent) continue;  // 跨越缺样温段：断开，绝不拟合拉直
      add("line",{x1:a.x,y1:a.y,x2:b.x,y2:b.y,
        stroke:color,"stroke-width":2.2});
    }
  };
  drawLine(series.high,"var(--hi)");
  drawLine(series.low,"var(--lo)");

  const allPts=[...series.high.map(p=>({...p,bean:"high"})),
                ...series.low.map(p=>({...p,bean:"low"}))];
  allPts.forEach(p=>{
    const c=p.cell;
    if(c.se!==null){
      add("line",{x1:p.x,x2:p.x,y1:y(c.mean-1.96*c.se),y2:y(c.mean+1.96*c.se),
        stroke:p.bean==="high"?"var(--hi)":"var(--lo)","stroke-width":1.1,opacity:.65});
    }
    const circ=add("circle",{cx:p.x,cy:p.y,r:5.5,class:"point",
      fill:p.bean==="high"?"var(--hi)":"var(--lo)",stroke:"#fff","stroke-width":1.5});
    circ.addEventListener("click",()=>openDrill(p.tier));
  });

  // 缺样温段：竖向断点线 + 逐豆“无观测”标记，不参与任何连线
  d.missing.forEach(t=>{
    const gx=x(t);
    add("line",{x1:gx,x2:gx,y1:T,y2:T+ph,stroke:"var(--mut)",
      "stroke-width":1.2,"stroke-dasharray":"4 5"});
    ["high","low"].forEach(b=>{
      if(d.cells[t][b].n===0){
        const gy = b==="high" ? T+34 : T+52;
        add("line",{x1:gx-7,x2:gx+7,y1:gy-7,y2:gy+7,
          stroke:"var(--mut)","stroke-width":1.6});
        add("line",{x1:gx-7,x2:gx+7,y1:gy+7,y2:gy-7,
          stroke:"var(--mut)","stroke-width":1.6});
        const lbl=add("text",{x:gx+12,y:gy+4,class:"gap-label"});
        lbl.textContent = `${DATA.meta.tier_cn[t]}·${b==="high"?"高酸":"低酸"}豆无观测`;
      }
    });
  });
}

function renderSummary(){
  const d=ds();
  const r=d.raw, s=d.standardized;
  const flip = d.flip;
  const pill = flip
    ? '<span class="pill flip">总均值方向已翻面</span>'
    : '<span class="pill same">总均值与区内同向</span>';
  const rows = [
    ["共同可测温段", d.support.map(t=>DATA.meta.tier_cn[t]).join("、") || "无"],
    ["缺样温段", d.missing.length ? d.missing.map(t=>DATA.meta.tier_cn[t]).join("、") : "无"],
    ["不分组总均值 Δ（高−低）", `<b>${fmt(r.delta,3)}</b> ${pill}`],
    ["　高酸豆总均值 / 低酸豆", `${fmt(r.mean_high)} / ${fmt(r.mean_low)}`],
    ["同温区构成标准化 Δ", `<b>${fmt(s.delta,3)}</b>（SE ${fmt(s.se,3)}）`],
    ["盲样标定 Δ", `${DATA.meta.blind_delta.toFixed(2)} ± ${DATA.meta.calib_tol.toFixed(2)}`],
    ["结构项合计 / 区内项合计",
      `<b style="color:${d.between_total*r.delta>0?'var(--warn)':'inherit'}">${fmt(d.between_total,3)}</b> / ${fmt(d.within_total,3)}`],
  ];
  document.getElementById("summary").innerHTML =
    rows.map(([k,v])=>`<div>${k}</div><div>${v}</div>`).join("");
}

function renderTierTable(){
  const d=ds();
  const tb=document.querySelector("#tier-table tbody");
  tb.innerHTML="";
  TIERS.forEach(t=>{
    const c=d.cells[t], h=c.high, l=c.low;
    const tr=document.createElement("tr");
    if(h.n===0||l.n===0){
      tr.className="missing";
      tr.innerHTML=`<td>${DATA.meta.tier_cn[t]}（${DATA.meta.tier_center[t]}℃）</td>
        <td>${h.n||'<span class="pill none">无观测</span>'}</td>
        <td>${l.n||'<span class="pill none">无观测</span>'}</td>
        <td>${fmt(h.mean)}</td><td>${fmt(l.mean)}</td><td>—</td>`;
    } else {
      tr.className="drillable";
      const delta=h.mean-l.mean;
      const within = Math.abs(delta-DATA.meta.blind_delta)<=DATA.meta.calib_tol;
      tr.innerHTML=`<td>${DATA.meta.tier_cn[t]}（${fmt((h.temp_mean+l.temp_mean)/2,1)}℃）</td>
        <td>${h.n}</td><td>${l.n}</td>
        <td>${fmt(h.mean)}</td><td>${fmt(l.mean)}</td>
        <td style="color:${within?'var(--ok)':'var(--bad)'}">${fmt(delta,3)}</td>`;
      tr.onclick=()=>openDrill(t);
    }
    tb.appendChild(tr);
  });
}

function renderDecomp(){
  const d=ds();
  const maxAbs=Math.max(...d.decomposition.flatMap(p=>[Math.abs(p.between),Math.abs(p.within)]),0.01);
  let html='<table><thead><tr><th>温区</th><th>高酸杯占比</th><th>低酸杯占比</th>'+
    '<th>结构项</th><th>区内项</th></tr></thead><tbody>';
  d.decomposition.forEach(p=>{
    const bw=Math.abs(p.between)/maxAbs*90, ww=Math.abs(p.within)/maxAbs*90;
    html+=`<tr class="drillable" onclick="openDrill('${p.tier}')">
      <td>${DATA.meta.tier_cn[p.tier]}</td>
      <td>${(p.share_high*100).toFixed(1)}%</td>
      <td>${(p.share_low*100).toFixed(1)}%</td>
      <td><span class="bar between" style="width:${bw}px"></span> ${fmt(p.between,3)}</td>
      <td><span class="bar within" style="width:${ww}px"></span> ${fmt(p.within,3)}</td></tr>`;
  });
  html+="</tbody></table>";
  if(d.missing.length){
    html+=`<div class="banner info">缺样温段（${d.missing.map(t=>DATA.meta.tier_cn[t]).join("、")}）
      不进入分解与标准化，不做跨区拟合拉直。</div>`;
  }
  document.getElementById("decomp").innerHTML=html;
}

function openDrill(tier){
  const d=ds();
  const c=d.cells[tier];
  document.getElementById("drill-title").textContent =
    `下钻 · ${DATA.meta.tier_cn[tier]}（${DATA.meta.tier_bounds[tier][0]}–${DATA.meta.tier_bounds[tier][1]}℃）`;
  let rows;
  if(c.high.n===0||c.low.n===0){
    rows=[["状态",'<span class="pill none">无观测</span>，该温段不参与对照，不外推'],
          ["高酸豆杯数",c.high.n],["低酸豆杯数",c.low.n],
          ["处置","总表仅在共同可测温段上计算"]];
  } else {
    const delta=c.high.mean-c.low.mean;
    const dep=d.decomposition.find(p=>p.tier===tier);
    const err=delta-DATA.meta.blind_delta;
    const driver = dep && Math.sign(dep.between)===Math.sign(d.raw.delta)
      ? "与总表翻面同向（驱动结构）" : "与总表翻面反向";
    rows=[
      ["高酸豆均值（n / 实测均温）", `${fmt(c.high.mean)}（${c.high.n} 杯 / ${fmt(c.high.temp_mean,1)}℃）`],
      ["低酸豆均值（n / 实测均温）", `${fmt(c.low.mean)}（${c.low.n} 杯 / ${fmt(c.low.temp_mean,1)}℃）`],
      ["区内 Δ（高−低）", `<b>${fmt(delta,3)}</b>`],
      ["对盲样标定偏差", `${fmt(err,3)} 分（容差 ±${DATA.meta.calib_tol}）`],
      ["该温区结构项", `${fmt(dep.between,3)} — ${driver}`],
      ["该温区区内项", fmt(dep.within,3)],
      ["杯量占比 高酸/低酸", `${(dep.share_high*100).toFixed(1)}% / ${(dep.share_low*100).toFixed(1)}%`],
    ];
  }
  document.getElementById("drill-body").innerHTML =
    rows.map(([k,v])=>`<div>${k}</div><div>${v}</div>`).join("");
  document.getElementById("drill").style.display="flex";
}
function closeDrill(){ document.getElementById("drill").style.display="none"; }
document.getElementById("drill").addEventListener("click",e=>{
  if(e.target.id==="drill")closeDrill();
});

function renderControl(){
  const c=DATA.control;
  let html='<table><thead><tr><th>温区</th><th>高酸 n</th><th>低酸 n</th>'+
    '<th>Δ(高−低)</th><th>SE</th><th>标定核对</th></tr></thead><tbody>';
  TIERS.forEach(t=>{
    const z=c.tiers[t], err=z.delta-DATA.meta.blind_delta;
    const ok=Math.abs(err)<=DATA.meta.calib_tol;
    html+=`<tr><td>${DATA.meta.tier_cn[t]}</td><td>${z.n_high}</td><td>${z.n_low}</td>
      <td>${fmt(z.delta,3)}</td><td>${fmt(z.se,3)}</td>
      <td style="color:${ok?'var(--ok)':'var(--bad)'}">${err>=0?'+':''}${fmt(err,3)}</td></tr>`;
  });
  html+="</tbody></table>";
  html+=`<div class="banner info">热杯边缘温段补测：每豆追加 ${c.hot_extra.extra_cups_per_bean} 杯 — ${c.hot_extra.note}。</div>`;
  document.getElementById("control").innerHTML=html;
}

function renderBatch(){
  const det=DATA.detection;
  const el=document.getElementById("batch");
  el.innerHTML = det.detected
    ? `<div class="banner detected">检出真偏酸批次：标准化 Δ=${fmt(det.delta_observed,3)}，
         相对盲样标定 +<b>${fmt(det.lift,3)}</b> 分，超过检出阈值 +${det.threshold.toFixed(2)} 分。</div>`
    : `<div class="banner clean">未检出显著偏酸：增幅 ${fmt(det.lift,3)} 分（阈值 +${det.threshold.toFixed(2)}）。</div>`;
  const fails=DATA.checks.filter(c=>!c.pass);
  el.innerHTML += fails.length
    ? `<div class="banner detected">标定核对存在越界项：${fails.length} 条</div>`
    : `<div class="banner clean">全部 ${DATA.checks.length} 项分档/标准化核对均落在 ±${DATA.meta.calib_tol} 分容差内。</div>`;
}

function renderClean(){
  const c=DATA.clean;
  const pct=(c.dropped_records/c.total_records*100).toFixed(2);
  document.getElementById("clean-kv").innerHTML=[
    ["测温记录总量", c.total_records.toLocaleString()],
    ["清洗保留（窗口内且物理合理）", c.kept_records.toLocaleString()],
    ["剔除（越界/掉线/窗口外）", `${c.dropped_records.toLocaleString()}（${pct}%）`],
    ["无有效读数的杯子", c.cups_with_no_valid_reading],
  ].map(([k,v])=>`<div>${k}</div><div><b>${v}</b></div>`).join("");
}

function renderAll(){
  renderTabs(); renderChart(); renderSummary();
  renderTierTable(); renderDecomp(); renderControl();
  renderBatch(); renderClean();
  if (DATA.review) {
    renderReview(); renderAntiCheat(); renderHeatLoss();
    renderOrder(); renderIntervention(); renderTracks();
  }
}

// ============================ 冲煮复盘单 ============================
function tierCnList(tiers){
  return (tiers||[]).map(t=>DATA.meta.tier_cn[t]||t).join("、") || "—";
}
function labelTag(label){
  const map = {extra_acid:["rebrew","真偏酸"], diluted:["dilute","冲淡"],
    brew_deficit:["loss","壶温不足"], table_cool:["loss","桌边放凉"],
    brew_deficit_pot:["loss","壶温不足壶"], table_cool_pot:["loss","放凉壶"],
    mixed_loss_pot:["loss","混合失温"], order_early:["order","先喝壶"],
    order_late:["order","迟到壶"], control:["ok","对照"]};
  const m = map[label];
  return m ? `<span class="tag ${m[0]}">${m[1]}</span>` :
    `<span class="tag">${label}</span>`;
}
function renderReview(){
  const rv = DATA.review;
  const nRebrew = rv.rebrews.length;
  document.getElementById("review-banner").innerHTML =
    `<div class="banner ${nRebrew?'detected':'clean'}">本轮共 ${rv.pots.length} 壶，`+
    `触发复冲 <b>${nRebrew}</b> 壶（残差阈值 +${DATA.meta.rebrew_tol} 级）：`+
    (nRebrew ? rv.rebrews.map(r=>r.pot_id).join("、") : "无") + "</div>";
  const tb = document.querySelector("#review-table tbody");
  tb.innerHTML = "";
  rv.pots.forEach(p=>{
    const tr = document.createElement("tr");
    const res = p.resid_mean===null ? "—" :
      (p.resid_mean>=0?"+":"") + Number(p.resid_mean).toFixed(3);
    const resColor = p.resid_mean!==null && p.resid_mean>=DATA.meta.rebrew_tol
      ? "var(--bad)" : "inherit";
    tr.innerHTML =
      `<td><b>${p.pot_id}</b>${p.rebrew?' <span class="tag rebrew">复冲</span>':""}</td>
       <td>${p.n_cups}</td>
       <td>${fmt(p.pour_temp_c,1)}</td>
       <td>${fmt(p.entry_temp_c,1)}</td>
       <td>${tierCnList(p.entry_tiers)}</td>
       <td>${fmt(p.acid_mean)}</td>
       <td style="color:${resColor}">${res}</td>
       <td>${p.labels.map(labelTag).join("")}</td>
       <td style="text-align:left">${p.action}</td>`;
    tb.appendChild(tr);
  });
}

// ============================ 同壶反作弊 ============================
function renderAntiCheat(){
  const ac = DATA.review.anti_cheat;
  const tb = document.querySelector("#anticheat-table tbody");
  tb.innerHTML = "";
  ac.forEach(a=>{
    const tr = document.createElement("tr");
    const ok = a.false_improvement_within_tol;
    const drift = a.single_tier ? fmt(a.max_perm_drift,3) : "豁免（真实跨温区）";
    tr.innerHTML =
      `<td><b>${a.pot_id}</b></td>
       <td>${a.single_tier ? tierCnList(a.tiers_present) :
            tierCnList(a.tiers_present)+"（跨区）"}</td>
       <td>${a.base_delta===null?"—":fmt(a.base_delta,3)}</td>
       <td>${drift}</td>
       <td style="color:${ok?'var(--ok)':'var(--bad)'}">
         ${ok?'未超 +'+DATA.meta.anti_cheat_max_false.toFixed(1)+' 级':'越界'}</td>`;
    tb.appendChild(tr);
  });
  const d = DATA.review.diluted;
  document.getElementById("dilute-box").innerHTML =
    `冲淡原壶追回：<b>${d.pot_id}</b>，估计降幅 ${fmt(d.estimated_drop,3)} 级`+
    `（标定 ${d.calibrated_drop.toFixed(2)}，容差 ±0.15，`+
    (d.within_tolerance?'<span style="color:var(--ok)">降幅核对通过</span>':
     '<span style="color:var(--bad)">降幅越界</span>')+
    `）；置换稳定性：${d.permutation_stable?'通过':'失败'}；证据 ${d.evidence_cups} 杯全部归原壶。`;
}

// ============================ 失温归因 ============================
function renderHeatLoss(){
  const cm = DATA.review.heat_confusion;
  const m = cm.matrix;
  const rows = [
    ["失温样本总数", cm.n],
    ["壶温本来就不足（判对 / 判错）",
      `${m.brew_deficit.correct} / ${m.brew_deficit.wrong}`],
    ["桌边放凉（判对 / 判错）",
      `${m.table_cool.correct} / ${m.table_cool.wrong}`],
    ["两类是否拆干净",
      cm.all_correct ? '<span style="color:var(--ok)">全部判对</span>'
                     : '<span style="color:var(--bad)">存在混淆</span>'],
  ];
  document.getElementById("heatloss-kv").innerHTML =
    rows.map(([k,v])=>`<div>${k}</div><div><b>${v}</b></div>`).join("");
}

// ============================ 顺序混杂 / 封存试饮 ============================
function renderOrder(){
  const ds = DATA.review.order_decisions;
  let html = '<table><thead><tr><th>同温区壶对</th><th>表观 Δ</th>'+
    '<th>封存试饮顺序效应</th><th>结论 / 处置</th></tr></thead><tbody>';
  ds.forEach(d=>{
    const verdict = d.verdict==="sealed_ok"
      ? '<span class="tag ok">封存试饮已确认顺序效应</span>'
      : '<span class="tag rebrew">无法分清 → 只发补测单</span>';
    html += `<tr><td>${d.pots.join(" / ")}<br><span class="footnote">`+
      `同温区：${tierCnList(d.shared_tiers)}</span></td>
      <td>${fmt(d.observed_delta,3)}</td>
      <td>${d.order_effect_estimate===null?"—":fmt(d.order_effect_estimate,3)}</td>
      <td style="text-align:left">${verdict}<br><span class="footnote">${d.recommendation}</span></td></tr>`;
  });
  html += "</tbody></table>";
  document.getElementById("order-box").innerHTML = html;
}

// ============================ 降温干预 ============================
function renderIntervention(){
  const v = DATA.review.intervention;
  if (!v.pot_id){
    document.getElementById("intervention-box").innerHTML =
      '<div class="banner info">'+v.reason+'</div>';
    return;
  }
  const cls = v.validated ? "clean" : "detected";
  document.getElementById("intervention-box").innerHTML =
    `<div class="banner ${cls}">同评委同豆对照：入口温 ${fmt(v.control_entry_c,1)}℃ → `+
    `${fmt(v.intervention_entry_c,1)}℃（实降 ${fmt(v.entry_drop_c,2)}℃）；`+
    `酸感实降 ${fmt(v.acid_drop,3)} 级（温度梯度预期 ${fmt(v.expected_acid_drop,3)}）。`+
    (v.validated
      ? `验证通过，正式曲线入口温目标可改到 <b>${fmt(v.curve_target_entry_c,1)}℃</b>。`
      : "验证未通过，不得改正式曲线。")+"</div>";
}

// ============================ 四核多轨轨迹 ============================
const TRACK_COLORS = ["#c0392b","#2471a3","#1e8449","#b9770e",
                      "#6c3483","#117864","#922b21","#283747"];
function renderTracks(){
  const svg = document.getElementById("track-svg");
  svg.innerHTML = "";
  const W=900,H=300,L=52,R=20,T=18,B=34, pw=W-L-R, ph=H-T-B;
  const NS="http://www.w3.org/2000/svg";
  const add=(name,attrs)=>{const e=document.createElementNS(NS,name);
    for(const k in attrs)e.setAttribute(k,attrs[k]); svg.appendChild(e); return e;};
  const tracks = DATA.tracks;
  const secs = DATA.track_meta.track_seconds;
  const allT = tracks.flatMap(t=>t.series.filter(v=>v!==null));
  const tMin = Math.min(...allT), tMax = Math.max(...allT);
  const x = s => L + s/(secs-1)*pw;
  const y = t => T + (tMax-t)/(tMax-tMin)*ph;
  // 坐标轴
  add("line",{x1:L,x2:L+pw,y1:T+ph,y2:T+ph,stroke:"#999"});
  add("line",{x1:L,x2:L,y1:T,y2:T+ph,stroke:"#999"});
  [0,45,90,135,179].forEach(s=>{
    const t=add("text",{x:x(s),y:T+ph+18,"text-anchor":"middle",class:"axis-label"});
    t.textContent = s+"s";
  });
  [tMin,(tMin+tMax)/2,tMax].forEach(t=>{
    const tx=add("text",{x:L-8,y:y(t)+4,"text-anchor":"end",class:"axis-label"});
    tx.textContent = t.toFixed(0)+"℃";
  });
  // 120 条轨迹，按壶号着色；点击用闭包捕获 track 数据
  const potIndex = {};
  tracks.forEach((t,i)=>{
    if(!(t.pot_id in potIndex))
      potIndex[t.pot_id] = Object.keys(potIndex).length;
    const color = TRACK_COLORS[potIndex[t.pot_id] % TRACK_COLORS.length];
    let dPath = "";
    t.series.forEach((v,s)=>{
      if(v===null) return;
      dPath += (dPath?"L":"M") + x(s).toFixed(1) + "," + y(v).toFixed(1);
    });
    const path = add("path",{d:dPath,class:"track-line",stroke:color});
    path.addEventListener("click", (ev)=>{
      // 用点击横坐标反解秒，再定位到该轨迹的原始采样点
      const rect = svg.getBoundingClientRect
        ? svg.getBoundingClientRect() : {left:0,width:W};
      const svgX = ev && ev.clientX!==undefined
        ? (ev.clientX-rect.left) * (W/rect.width) : L+pw/2;
      const second = Math.round((svgX-L)/pw*(secs-1));
      locateTrackPoint(i, Math.max(0, Math.min(secs-1, second)));
    });
  });
  const perf = DATA.track_meta;
  document.getElementById("track-perf").innerHTML =
    `${perf.n_tracks} 段轨迹由 ${perf.workers} 核并行归约，每段 ${perf.track_seconds} 个采样点；`+
    `点击定位 P95 延迟 <span class="perf-good">${perf.click_p95_ms}ms</span>`+
    `（预算 ${DATA.meta.click_p95_budget}ms）。颜色按壶号区分，点击任一点回查原始读数与壶号。`;
}

// 点击定位：前端只持有聚合 series，真实原始采样点由后端索引给出，
// 这里在嵌入数据里保留每段 series，定位即 O(1) 取该秒读数并回显壶号。
function locateTrackPoint(trackIndex, second){
  const t0 = performance.now();
  const t = DATA.tracks[trackIndex];
  const temp = t.series[second];
  const t1 = performance.now();
  document.getElementById("locate-box").innerHTML =
    `定位 → 轨迹段 #${t.track_id} · 壶号 <b>${t.pot_id}</b> · 第 ${second} 秒 · `+
    `原始采样点温度 <b>${temp===null?"NaN（传感器掉线，已清洗）":temp+"℃"}</b>`+
    ` · 前端定位耗时 ${(t1-t0).toFixed(2)}ms（P95 预算 ${DATA.meta.click_p95_budget}ms）`;
  window.__lastLocate = {trackIndex, second, ms:t1-t0};
}

renderAll();
</script>
</body></html>
"""
