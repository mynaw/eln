// 结构化反应模板：从模板新建 → 一键建反应（组分/条件/步骤）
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
  await step("新建反应对话框有「从模板新建」", async () => {
    await p.goto(`${BASE}/#/reactions`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=反应", { timeout: 20000 });
    // 切到「反应」tab（侧栏的 tab 按钮含 "反应 N"）
    await p.getByRole("button", { name: /^反应/ }).first().click();
    await p.waitForTimeout(400);
    await p.locator("button[title='新建反应']").click();
    await p.waitForSelector("text=新建反应", { timeout: 5000 });
    await p.getByRole("button", { name: "从模板新建" }).waitFor({ timeout: 5000 });
  });

  await step("选模板填标题应用 → 跳到新反应详情", async () => {
    await p.getByRole("button", { name: "从模板新建" }).click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.getByText("Suzuki模板").waitFor({ timeout: 5000 });
    await dlg.getByText("Suzuki模板").click();
    const input = dlg.locator("input[placeholder='新反应标题']");
    await input.fill("E2E测试Suzuki");
    await dlg.getByRole("button", { name: "应用" }).click();
    await p.waitForTimeout(1500);
    // 详情里应有新标题、组分、条件、步骤
    await p.getByText("E2E测试Suzuki").first().waitFor({ timeout: 5000 });
    await p.waitForSelector("text=反应组成", { timeout: 5000 });
    const card = p.locator("section").filter({ hasText: "反应组成" }).first();
    const rows = await card.locator("tbody tr").count();
    if (rows < 2) throw new Error(`组分没灌进去：${rows} 行`);
    const body = await p.locator("main").innerText();
    if (!body.includes("Pd(PPh3)4")) throw new Error("条件没带过去");
    if (!body.includes("氮气保护")) throw new Error("步骤块没带过去");
  });

  await step("详情有统一的「模板」管理按钮", async () => {
    await p.locator("main").getByRole("button", { name: "模板", exact: true }).waitFor({ timeout: 5000 });
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
