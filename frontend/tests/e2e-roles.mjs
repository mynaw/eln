// 药剂角色标签：列表展示、详情显示、编辑可多选并保存
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();
p.on("dialog", (d) => d.accept());

try {
  await step("药剂列表显示角色标签", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
    await p.waitForTimeout(500);
    // id2 六甲基二硅氮烷 roles=试剂,溶剂（列表里带 accent 标签）
    const tags = p.locator("span.text-accent", { hasText: /试剂|催化剂|溶剂|反应物|产物/ });
    if (await tags.count() === 0) throw new Error("列表里没看到角色标签");
  });

  await step("详情显示角色字段", async () => {
    await p.getByText("六甲基二硅氮烷", { exact: true }).first().click();
    await p.waitForSelector("text=关键信息", { timeout: 15000 });
    await p.waitForTimeout(400);
    // 详情里「角色」dt 后面应是 试剂 / 溶剂
    const txt = await p.locator("dl").first().innerText();
    if (!txt.includes("角色") || !/反应物|试剂|催化剂|溶剂|产物/.test(txt)) {
      throw new Error("详情没显示角色：" + txt.slice(0, 150));
    }
  });

  await step("编辑对话框能改角色并保存", async () => {
    await p.getByRole("button", { name: "编辑" }).first().click();
    await p.waitForSelector("text=角色标签（可多选）", { timeout: 15000 });
    const boxes = p.locator("input[type=checkbox]");
    if (await boxes.count() < 5) throw new Error("角色复选框不足 5 个");
    // 取消「试剂」「溶剂」，勾上「产物」
    const labels = await p.locator("label", { has: p.locator("input[type=checkbox]") }).allTextContents();
    const idx = (name) => labels.findIndex((t) => t.trim() === name);
    const reagent = boxes.nth(idx("试剂"));
    if (await reagent.isChecked()) await reagent.uncheck();
    const solvent = boxes.nth(idx("溶剂"));
    if (await solvent.isChecked()) await solvent.uncheck();
    await boxes.nth(idx("产物")).check();
    await p.getByRole("button", { name: "保存" }).click();
    await p.waitForTimeout(800);
    const st = await (await p.request.get(`${BASE}/api/samples/2`)).json();
    if (!st.record.roles.includes("产物") || st.record.roles.includes("试剂")) {
      throw new Error("保存后 roles 不对：" + st.record.roles);
    }
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
