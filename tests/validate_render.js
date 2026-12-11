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
  };
}
const elements = {};
const ids = ["bd", "tol", "tabs", "chart", "decomp", "summary",
  "tier-table", "control", "clean-kv", "batch", "drill",
  "drill-title", "drill-body", "batch-card"];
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
    if (sel === "#tier-table tbody") {
      const el = makeEl();
      return el;
    }
    return makeEl();
  },
};
const sandbox = {
  document,
  console,
  setTimeout, clearTimeout,
};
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

console.log("\n全部渲染契约校验通过:", htmlPath);
