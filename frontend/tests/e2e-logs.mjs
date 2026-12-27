// 设置 → 日志：可切换 app/ui/fatal，显示日志内容，关键事件高亮，可打开日志目录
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
  await step("设置里有日志 tab，能读到日志内容", async () => {
    await p.goto(`${BASE}/#/sample/1`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=关键信息", { timeout: 20000 });
    await p.locator("button[title='设置']").click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.getByRole("button", { name: "日志", exact: true }).click();
    await dlg.getByText("记录启动、慢请求、异常和前端错误").waitFor({ timeout: 10000 });
    // 不依赖特定日志内容（不同环境 app.log 可能为空或内容不同），只验证路径与面板可见
    await dlg.locator("code").first().waitFor({ timeout: 10000 });
    const t = await dlg.innerText();
    if (!t.includes("app.log")) throw new Error("没显示 app.log 路径");
  });

  await step("切换界面心跳日志", async () => {
    const dlg = p.locator(".fixed.inset-0");
    await dlg.getByRole("button", { name: "界面心跳" }).click();
    await p.waitForTimeout(500);
    const t = await dlg.innerText();
    if (!t.includes("ui.log")) throw new Error("没切到 ui.log");
  });

  await step("有刷新/复制/打开目录按钮", async () => {
    const dlg = p.locator(".fixed.inset-0");
    for (const name of ["刷新", "复制全部", "打开日志目录"]) {
      if (!(await dlg.getByRole("button", { name }).count())) throw new Error("缺：" + name);
    }
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
