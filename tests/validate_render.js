// 离线校验渲染产物：语法检查 + 在 mock DOM 中执行内嵌 JS，
// 验证翻面对照、缺样温段、下钻与检出逻辑的数据契约。
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const htmlPath = process.argv[2] || "output/cup_temp_acidity.html";
const html = fs.readFileSync(htmlPath, "utf8");
const match = html.match(/<script>([\s\S]*)<\/script>/);
if (!match) throw new Error("未找到内嵌脚本");
const source = match[1];

// 语法检查（不执行）
new vm.Script(source, { filename: "embedded.js" });

// ---- 极简 mock DOM ----
function makeEl() {
  return {
    children: [], style: {}, attrs: {}, textContent: "", innerHTML: "",
    setAttribute(k, v) { this.attrs[k] = v; },
    appendChild(c) { this.children.push(c); },
    addEventListener() {},
    getBoundingClientRect() { return { left: 0, width: 900 }; },
  };
}
const elements = {};
const ids = ["bd", "tol", "tabs", "chart", "decomp", "summary",
  "tier-table", "control", "clean-kv", "batch", "drill",
  "drill-title", "drill-body", "batch-card",
  "review-banner", "review-table", "anticheat-table", "dilute-box",
  "heatloss-kv", "order-box", "intervention-box",
  "track-svg", "locate-box", "track-perf", "review-card"];
