// 2026-12-29 审查统一修复回归（前端）：
//   1) 旧药剂角色标签（如 反应物/试剂）编辑保存后不被清掉，并在分类页提示“原样保留”
//   2) 非“产物”的输出角色勾选 is_desired_product=1 后，详情页也显示“目标产物”徽标
// 运行：BASE=http://127.0.0.1:8765 node tests/e2e-unified-fixes.mjs
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8765";
const results = [];
const step = async (name, fn) => {
  try { await fn(); results.push(true); console.log("PASS " + name); }
  catch (e) { results.push(false); console.log("FAIL " + name + " " + e.message); throw e; }
};

const browser = await chromium.launch({ channel: "msedge", headless: true });
let sid = null, rid = null;
try {
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 960 } })).newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push("console: " + m.text().slice(0, 200)); });

  await step("旧版药剂角色标签在编辑弹窗保留并可原样保存", async () => {
    let r = await page.request.post(`${BASE}/api/samples`, {
      data: { name: "AuditLegacyE2E", smiles: "CCO", roles: "反应物,试剂,酸,基础有机化学试剂" },
    });
    if (!r.ok()) throw new Error("创建药剂失败：" + r.status() + " " + await r.text());
    sid = (await r.json()).id;
    await page.goto(`${BASE}/#/sample/${sid}`, { waitUntil: "networkidle" });
    await page.waitForSelector("text=关键信息", { timeout: 20000 });
    await page.getByRole("button", { name: "编辑" }).first().click();
    const dlg = page.locator(".fixed.inset-0").last();
    await dlg.waitFor({ timeout: 5000 });
    await dlg.locator('[data-testid="sample-tab-class"]').click();
    await dlg.getByText("旧版角色标签（原样保留）").waitFor({ timeout: 5000 });
    const info = await dlg.getByText("旧版角色标签（原样保留）").innerText();
    if (!info.includes("反应物") || !info.includes("试剂")) {
      throw new Error("旧版角色提示缺标签：" + info);
    }
    const [resp] = await Promise.all([
      page.waitForResponse((x) => x.url().includes(`/api/samples/${sid}`) && x.request().method() === "PATCH"),
      dlg.getByRole("button", { name: "保存" }).click(),
    ]);
    if (resp.status() !== 200) throw new Error("保存失败：" + resp.status());
    await page.waitForTimeout(600);
    const rec = (await (await page.request.get(`${BASE}/api/samples/${sid}`)).json()).record;
    const got = new Set(String(rec.roles || "").split(",").map((x) => x.trim()).filter(Boolean));
    for (const need of ["反应物", "试剂", "酸", "基础有机化学试剂"]) {
      if (!got.has(need)) throw new Error(`保存后丢标签 ${need}：${rec.roles}`);
    }
  });

  await step("中间体标记为目标产物时详情显示徽标", async () => {
    let r = await page.request.post(`${BASE}/api/reactions`, { data: { title: "AuditDesiredBadgeE2E" } });
    rid = (await r.json()).id;
    r = await page.request.post(`${BASE}/api/reactions/${rid}/components`, {
      data: { role: "中间体", label: "AuditInnerE2E", is_desired_product: 1 },
    });
    if (!r.ok()) throw new Error("添加组分失败：" + r.status() + " " + await r.text());
    await page.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
    await page.waitForSelector("text=反应组成", { timeout: 20000 });
    const row = page.locator("tr", { hasText: "AuditInnerE2E" }).first();
    await row.waitFor({ timeout: 10000 });
    if (!(await row.innerText()).includes("目标产物")) {
      throw new Error("中间体的目标产物徽标未显示：" + (await row.innerText()).slice(0, 200));
    }
  });

  if (errors.length) throw new Error("页面错误：" + errors.join(" | "));
  console.log(`PASS 全部 ${results.length} 项通过`);
} finally {
  if (rid) await browser.newContext().then(async (c) => c.request.delete(`${BASE}/api/reactions/${rid}`)).catch(() => {});
  if (sid) await browser.newContext().then(async (c) => c.request.delete(`${BASE}/api/samples/${sid}`)).catch(() => {});
  await browser.close();
}
process.exit(results.every(Boolean) ? 0 : 1);
