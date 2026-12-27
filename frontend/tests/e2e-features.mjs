// 新功能端到端：结构检索、模板插入、版本历史、SDF 菜单
import { chromium } from "playwright";
const BASE = process.env.BASE || "http://127.0.0.1:8768";
const r = [];
const step = async (n, f) => { try { await f(); console.log("PASS ", n); r.push(1); } catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; } };

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
p.on("dialog", d => d.accept());

try {
  await step("子结构检索返回结果", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="sidebar-all"]');
    await p.selectOption("select[title='检索方式']", "sub");
    await p.locator("input[placeholder='搜索名称 / 编号 / CAS']").fill("c1ccccc1");
    await p.waitForSelector("text=检索中…", { state: "detached", timeout: 20000 });
    await p.waitForTimeout(800);
    const n = await p.locator("section [role='button']:has-text('药剂')").count();
    if (n < 1) throw new Error("没有子结构结果");
  });

  await step("点结果能打开详情", async () => {
    await p.locator("section [role='button']:has-text('药剂')").first().click();
    await p.waitForSelector("text=关键信息", { timeout: 15000 });
  });

  await step("反应页插入模板", async () => {
    await p.goto(`${BASE}/#/reaction/1`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=反应组成", { timeout: 15000 });
    await p.locator("main").getByRole("button", { name: "模板", exact: true }).click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.waitFor();
    const tplName = `E2E模板${Date.now() % 100000}`;
    const nameInput = dlg.locator("input").first();
    await nameInput.fill(tplName);
    await dlg.locator("textarea").first().fill("加水淬灭，EA 萃取，浓缩。");
    await dlg.getByRole("button", { name: "保存模板" }).click();
    await dlg.getByText(tplName, { exact: true }).first().waitFor({ timeout: 10000 });
    const row = dlg.locator("div[data-testid^='tpl-op-item-']").filter({ hasText: tplName }).first();
    await row.getByRole("button", { name: "插入" }).click();
    await p.waitForSelector("text=模板已插入", { timeout: 10000 });
    await p.waitForSelector("text=加水淬灭", { timeout: 10000 });
  });

  await step("版本历史可打开", async () => {
    await p.getByRole("button", { name: "历史" }).click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.waitFor();
    await p.waitForTimeout(600);
    const txt = await dlg.textContent();
    if (!txt.includes("快照")) throw new Error("历史对话框内容异常");
    await p.keyboard.press("Escape");
  });

  await step("SDF 导入导出菜单存在", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.waitForSelector('[data-testid="sidebar-all"]');
    await p.locator("button[title='更多：导入导出与标签']").click();
    await p.waitForSelector("text=导入药剂库（SDF/CSV/Excel/SQLite）", { timeout: 5000 });
    const href = await p.locator("a:has-text('导出 SDF')").getAttribute("href");
    if (!href || !href.includes("/api/export/sdf")) throw new Error("导出链接不对");
    for (const label of ["打印本列表标签", "多选打印标签"]) {
      if (!(await p.getByRole("button", { name: label }).isVisible())) {
        throw new Error("菜单缺 " + label);
      }
    }
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