const document = {
  getElementById(id) {
    if (!elements[id]) elements[id] = makeEl();
    return elements[id];
  },
  createElementNS(ns, tag) {
    const el = makeEl();
    el.tag = tag;
    return el;
  },
  createElement(tag) {
    const el = makeEl();
    el.tag = tag;
    return el;
  },
  querySelector(sel) {
    const key = "qs:" + sel;
    if (!elements[key]) elements[key] = makeEl();
    return elements[key];
  },
};
const sandbox = {
  document,
  console,
  setTimeout, clearTimeout,
  performance: { now: () => Number(process.hrtime.bigint() / 1000n) / 1000 },
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(source, sandbox, { filename: "embedded.js" });

const DATA = vm.runInContext("DATA", sandbox);
const setCurrent = i => vm.runInContext(`current = ${i}`, sandbox);
const openDrill = tier => vm.runInContext(`openDrill('${tier}')`, sandbox);
const assert = (cond, msg) => {
  if (!cond) { console.error("FAIL:", msg); process.exit(1); }
  console.log("ok -", msg);
};

assert(DATA.clean.total_records === 4_000_000, "嵌入数据含 400 万条清洗汇总");
const g1 = DATA.datasets.find(d => d.dataset === "group1");
const g2 = DATA.datasets.find(d => d.dataset === "group2");
const acid = DATA.datasets.find(d => d.dataset === "acid_batch");

assert(g1.flip === true && g1.raw.delta < 0 && g1.standardized.delta > 0,
  "组1 总表翻面、标准化回到正的盲样差值");
assert(g2.missing.includes("hot") && g2.cells.hot.high.n === 0,
  "组2 热杯高酸豆无观测并被标记缺样");
assert(g2.support.join(",") === "cold,mid", "组2 仅在共同可测温段对照");
assert(g2.flip === true, "组2 共同温段总表同样翻面");
assert(DATA.detection.detected === true && DATA.detection.lift >= DATA.meta.detect_min,
  "真偏酸批次增幅被检出");

// 所有盲杯核对项在容差内
const blindChecks = DATA.checks.filter(c => c.dataset !== "acid_batch");
assert(blindChecks.every(c => Math.abs(c.error) <= DATA.meta.calib_tol),
  "分档与标准化核对全部卡在 ±0.1 分");

// 分解恒等式
for (const d of DATA.datasets) {
  const recon = d.between_total + d.within_total;
  assert(Math.abs(recon - d.raw.delta) < 1e-9,
    `${d.dataset} Kitagawa 两项之和等于原始 Δ`);
}

// 控温试饮每档都在标定容差内，热杯含补测
for (const t of ["cold", "mid", "hot"]) {
  const z = DATA.control.tiers[t];
  assert(Math.abs(z.delta - DATA.meta.blind_delta) <= DATA.meta.calib_tol,
    `控温试饮 ${t} 档酸差符合盲样标定`);
}
assert(DATA.control.hot_extra.extra_cups_per_bean === 60, "热杯边缘温段补测杯数正确");

// 渲染函数确实产出了 SVG 图元与表格内容
assert(elements.chart.children.length > 10, "SVG 渲染出坐标轴/折线/数据点");
assert(elements.summary.innerHTML.includes("翻面"), "总表面板渲染翻面标记");
assert(elements.decomp.innerHTML.length > 0, "分解面板渲染完成");
assert(elements.batch.innerHTML.includes("检出真偏酸批次"), "偏酸检出横幅渲染");

// 下钻函数可调用且缺样温段走无观测分支
openDrill("hot");
assert(elements["drill-body"].innerHTML.includes("无观测") ||
       elements["drill-body"].innerHTML.includes("区内"), "下钻弹窗可回查温区");
setCurrent(1); // 切到组2
openDrill("hot");
assert(elements["drill-body"].innerHTML.includes("无观测"), "组2热杯下钻显示无观测");

// ==================== 冲煮复盘单 / 反作弊 / 失温 / 轨迹 ====================
if (DATA.review) {
  const rv = DATA.review;

  // 复盘单：只对真偏酸壶（控制入口温区后残差仍超阈）登记复冲
  assert(rv.pots.length === 16, "复盘单覆盖全部 16 壶");
  const rebrewPots = rv.rebrews.map(r => r.pot_id);
  assert(rebrewPots.length === 1 && rebrewPots[0] === "P12",
    "仅真偏酸壶 P12 触发复冲（温度偏差不进复冲）");
  rv.rebrews.forEach(r =>
    assert(r.resid_mean >= DATA.meta.rebrew_tol, "复冲残差超过阈值"));
  // 冲淡壶与失温壶不得触发复冲
  const p11 = rv.pots.find(p => p.pot_id === "P11");
  assert(p11.rebrew === false && p11.action.includes("溯源"),
    "冲淡壶走溯源而非复冲");

  // 反作弊：单温区对照壶置换漂移绝不超过 0.1 级
  const single = rv.anti_cheat.filter(a => a.single_tier);
  assert(single.every(a => a.max_perm_drift <= DATA.meta.anti_cheat_max_false),
    "同壶换区对照组无超过 0.1 级的假改善");
  assert(rv.diluted.pot_id === "P11", "顺藤摸瓜把冲淡追回原壶 P11");
  assert(rv.diluted.within_tolerance && rv.diluted.permutation_stable,
    "冲淡降幅核对通过且置换稳定");
  assert(Math.abs(rv.diluted.estimated_drop - rv.diluted.calibrated_drop) <= 0.15,
    "冲淡标定降幅估计误差 ≤0.15 级");

  // 30 份失温：两类拆干净，证据归原壶
  const cm = rv.heat_confusion;
  assert(cm.n === 30 && cm.all_correct, "30 份失温样本两类零混淆");
  const knownPots = new Set(rv.pots.map(p => p.pot_id));
  assert(rv.heat_loss.every(c => knownPots.has(c.pot_id)),
    "所有失温证据均归回真实壶号");
  assert(rv.heat_loss.filter(c => c.true_label === "brew_deficit")
    .every(c => c.classified === "brew_deficit"), "壶温不足全部判对");
  assert(rv.heat_loss.filter(c => c.true_label === "table_cool")
    .every(c => c.classified === "table_cool"), "桌边放凉全部判对");

  // 顺序混杂：封存换序试饮确认后维持曲线，无法分清才发补测单
  rv.order_decisions.forEach(d => {
    assert(d.verdict === "sealed_ok", "封存换序试饮可拆顺序混杂");
    assert(d.recommendation.includes("维持曲线"), "确认顺序效应后维持曲线不复冲");
  });
  assert(rv.intervention.validated === true, "真降温干预验证通过");
  assert(rv.intervention.entry_drop_c >= 5.0, "干预杯入口温实降约 6℃");

  // 多轨轨迹：120 段、四核、点击定位与 P95 预算
  assert(DATA.tracks.length === DATA.track_meta.n_tracks &&
         DATA.tracks.length === 120, "渲染 120 段温度轨迹");
  assert(DATA.track_meta.workers === 4, "轨迹由四核并行归约");
  assert(elements["track-svg"].children.length >= 120,
    "SVG 渲染出全部轨迹图元");

  // 点击定位在 mock DOM 中执行并测 P95（预算 85ms）
  const locate = (i, s) => vm.runInContext(`locateTrackPoint(${i}, ${s})`, sandbox);
  const latencies = [];
  for (let i = 0; i < 200; i++) {
    const ti = i % 120, sec = (i * 37) % DATA.track_meta.track_seconds;
    const t0 = Number(process.hrtime.bigint() / 1000n) / 1000;
    locate(ti, sec);
    latencies.push(Number(process.hrtime.bigint() / 1000n) / 1000 - t0);
  }
  latencies.sort((a, b) => a - b);
  const p95 = latencies[Math.floor(latencies.length * 0.95)];
  assert(p95 < DATA.meta.click_p95_budget,
    `点击定位 P95=${p95.toFixed(2)}ms < ${DATA.meta.click_p95_budget}ms`);
  const last = vm.runInContext("window.__lastLocate", sandbox);
  const t = DATA.tracks[last.trackIndex];
  assert(t.pot_id && last.second >= 0, "定位结果回带壶号与采样秒");
  assert(elements["locate-box"].innerHTML.includes(t.pot_id),
    "定位框显示原始采样点壶号与温度");
  const acBody = elements["qs:#anticheat-table tbody"];
  assert(acBody.children.length === rv.anti_cheat.length,
    "反作弊表逐壶渲染置换漂移结果");
  assert(elements["dilute-box"].innerHTML.includes("P11"),
    "冲淡溯源结果已渲染");
}

console.log("\n全部渲染契约校验通过:", htmlPath);
