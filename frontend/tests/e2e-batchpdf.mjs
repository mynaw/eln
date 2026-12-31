// 批量 PDF 报告：设置→导出→生成批量报告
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
  await step("设置→导出 有批量报告区", async () => {
    await p.goto(`${BASE}/#/reactions`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=反应", { timeout: 20000 });
    // 侧栏设置按钮
    const settings = p.locator("button[title='设置']").first();
    if (await settings.count()) await settings.click();
    else await p.locator("button[title='设置']").first().click();
    await p.waitForSelector("text=导出", { timeout: 5000 });
    // 设置对话框默认 tab 可能不是导出，点一下
    await p.locator(".fixed.inset-0").getByText("导出", { exact: true }).first().click();
    await p.waitForSelector("text=批量 PDF 报告", { timeout: 5000 });
    // 切到"全部"（API 默认全库，条数多会慢；用集合限制更稳）
    const selects = p.locator(".fixed.inset-0 select");
    await selects.nth(2).selectOption({ index: 1 }); // 批量范围：第一个集合
  });

  await step("生成批量报告并显示保存结果", async () => {
    const dlg = p.locator(".fixed.inset-0");
    await dlg.locator("input[placeholder='报告标题']").fill("E2E测试汇编");
    await dlg.getByRole("button", { name: "生成批量报告" }).click();
    // 最多等 90 秒（每条 PDF 3-4 秒）
    await dlg.getByText(/已保存 E2E测试汇编.*\.pdf/).waitFor({ timeout: 90000 });
    await dlg.getByRole("button", { name: "打开 exports 文件夹" }).waitFor({ timeout: 5000 });
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
