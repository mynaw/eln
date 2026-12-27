// 自包含 UI 冒烟：不依赖种子数据，单用户模式（ELN_AUTH=0）即可运行。
//   BASE=http://127.0.0.1:8765 node tests/e2e-smoke.mjs
import { chromium } from "playwright";
import fs from "node:fs";
import { fileURLToPath } from "node:url";

const BASE = process.env.BASE || "http://127.0.0.1:8765";
const SHOT = fileURLToPath(new URL("../../_shots/e2e-smoke/", import.meta.url));
fs.mkdirSync(SHOT, { recursive: true });

const results = [];
const errors = [];
const logpass = (n) => { results.push("PASS " + n); console.log("PASS " + n); };
const logfail = (n, m) => { results.push("FAIL " + n + " " + m); console.log("FAIL " + n + " " + m); };
async function step(name, fn) {
  try { await fn(); logpass(name); return true; }
  catch (e) { logfail(name, e.message); return false; }
}

const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const health = await (await fetch(BASE + "/api/health")).json();
  const fresh = health.samples === 0 && health.reactions === 0;

  if (fresh) {
    await step("空库深链接 404 友好提示", async () => {
      const p = await browser.newPage({ viewport: { width: 1280, height: 800 } });
      try {
        await p.goto(BASE + "/#/reaction/99999999", { waitUntil: "networkidle" });
        await p.waitForSelector("text=记录不存在", { timeout: 10000 });
        const text = await p.locator("body").innerText();
        if (text.includes('{"detail"')) throw new Error("仍然显示原始 JSON 错误");
        await p.getByRole("button", { name: "返回列表" }).click();
        await p.waitForSelector("text=从左侧选择一条记录", { timeout: 5000 });
      } finally {
        await p.close();
      }
    });
  } else {
    console.log("  (库非空，跳过空库 404 深链接用例)");
  }

  // 自己创建一条反应，后续不再依赖固定 id
  const resp = await fetch(BASE + "/api/reactions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title: "UI烟测反应" }),
  });
  if (!resp.ok) throw new Error(`创建测试反应用失败：${resp.status} ${await resp.text()}`);
  const reactionId = (await resp.json()).id;

  const page = await browser.newPage({ viewport: { width: 1440, height: 940 } });
  page.on("pageerror", (e) => { errors.push("pageerror: " + e.message); });
  page.on("console", (m) => {
    if (m.type() === "error") { errors.push("console: " + m.text()); }
  });
  page.on("requestfailed", (r) => {
    const err = r.failure()?.errorText || "";
    // 切换记录/刷新详情时主动 AbortController.abort() 会产生 ERR_ABORTED，
    // 这是预期的取消，不算应用错误。
    if (err === "net::ERR_ABORTED") return;
    errors.push("requestfailed: " + r.url() + " " + err);
  });

  await step("打开首页", async () => {
    await page.goto(BASE, { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
    await page.screenshot({ path: SHOT + "home.png" });
  });

  await step("新建药剂", async () => {
    await page.locator("section button", { hasText: "新建" }).first().click();
    const dlg = page.locator(".fixed.inset-0");
    await dlg.waitFor({ timeout: 5000 });
    await dlg.locator("input").nth(0).fill("UI烟测药剂");
    await dlg.locator("input").nth(1).fill("UI-SMOKE-01");
    await dlg.locator("textarea").nth(0).fill("CCO");
    await dlg.getByRole("button", { name: "保存" }).click();
    await page.waitForSelector("h1:has-text('UI烟测药剂')", { timeout: 10000 });
    await page.waitForSelector("text=C2H6O", { timeout: 10000 });
  });

  await step("编辑药剂纯度", async () => {
    await page.getByRole("button", { name: "编辑" }).click();
    const dlg = page.locator(".fixed.inset-0");
    await dlg.waitFor({ timeout: 5000 });
    await dlg.locator("input").nth(4).fill("AR");
    await dlg.getByRole("button", { name: "保存" }).click();
    await page.waitForSelector("dd:has-text('AR')", { timeout: 10000 });
  });

  await step("添加笔记块", async () => {
    const btn = page.getByRole("button", { name: "记一笔" });
    if (await btn.count()) {
      await btn.first().click();
      const dlg = page.locator(".fixed.inset-0");
      await dlg.waitFor({ timeout: 5000 });
      await dlg.locator("textarea").first().fill("## UI 烟测记录\n- 第一条");
      await dlg.getByRole("button", { name: "保存" }).click();
      await page.waitForSelector("text=UI 烟测记录", { timeout: 10000 });
    }
  });

  await step("打开 Ketcher 并保存", async () => {
    await page.getByRole("button", { name: "画结构" }).click();
    const frame = page.frameLocator('iframe[title="Ketcher"]');
    await frame.locator("body").waitFor({ timeout: 20000 });
    await page.waitForFunction(() => {
      const b = [...document.querySelectorAll("button")].find((x) => (x.textContent || "").includes("保存结构"));
      return b && !b.disabled;
    }, { timeout: 30000 });
    await page.getByRole("button", { name: "保存结构" }).click();
    await page.waitForSelector("text=结构已更新", { timeout: 20000 });
  });

  await step("打开反应页", async () => {
    await page.goto(`${BASE}/#/reaction/${reactionId}`, { waitUntil: "networkidle" });
    await page.waitForSelector("text=反应组成", { timeout: 15000 });
    await page.screenshot({ path: SHOT + "reaction.png" });
  });

  await step("打开设置/账户页", async () => {
    const btn = page.getByRole("button", { name: /设置|齿轮/ });
    if (await btn.count()) {
      await btn.first().click().catch(() => {});
      await page.waitForTimeout(500);
      await page.keyboard.press("Escape");
    }
  });

  await page.screenshot({ path: SHOT + "final.png" }).catch(() => {});
  await page.close();
} finally {
  await browser.close();
}

const failed = results.filter((x) => x.startsWith("FAIL"));
console.log(`\nSMOKE SUMMARY pass=${results.length - failed.length} fail=${failed.length} console_errors=${errors.length}`);
if (errors.length) console.log("Errors:\n" + errors.slice(0, 20).join("\n"));
process.exit(failed.length || errors.length ? 1 : 0);
