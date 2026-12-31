// 统一模板管理（保存多个 / 查看任意 / 插入 / 删除）+ 浮层遮挡回归
import { chromium } from "playwright";
const BASE = process.env.BASE || "http://127.0.0.1:8766";
const TAG = String(Date.now() % 100000);
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1180, height: 820 } })).newPage();
p.on("dialog", (d) => d.accept());
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 160)); });

try {
  const rx = await (await fetch(`${BASE}/api/reactions`)).json();
  const rid = (Array.isArray(rx) ? rx[0]?.id : rx.items?.[0]?.id) || 1;
  await p.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
  await p.waitForSelector("text=反应组成", { timeout: 15000 });

  await step("工具栏合并为单个「模板」按钮", async () => {
    await p.locator("[data-testid='tpl-manager-btn']").waitFor({ timeout: 5000 });
    const old1 = await p.locator("main").getByRole("button", { name: "插入模板", exact: true }).count();
    const old2 = await p.locator("main").getByRole("button", { name: "存为模板", exact: true }).count();
    if (old1 || old2) throw new Error("仍存在旧的两个模板按钮");
  });

  await step("操作模板：保存多个、查看任意、插入任意、删除任意", async () => {
    await p.locator("[data-testid='tpl-manager-btn']").click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.locator("[data-testid='tpl-op-save']").waitFor({ timeout: 5000 });
    for (const [name, content] of [[`E2E模板A${TAG}`, "加水淬灭，EA 萃取。"], [`E2E模板B${TAG}`, "氮气保护，50℃ 搅拌 2h。"]]) {
      await dlg.locator("input").first().fill(name);
      await dlg.locator("textarea").first().fill(content);
      await dlg.locator("[data-testid='tpl-op-save']").click();
      await dlg.getByText(name, { exact: true }).waitFor({ timeout: 5000 });
    }
    const rowA = dlg.locator("div[data-testid^='tpl-op-item-']").filter({ hasText: `E2E模板A${TAG}` }).first();
    await rowA.locator("button:has-text('查看')").click();
    await rowA.getByText("加水淬灭，EA 萃取。").waitFor({ timeout: 5000 });
    const rowB = dlg.locator("div[data-testid^='tpl-op-item-']").filter({ hasText: `E2E模板B${TAG}` }).first();
    await rowB.getByRole("button", { name: "插入" }).click();
    await p.waitForSelector("text=模板已插入", { timeout: 10000 });
    await p.waitForSelector("text=氮气保护，50℃ 搅拌 2h。", { timeout: 10000 });
    // 删除模板 A
    await p.locator("[data-testid='tpl-manager-btn']").click();
    await dlg.locator("div[data-testid^='tpl-op-item-']").filter({ hasText: `E2E模板A${TAG}` })
      .first().locator("button[title='删除模板']").click();
    await p.waitForTimeout(400);
    if (await dlg.getByText(`E2E模板A${TAG}`, { exact: true }).count()) throw new Error("模板 A 未删除");
    await dlg.getByRole("button", { name: "关闭", exact: true }).last().click();
  });

  await step("反应模板：保存多个、查看任意、删除任意", async () => {
    await p.locator("[data-testid='tpl-manager-btn']").click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.locator("[data-testid='tpl-tab-reaction']").click();
    for (const name of [`E2E反应模板A${TAG}`, `E2E反应模板B${TAG}`]) {
      await dlg.locator("input").first().fill(name);
      await dlg.locator("[data-testid='tpl-r-save']").click();
      await dlg.getByText(name, { exact: true }).waitFor({ timeout: 5000 });
    }
    const rowA = dlg.locator("div[data-testid^='tpl-r-item-']").filter({ hasText: `E2E反应模板A${TAG}` }).first();
    await rowA.locator("button:has-text('查看')").click();
    await rowA.getByText("组分：").waitFor({ timeout: 5000 });
    await dlg.locator("div[data-testid^='tpl-r-item-']").filter({ hasText: `E2E反应模板B${TAG}` })
      .first().locator("button[title='删除模板']").click();
    await p.waitForTimeout(400);
    if (await dlg.getByText(`E2E反应模板B${TAG}`, { exact: true }).count()) throw new Error("反应模板 B 未删除");
    await dlg.getByRole("button", { name: "关闭", exact: true }).last().click();
  });

  await step("导出结果提示完整可见、不被侧栏或详情栏裁切", async () => {
    await p.locator("main").getByRole("button", { name: "导出", exact: true }).first().click();
    await p.getByRole("button", { name: "PDF", exact: true }).click();
    const box = p.getByText("已导出并保存到：").waitFor({ timeout: 10000 })
      .then(() => p.getByText("已导出并保存到：").locator("xpath=..").boundingBox());
    const rect = await box;
    if (!rect || rect.x < 0 || rect.x + rect.width > 1180) {
      throw new Error("导出提示越出视口：" + JSON.stringify(rect));
    }
    const listRight = await p.locator("[data-testid='sidebar-all']").boundingBox();
    if (listRight && rect.x < listRight.x + listRight.width - 2) {
      throw new Error("导出提示被左侧列表遮挡：" + JSON.stringify(rect));
    }
    await p.screenshot({ path: "D:/workspace/Buddy/23_ELN2/_shots/e2e-tpl-manager/export_tip.png" });
  });

  await step("列表「更多」菜单同样不被裁切", async () => {
    // 导入药剂库入口仅在药剂列表 tab 显示（2026-12-30 双库细化）
    await p.getByRole("button", { name: /^药剂\s*\d+$/ }).first().click();
    await p.locator("button[title='更多：导入导出与标签']").click();
    const item = p.getByText("导入药剂库（SDF/CSV/Excel/SQLite）");
    await item.waitFor({ state: "visible", timeout: 5000 });
    const rect = await item.boundingBox();
    if (!rect || rect.x < 0 || rect.x + rect.width > 1180) {
      throw new Error("列表菜单越出视口：" + JSON.stringify(rect));
    }
    await p.keyboard.press("Escape");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过 | console_errors=${errors.length}`);
if (errors.length) console.log("ERRORS:", errors.slice(0, 5));
process.exit(r.every(Boolean) && errors.length === 0 ? 0 : 1);
