// 账户模式端到端：桌面壳外部浏览器打开附件不再报「未登录」
// 前置：ELN_AUTH=1 的服务（默认 http://127.0.0.1:8768），已存在 admin / secret123
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8768";
const results = [];
const step = async (name, fn) => {
  try {
    await fn();
    results.push(["PASS", name]);
    console.log(`PASS  ${name}`);
  } catch (e) {
    results.push(["FAIL", name, e.message]);
    console.log(`FAIL  ${name}\n      ${e.message}`);
    throw e;
  }
};

const browser = await chromium.launch({ channel: "msedge", headless: true });
const ctxApp = await browser.newContext({ viewport: { width: 1280, height: 860 } });
const page = await ctxApp.newPage();
// 独立 context 模拟系统浏览器（不共享 WebView2/登录 cookie）
const ctxOuter = await browser.newContext();

try {
  await step("登录账户模式", async () => {
    await page.goto(BASE, { waitUntil: "networkidle" });
    await page.waitForSelector("text=电子实验记录本", { timeout: 15000 });
    const inputs = page.locator("input");
    const buttons = page.getByRole("button", { name: "登录" });
    if (await buttons.count()) {
      await page.locator("select").selectOption({ label: "admin" }).catch(() => {});
      await inputs.nth(0).fill("admin").catch(() => {});
      await inputs.nth(1).fill("secret123").catch(() => {});
      await buttons.click();
    } else {
      await inputs.nth(0).fill("admin");
      await inputs.nth(1).fill("secret123");
      await inputs.nth(2).fill("secret123");
      await page.getByRole("button", { name: /创建.*进入/ }).click();
    }
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 20000 });
  });

  let rid = 0;
  let aid = 0;
  await step("新建反应并上传附件", async () => {
    const r = await page.evaluate(async () => {
      const res = await fetch("/api/reactions", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: "__view_ticket_probe__" }),
      });
      return res.json();
    });
    rid = r.id;
    const body = "VIEW-TICKET-E2E-BODY";
    const a = await page.evaluate(async ({ rid, body }) => {
      const res = await fetch("/api/attachments", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          owner_type: "reaction", owner_id: rid, name: "ticket.txt",
          b64: "data:text/plain;base64," + btoa(body),
        }),
      });
      return res.json();
    }, { rid, body });
    aid = a.id;
    if (!aid) throw new Error("附件上传失败");
  });

  let href = "";
  await step("详情附件链接预取了短时票据", async () => {
    await page.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
    await page.reload({ waitUntil: "networkidle" });
    const link = page.locator('a:has-text("ticket.txt")').first();
    await link.waitFor({ timeout: 15000 });
    await page.waitForFunction(
      () => [...document.querySelectorAll("a")].some((a) => a.textContent?.includes("ticket.txt") && a.href.includes("ticket=")),
      null, { timeout: 10000 },
    );
    href = await link.getAttribute("href");
    if (!href?.includes("ticket=")) throw new Error("链接未带 ticket 参数: " + href);
  });

  await step("无 cookie 的外部浏览器可正常查看附件", async () => {
    const res = await ctxOuter.request.get(BASE + href);
    if (res.status() !== 200) throw new Error(`状态 ${res.status()}: ${await res.text()}`);
    const text = await res.text();
    if (!text.includes("VIEW-TICKET-E2E-BODY")) throw new Error("附件内容不符: " + text);
    // 未带 ticket 时仍应 401
    const raw = await ctxOuter.request.get(`${BASE}/api/attachment/${aid}`);
    if (raw.status() !== 401) throw new Error("未带票据竟返回 " + raw.status());
  });
} finally {
  await browser.close();
}

const failed = results.filter((r) => r[0] === "FAIL");
console.log(`\n${results.length - failed.length}/${results.length} passed`);
if (failed.length) process.exit(1);
