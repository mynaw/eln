// 第二批标准：ORD 分区 / ICH Q3A,Q3C,Q7 / CASREACT / RXNO / ISA-Tab / AnIML
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS  " + n); r.push(1); }
  catch (e) { console.log("FAIL  " + n + "\n  " + e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message.slice(0, 200)));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); });
let rid = null, sid = null;

try {
  await p.goto(BASE + "/", { waitUntil: "networkidle" });

  await step("新建反应对话框含 RXNO 12 大类与 ORD 分区字段，保存后详情展示", async () => {
    await p.getByRole("button", { name: /^反应/ }).first().click();
    await p.getByTitle("新建反应", { exact: true }).click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.waitFor({ timeout: 5000 });
    await dlg.locator('[data-testid="reaction-tab-class"]').click();
    const opts = await dlg.locator('[data-testid="reaction-rxno-class"] option').allInnerTexts();
    if (opts.length < 13) throw new Error("RXNO 大类数量不足：" + opts.length);
    await dlg.locator('[data-testid="reaction-tab-basic"]').click();
    await dlg.getByLabel("标题 *").fill("StdBatch2E2E");
    await dlg.locator('[data-testid="reaction-tab-class"]').click();
    await dlg.locator('[data-testid="reaction-rxno-class"]').selectOption("碳-碳键形成");
    await dlg.getByPlaceholder("如 Suzuki 偶联 / 羟基胺化").fill("Suzuki 偶联");
    await dlg.locator('[data-testid="reaction-tab-ord"]').click();
    await dlg.getByPlaceholder("氮气、100 mL 三口瓶").fill("氮气、三口瓶");
    await dlg.getByPlaceholder("淬灭、萃取、洗涤、干燥、柱层析").fill("EA 萃取、MgSO4 干燥");
    await dlg.getByPlaceholder("转化率 95% / dr 4:1 / ee 98%").fill("转化率 95%");
    await dlg.getByRole("button", { name: "保存" }).click();
    await p.waitForTimeout(800);
    const list = await (await p.request.get(`${BASE}/api/reactions`)).json();
    rid = (Array.isArray(list) ? list : list.items || []).find((x) => x.title === "StdBatch2E2E")?.id;
    if (!rid) throw new Error("反应未创建");
    const d = (await (await p.request.get(`${BASE}/api/reactions/${rid}`)).json()).record;
    if (d.reaction_type_class !== "碳-碳键形成" || d.setup !== "氮气、三口瓶") {
      throw new Error("反应标准字段未保存：" + JSON.stringify(d));
    }
    await p.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=关键信息", { timeout: 20000 });
    const txt = await p.locator("body").innerText();
    for (const need of ["碳-碳键形成", "Suzuki 偶联", "氮气、三口瓶", "EA 萃取、MgSO4 干燥", "转化率 95%"]) {
      if (!txt.includes(need)) throw new Error("反应详情缺 " + need);
    }
  });

  await step("组分支持副作用产物、目标产物标记与 ICH 杂质类别", async () => {
    const card = p.locator("main section").filter({ hasText: "反应组成" }).first();
    await card.getByRole("button", { name: "添加" }).click();
    const dlg = p.locator(".fixed.inset-0").last();
    const opts = await dlg.locator("select").first().locator("option").allInnerTexts();
    if (!opts.includes("副作用产物")) throw new Error("角色下拉缺副作用产物");
    await dlg.locator("select").first().selectOption("副作用产物");
    await dlg.locator('[data-testid="component-impurity-class"]').selectOption("有机杂质(Q3A)");
    await dlg.getByPlaceholder("不关联药剂时填这里，比如 DCM").fill("副产杂质 X");
    await dlg.getByRole("button", { name: "保存" }).click();
    await p.waitForTimeout(700);
    const d = (await (await p.request.get(`${BASE}/api/reactions/${rid}`)).json()).comps;
    const imp = d.find((c) => c.label === "副产杂质 X");
    if (!imp || imp.impurity_class !== "有机杂质(Q3A)" || imp.casreact_code !== "PRO") {
      throw new Error("杂质组分保存异常：" + JSON.stringify(imp));
    }
    const txt = await p.locator("body").innerText();
    if (!txt.includes("有机杂质(Q3A)")) throw new Error("详情未显示杂质徽标");
  });

  await step("CASREACT 角色码检索接口可用", async () => {
    const res = await p.request.get(`${BASE}/api/reactions?role_code=RGT`);
    if (res.status() !== 200) throw new Error("role_code 请求失败：" + res.status());
    const bad = await p.request.get(`${BASE}/api/reactions?role_code=INVALID`);
    if (bad.status() !== 400) throw new Error("非法角色码应 400");
  });

  await step("药剂编辑含 ICH Q3C 溶剂分级与 GMP 起点", async () => {
    const cr = await p.request.post(`${BASE}/api/samples`, { data: { name: "StdBatch2S", smiles: "CCO" } });
    sid = (await cr.json()).id;
    await p.goto(`${BASE}/#/sample/${sid}`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=法规合规", { timeout: 20000 });
    await p.getByRole("button", { name: "编辑" }).first().click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.locator('[data-testid="sample-tab-safety"]').click();
    await dlg.locator('[data-testid="sample-ich-solvent"]').selectOption("Class 3");
    await dlg.locator("label", { hasText: "ICH Q7/Q11 GMP 起点物料" }).locator('input[type="checkbox"]').check();
    await dlg.getByRole("button", { name: "保存" }).click();
    await p.waitForTimeout(700);
    const d = (await (await p.request.get(`${BASE}/api/samples/${sid}`)).json()).record;
    if (d.ich_solvent_class !== "Class 3" || d.gmp_starting_material !== 1) {
      throw new Error("ICH 字段未保存：" + JSON.stringify(d));
    }
  });

  await step("设置导出面板含 ISA-Tab 与 AnIML 0.90，接口可生成文件", async () => {
    await p.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=关键信息", { timeout: 20000 });
    await p.locator("button[title='设置']").click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.getByRole("button", { name: "导出", exact: true }).click();
    await dlg.getByText(".eln 导出范围").waitFor({ timeout: 15000 });
    const txt = await dlg.innerText();
    if (!txt.includes("ISA-Tab") || !txt.includes("AnIML 0.90")) {
      throw new Error("导出面板缺 ISA-Tab / AnIML");
    }
    for (const fmt of ["isa", "animl"]) {
      const res = await p.request.post(`${BASE}/api/export/save`, {
        data: { fmt, kind: "reaction", oid: rid },
      });
      if (res.status() !== 200) throw new Error(fmt + " 导出失败：" + res.status());
      const j = await res.json();
      const fs = await import("node:fs");
      if (!fs.existsSync(j.path) || j.size < 100) {
        throw new Error(fmt + " 文件异常：" + JSON.stringify(j) + " exists=" + fs.existsSync(j.path));
      }
      fs.unlinkSync(j.path);
    }
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
  console.log(`PASS  全部 ${r.length} 项通过`);
} finally {
  if (rid) await p.request.delete(`${BASE}/api/reactions/${rid}`).catch(() => {});
  if (sid) await p.request.delete(`${BASE}/api/samples/${sid}`).catch(() => {});
  await b.close();
}
process.exit(r.every(Boolean) ? 0 : 1);
