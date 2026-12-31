// P0 完善项回归：存量标签、结构检索、审计追踪（CLI）、库存扣减与预警、条码/扫码定位
import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const DIAG = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../tools/eln_diag.py");
const PY = process.env.PYTHON || "python";
const diag = (args) => execFileSync(PY, [DIAG, ...args], { encoding: "utf-8", windowsHide: true });
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS  " + n); r.push(1); }
  catch (e) { console.log("FAIL  " + n + "\n  " + e.message); r.push(0); throw e; }
};
const poll = async (f, timeout = 12000) => {
  const end = Date.now() + timeout;
  let last;
  while (Date.now() < end) {
    try { if (await f()) return true; } catch (e) { last = e; }
    await new Promise((x) => setTimeout(x, 200));
  }
  throw last || new Error("轮询超时");
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message.slice(0, 200)));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); });
let sid = null;

try {
  await p.goto(BASE + "/", { waitUntil: "networkidle" });

  // 自包含夹具：新建药剂（存量 10 g、SMILES CCO）
  const created = await p.request.post(`${BASE}/api/samples`, {
    data: { name: "P0E2EEthanol", amount: 10, unit: "g", smiles: "CCO", stock_min: "2 g" },
  });
  sid = (await created.json()).id;
  // 审计只通过本机只读 CLI 查看；从 /api/health 取得当前库路径（账户模式为当前账户库）。
  const health = await (await p.request.get(`${BASE}/api/health`)).json();
  if (!health.db) throw new Error("健康检查未返回数据库路径");
  const dbPath = health.db;

  await step("药剂详情字段标为「存量」并显示层级库位与二维码按钮", async () => {
    await p.goto(`${BASE}/#/sample/${sid}`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=关键信息", { timeout: 15000 });
    const body = await p.locator("body").innerText();
    if (!body.includes("存量")) throw new Error("未显示「存量」");
    if (body.includes("用量")) throw new Error("药剂详情仍显示「用量」");
    if (!body.includes("层级库位")) throw new Error("未显示「层级库位」");
    if (!body.includes("记消耗 / 扣减")) throw new Error("缺少消耗入口");
  });

  await step("结构检索：子结构与 InChIKey 模式可命中", async () => {
    await p.locator("button[title='更多：导入导出与标签']").click();
    await p.locator('[data-testid="menu-structure-search"]').click();
    await p.locator('[data-testid="structure-search-input"]').fill("CCO");
    await p.locator('[data-testid="structure-search-run"]').click();
    await p.waitForSelector('[data-testid="structure-search-results"]', { timeout: 10000 });
    const txt = await p.locator('[data-testid="structure-search-results"]').innerText();
    if (!txt.includes("P0E2EEthanol")) throw new Error("子结构未命中新建药剂：" + txt.slice(0, 120));
    await p.locator('[data-testid="structure-search-mode"]').selectOption("inchikey");
    await p.locator('[data-testid="structure-search-input"]').fill("LFQSCWFLJHTTHZ");
    await p.locator('[data-testid="structure-search-run"]').click();
    await poll(async () => (await p.locator('[data-testid="structure-search-results"]').innerText()).includes("P0E2EEthanol"));
    await p.keyboard.press("Escape");
  });

  await step("登记库存消耗并联动扣减存量，写入审计日志（CLI 可查）", async () => {
    await p.goto(`${BASE}/#/sample/${sid}`, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="consume-open"]', { timeout: 15000 });
    await p.locator('[data-testid="consume-open"]').click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.locator('[data-testid="consume-amount"]').fill("2.5");
    await dlg.getByRole("button", { name: "确认消耗" }).click();
    await poll(async () => (await p.locator("body").innerText()).includes("7.5"));
    const s = await (await p.request.get(`${BASE}/api/samples/${sid}`)).json();
    if (Math.abs((s.record?.amount ?? s.amount) - 7.5) > 1e-6) throw new Error("存量未扣减到 7.5");
    const audit = JSON.parse(diag(["--db", dbPath, "audit", "tail", "--limit", "50", "--json"]));
    if (!audit.items.some((x) => x.action === "consume")) throw new Error("审计缺少 consume 记录");
  });

  await step("本机 CLI 审计链校验通过；设置→库存显示流水", async () => {
    const verify = JSON.parse(diag(["--db", dbPath, "audit", "verify", "--json"]));
    if (!verify.ok) throw new Error("审计哈希链校验未通过：" + JSON.stringify(verify));
    await p.locator("button[title='设置']").click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.getByRole("button", { name: "库存", exact: true }).click();
    await poll(async () => (await dlg.innerText()).includes("最近消耗流水"));
  });

  await step("标签码 SVG 与扫码定位", async () => {
    const svg = await p.request.get(`${BASE}/api/barcode/sample/${sid}`);
    if (svg.status() !== 200 || !(await svg.text()).includes("<svg")) throw new Error("二维码 SVG 失败");
    const t = await (await p.request.get(`${BASE}/api/barcode/text/sample/${sid}`)).json();
    if (!t.text.includes("P0E2EEthanol") || !t.text.includes("C2H6O") || !t.text.includes("SMILES: CCO"))
      throw new Error("二维码文本不含可读信息或结构标识：" + t.text);
    const struct = await p.request.get(`${BASE}/api/barcode/structure/sample/${sid}.svg`);
    if (struct.status() !== 200 || !(await struct.text()).includes("<svg"))
      throw new Error("结构缩略图接口失败");
    const solved = await p.request.get(`${BASE}/api/barcode/solve?code=${encodeURIComponent(t.text)}`);
    if (solved.status() !== 200 || (await solved.json()).id !== sid) throw new Error("从可读文本解析定位失败");
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
  console.log(`RESULT ${r.filter(Boolean).length}/${r.length} 通过`);
} finally {
  if (sid) await p.request.delete(`${BASE}/api/samples/${sid}`).catch(() => {});
  await b.close();
}
