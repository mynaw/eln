// 反应组成：单值主角色（ORD/ICH 新分类）+ 功能标签多选与显示
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS  " + n); r.push(1); }
  catch (e) { console.log("FAIL  " + n + "\n  " + e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1440, height: 960 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message.slice(0, 200)));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); });
let rid = null;

const card = () => p.locator("main section").filter({ hasText: "反应组成" }).first();
const tagCheck = (name, checked) => {
  const box = p.locator(".fixed.inset-0").last()
    .locator("label", { hasText: name }).locator('input[type="checkbox"]').first();
  return checked ? box.check() : box.uncheck();
};

try {
  const resp = await p.request.post(`${BASE}/api/reactions`, { data: { title: "RoleTaxonomyE2E" } });
  rid = (await resp.json()).id;
  await p.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
  await p.waitForSelector("text=关键信息", { timeout: 20000 });

  await step("添加组分对话框提供单值主角色与功能标签", async () => {
    await card().getByRole("button", { name: "添加" }).click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.waitFor({ timeout: 5000 });
    const opts = await dlg.locator("select").first().locator("option").allInnerTexts();
    for (const need of ["起始物料", "反应物", "试剂", "催化剂", "溶剂", "后处理", "内标", "其他",
                        "产物", "中间体", "副产物", "收率"]) {
      if (!opts.includes(need)) throw new Error("角色下拉缺 " + need + "：" + JSON.stringify(opts));
    }
    const boxes = await dlg.locator('input[type="checkbox"]').count();
    if (boxes < 20) throw new Error("功能标签复选框不足：" + boxes);
  });

  await step("以「起始物料」+ 功能标签保存并显示徽标", async () => {
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.locator("select").first().selectOption("起始物料");
    await dlg.getByPlaceholder("不关联药剂时填这里，比如 DCM").fill("测试底物");
    await tagCheck("碱", true);
    await tagCheck("溶剂", true);
    await dlg.getByRole("button", { name: "保存" }).click();
    await p.waitForTimeout(700);
    const d = await (await p.request.get(`${BASE}/api/reactions/${rid}`)).json();
    const c = d.comps[0];
    if (c.role !== "起始物料") throw new Error("角色不对：" + c.role);
    if (!c.function_tags.includes("碱") || !c.function_tags.includes("溶剂")) {
      throw new Error("功能标签未保存：" + JSON.stringify(c.function_tags));
    }
    const txt = await card().innerText();
    if (!txt.includes("起始物料") || !txt.includes("碱")) throw new Error("组成表未显示：" + txt.slice(0, 160));
  });

  await step("编辑可改单值角色与取消功能标签", async () => {
    await card().locator("tbody tr").first().hover();
    await card().locator('button[title^="编辑"]').first().click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.waitFor({ timeout: 5000 });
    await dlg.locator("select").first().selectOption("后处理");
    await tagCheck("碱", false);
    await dlg.getByRole("button", { name: "保存" }).click();
    await p.waitForTimeout(700);
    const d = await (await p.request.get(`${BASE}/api/reactions/${rid}`)).json();
    const c = d.comps[0];
    if (c.role !== "后处理") throw new Error("角色未改：" + c.role);
    if (c.function_tags.includes("碱") || !c.function_tags.includes("溶剂")) {
      throw new Error("功能标签未改：" + JSON.stringify(c.function_tags));
    }
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
} finally {
  if (rid) await p.request.delete(`${BASE}/api/reactions/${rid}`).catch(() => {});
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
