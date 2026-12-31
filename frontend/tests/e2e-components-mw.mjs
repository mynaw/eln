// 反应组成：结构列可切换、列顺序 角色→物质→(结构)→摩尔质量→用量→摩尔量→当量、手填 mw 后自动算用量
import { chromium } from "playwright";
const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();

try {
  await step("反应组成表格：结构列默认隐藏", async () => {
    await p.goto(`${BASE}/#/reaction/10`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=反应组成", { timeout: 20000 });
    const card = p.locator("section").filter({ hasText: "反应组成" }).first();
    const heads = await card.locator("thead th").allInnerTexts();
    if (heads.includes("结构")) throw new Error("结构列默认应隐藏：" + heads);
    if (!heads.includes("摩尔质量")) throw new Error("缺摩尔质量列：" + heads);
    // 实测列已移除
    if (heads.includes("实测")) throw new Error("实测列不该在表格里");
    // 列顺序：角色 → 物质 → 摩尔质量 → 用量 → 摩尔量 → 当量
    const idx = (name) => heads.indexOf(name);
    if (!(idx("角色") < idx("物质") && idx("物质") < idx("摩尔质量")
          && idx("摩尔质量") < idx("用量") && idx("用量") < idx("摩尔量")
          && idx("摩尔量") < idx("当量"))) {
      throw new Error("列顺序不对：" + JSON.stringify(heads));
    }
  });

  await step("点标题栏「结构」按钮显示结构列", async () => {
    const card = p.locator("section").filter({ hasText: "反应组成" }).first();
    await card.getByRole("button", { name: "结构" }).click();
    await p.waitForTimeout(300);
    const heads = await card.locator("thead th").allInnerTexts();
    if (!heads.includes("结构")) throw new Error("结构列没显示：" + heads);
    await card.getByRole("button", { name: "结构" }).click();
    await p.waitForTimeout(300);
  });

  await step("关联药剂自动带出摩尔质量", async () => {
    const card = p.locator("section").filter({ hasText: "反应组成" }).first();
    const rows = card.locator("tbody tr");
    // 第2行关联了药剂（s_mw=140.569），应显示该值；第1行无关联显示 —
    // 列：0角色 1物质 2摩尔质量 3用量 4摩尔量 5当量 6操作
    const first = await rows.nth(0).locator("td").nth(2).innerText();
    const second = await rows.nth(1).locator("td").nth(2).innerText();
    if (!second.trim() || second.includes("—")) throw new Error("没自动带出 s_mw：" + second);
    if (!first.includes("—")) throw new Error("无关联药剂不该有值：" + first);
  });

  await step("手填摩尔质量后自动算用量", async () => {
    // 先通过 API 给基准行填用量 7g（自给自足，不依赖外部造数据）
    const detail = await (await p.request.get(`${BASE}/api/reactions/10`)).json();
    const base = detail.comps[0];
    await p.request.patch(`${BASE}/api/components/${base.id}`, {
      data: { amount: 7, unit: "g", mw: null, equivalents: 1 },
    });
    await p.reload({ waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=反应组成", { timeout: 20000 });
    const card = p.locator("section").filter({ hasText: "反应组成" }).first();
    // 基准行填 mw=200（用量已有7g）
    await card.locator("tbody tr").nth(0).locator("td").nth(2).locator("button").click();
    await card.locator("tbody tr").nth(0).locator("input").fill("200");
    await card.locator("tbody tr").nth(0).locator("input").press("Enter");
    await p.waitForTimeout(800);
    // 第二行填 mw=100，当量1.5 → 应算出 5.25g
    await card.locator("tbody tr").nth(1).locator("td").nth(2).locator("button").click();
    await card.locator("tbody tr").nth(1).locator("input").fill("100");
    await card.locator("tbody tr").nth(1).locator("input").press("Enter");
    await p.waitForTimeout(1200);
    // 用量（索引3）与摩尔量（索引4）
    const amount = await card.locator("tbody tr").nth(1).locator("td").nth(3).innerText();
    if (!amount.includes("5.25")) throw new Error("用量没自动算成 5.25g：" + amount);
    const mmol = await card.locator("tbody tr").nth(1).locator("td").nth(4).innerText();
    if (!mmol.includes("52.50")) throw new Error("摩尔量没按 5.25g/100 算成 52.50：" + mmol);
    const mmol0 = await card.locator("tbody tr").nth(0).locator("td").nth(4).innerText();
    if (!mmol0.includes("35.00")) throw new Error("基准行摩尔量应为 35.00：" + mmol0);
  });

  await step("实测值仍在组分编辑框里", async () => {
    const card = p.locator("section").filter({ hasText: "反应组成" }).first();
    await card.locator("tbody tr").nth(0).hover();
    await card.locator("tbody tr").nth(0).locator("button[title^='编辑']").click();
    await p.waitForSelector("text=实测 (g)", { timeout: 5000 });
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
