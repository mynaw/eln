// 端基构型（α/β）：新建时手填 → 详情内联改 → 导出 MD/SDF 标明；未填时导出按结构推定
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS  " + n); r.push(1); }
  catch (e) { console.log("FAIL  " + n + "\n  " + e.message); r.push(0); throw e; }
};

const BETA_GLU = "OC[C@H]1O[C@@H](O)[C@H](O)[C@@H](O)[C@@H]1O";
const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1440, height: 940 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message.slice(0, 200)));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); });
let createdId = null;

try {
  await step("新建药剂时可选端基构型 α", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
    await p.locator("section button", { hasText: "新建" }).first().click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.waitFor({ timeout: 5000 });
    await dlg.locator("input").nth(0).fill("端基构型E2E");
    await dlg.locator("input").nth(1).fill("ANOMER-01");
    const ta = dlg.locator("textarea").nth(0);
    await ta.fill(BETA_GLU);
    await dlg.getByLabel("端基构型（α/β）").selectOption("α");
    await dlg.getByRole("button", { name: "保存" }).click();
    await p.waitForSelector("h1:has-text('端基构型E2E')", { timeout: 15000 });
    const d = await (await p.request.get(`${BASE}/api/samples?q=ANOMER-01`)).json();
    createdId = d[0].id;
    if (d[0].anomer !== "α") throw new Error("列表未返回 anomer=α：" + JSON.stringify(d[0]));
  });

  await step("导出 MD 标明手动值 α（不写推定）", async () => {
    const md = await (await p.request.get(`${BASE}/api/export/record/sample/${createdId}?fmt=md`)).text();
    if (!md.includes("端基构型：α")) throw new Error("MD 缺端基构型：α");
    if (md.includes("（推定）")) throw new Error("手动值不应带推定：" + md.slice(0, 400));
  });

  await step("详情内联改为 β 并持久化", async () => {
    const card = p.locator("section").filter({ hasText: "关键信息" }).first();
    await card.locator("button", { hasText: "α" }).first().click();
    await card.locator("select").selectOption("β");
    await p.waitForTimeout(900);
    const d = await (await p.request.get(`${BASE}/api/samples/${createdId}`)).json();
    if (d.record.anomer !== "β") throw new Error("内联修改未保存：" + JSON.stringify(d.record.anomer));
    const md = await (await p.request.get(`${BASE}/api/export/record/sample/${createdId}?fmt=md`)).text();
    if (!md.includes("端基构型：β")) throw new Error("MD 未更新为 β");
  });

  await step("未填端基构型时导出按结构推定 β", async () => {
    const resp = await p.request.post(`${BASE}/api/samples`, {
      data: { name: "端基构型E2E-推定", code: "ANOMER-02", smiles: BETA_GLU },
    });
    if (!resp.ok()) throw new Error("创建失败 " + resp.status());
    const sid = (await resp.json()).id;
    try {
      const md = await (await p.request.get(`${BASE}/api/export/record/sample/${sid}?fmt=md`)).text();
      if (!md.includes("端基构型：β（推定）")) throw new Error("MD 缺推定：β");
    } finally {
      await p.request.delete(`${BASE}/api/samples/${sid}`);
    }
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
} finally {
  if (createdId) await p.request.delete(`${BASE}/api/samples/${createdId}`).catch(() => {});
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
