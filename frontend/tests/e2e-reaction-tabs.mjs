// 编辑/新建反应：按反应自身逻辑拆分为多个标签页，字段与提交逻辑不变
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();
const errors = [];
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); });
p.on("pageerror", (e) => errors.push(String(e).slice(0, 200)));
p.on("dialog", (d) => d.accept());

let rid = null;
const TITLE = "E2E反应标签页拆分";

try {
  await p.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
  await p.getByRole("button", { name: /^反应/ }).first().click();

  await step("新建反应弹窗按反应逻辑拆为 4 个标签页，默认基本信息", async () => {
    await p.getByTitle("新建反应", { exact: true }).click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.waitFor({ timeout: 5000 });
    for (const k of ["basic", "class", "procedure", "ord"]) {
      if (!(await dlg.locator(`[data-testid="reaction-tab-${k}"]`).count())) {
        throw new Error("缺少标签页 reaction-tab-" + k);
      }
    }
    const basicCls = await dlg.locator('[data-testid="reaction-tab-basic"]').getAttribute("class");
    if (!basicCls.includes("bg-accent-soft")) throw new Error("默认不在基本信息标签页");
    if (!(await dlg.getByLabel("标题 *").count())) throw new Error("基本信息缺标题");
    if (await dlg.getByLabel("操作摘要").count()) throw new Error("基本信息不应直接堆出全部字段");
  });

  await step("各标签页填写后显示已填写圆点，切换标签页不丢草稿", async () => {
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.getByLabel("标题 *").fill(TITLE);
    await dlg.getByLabel("编号").fill("TAB-01");
    await dlg.getByLabel("产率 %").fill("82");
    await dlg.getByPlaceholder("NaH, THF, 0 ℃, 2 h").fill("DMF, 80 ℃");

    await dlg.locator('[data-testid="reaction-tab-class"]').click();
    await dlg.locator('[data-testid="reaction-rxno-class"]').selectOption("碳-碳键形成");
    await dlg.getByPlaceholder("如 Suzuki 偶联 / 羟基胺化").fill("Suzuki 偶联");

    await dlg.locator('[data-testid="reaction-tab-procedure"]').click();
    await dlg.getByLabel("操作摘要").fill("氮气保护下加热回流 3 h。");
    await dlg.getByLabel("备注").fill("标签页拆分回归备注");

    await dlg.locator('[data-testid="reaction-tab-ord"]').click();
    await dlg.getByPlaceholder("氮气、100 mL 三口瓶、冰浴").fill("氮气、三口瓶");
    await dlg.getByPlaceholder("转化率 95% / dr 4:1 / ee 98%").fill("转化率 95%");
    await dlg.getByPlaceholder("淬灭、萃取、洗涤、干燥、柱层析").fill("EA 萃取");

    for (const k of ["class", "procedure", "ord"]) {
      const dot = dlg.locator(`[data-testid="reaction-tab-${k}"] [title="已填写"]`);
      if (!(await dot.count())) throw new Error(k + " 标签页缺少已填写圆点");
    }
    await dlg.locator('[data-testid="reaction-tab-basic"]').click();
    if ((await dlg.getByLabel("标题 *").inputValue()) !== TITLE) throw new Error("切回基本信息后标题草稿丢失");
    await dlg.getByRole("button", { name: "保存", exact: true }).click();
    await p.waitForTimeout(800);

    const list = await (await p.request.get(`${BASE}/api/reactions`)).json();
    rid = (Array.isArray(list) ? list : list.items || []).find((x) => x.title === TITLE)?.id;
    if (!rid) throw new Error("反应未创建");
    const d = (await (await p.request.get(`${BASE}/api/reactions/${rid}`)).json()).record;
    const expect = {
      code: "TAB-01", yield_pct: 82, conditions: "DMF, 80 ℃",
      reaction_type_class: "碳-碳键形成", reaction_type: "Suzuki 偶联",
      procedure: "氮气保护下加热回流 3 h。", note: "标签页拆分回归备注",
      setup: "氮气、三口瓶", outcomes: "转化率 95%", workups: "EA 萃取",
    };
    for (const [k, v] of Object.entries(expect)) {
      if (d[k] !== v) throw new Error(`字段 ${k} 未保存：${JSON.stringify(d[k])} ≠ ${JSON.stringify(v)}`);
    }
  });

  await step("编辑反应弹窗各标签页正确回填，未修改 Esc 关闭不弹确认", async () => {
    await p.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=关键信息", { timeout: 20000 });
    await p.getByRole("button", { name: "编辑", exact: true }).first().click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.waitFor({ timeout: 5000 });
    if ((await dlg.getByLabel("标题 *").inputValue()) !== TITLE) throw new Error("标题未回填");

    await dlg.locator('[data-testid="reaction-tab-class"]').click();
    if ((await dlg.locator('[data-testid="reaction-rxno-class"]').inputValue()) !== "碳-碳键形成") {
      throw new Error("RXNO 大类未回填");
    }
    await dlg.locator('[data-testid="reaction-tab-procedure"]').click();
    if (!(await dlg.getByLabel("操作摘要").inputValue()).includes("加热回流")) {
      throw new Error("操作摘要未回填");
    }
    await dlg.locator('[data-testid="reaction-tab-ord"]').click();
    if ((await dlg.getByPlaceholder("转化率 95% / dr 4:1 / ee 98%").inputValue()) !== "转化率 95%") {
      throw new Error("ORD 结果指标未回填");
    }
    let confirmShown = false;
    p.once("dialog", () => { confirmShown = true; });
    await p.keyboard.press("Escape");
    await p.waitForTimeout(400);
    if (confirmShown) throw new Error("未修改时 Esc 不应弹确认");
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
  console.log(`PASS  全部 ${r.length} 项通过`);
} finally {
  if (rid) await p.request.delete(`${BASE}/api/reactions/${rid}`).catch(() => {});
  await b.close();
}
