// 登录页找回管理员密码（本机 DPAPI 副本）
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
  await step("登录页有找回按钮，点击后填入管理员密码", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.getByRole("button", { name: "找回管理员密码" }).waitFor({ timeout: 15000 });
    await p.getByRole("button", { name: "找回管理员密码" }).click();
    await p.waitForSelector("text=已找回管理员", { timeout: 15000 });
    const pwd = await p.locator("input[type=password]").first().inputValue();
    if (pwd !== "123456") throw new Error("密码没填入：" + pwd);
  });

  await step("填入后可登录", async () => {
    await p.getByRole("button", { name: "登录" }).click();
    await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
