// 设置不再提供日志/审计入口；日志与审计只由本机只读 CLI（tools/eln_diag.py）读取。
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
  await step("设置里没有日志/审计追踪入口", async () => {
    await p.goto(`${BASE}/`, { waitUntil: "networkidle" });
    await p.locator("button[title='设置']").waitFor({ timeout: 20000 });
    await p.locator("button[title='设置']").click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.waitFor({ timeout: 5000 });
    for (const name of ["日志", "审计追踪"]) {
      if (await dlg.getByRole("button", { name, exact: true }).count()) {
        throw new Error("设置里仍有入口：" + name);
      }
    }
    const txt = await dlg.innerText();
    if (txt.includes("app.log") || txt.includes("打开日志目录")) {
      throw new Error("设置里仍显示日志路径/打开目录入口");
    }
    // 业务设置页仍正常
    await dlg.getByRole("button", { name: "打印与标签", exact: true }).click();
    await dlg.getByText("标签尺寸").waitFor({ timeout: 10000 });
  });

  await step("HTTP 不再提供日志/审计读取接口", async () => {
    for (const [method, path] of [
      ["GET", "/api/logs?name=app&lines=10"],
      ["POST", "/api/logs/open-folder"],
      ["GET", "/api/audit?limit=10"],
      ["GET", "/api/audit/verify"],
    ]) {
      const resp = await p.request.fetch(`${BASE}${path}`, { method });
      // 已移除的路由：GET 落到 SPA 兜底返回 404；无 GET 路由的 POST 由
      // 兜底 GET 路由返回 405。两者都表示没有可用的日志/审计接口。
      if (![404, 405].includes(resp.status())) {
        throw new Error(`${method} ${path} 应为 404/405，实际 ${resp.status()}`);
      }
    }
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
