// 标签系统 e2e：详情页打标签 → 列表筛选 → 删除标签
// 运行：BASE=http://127.0.0.1:8765 node tests/e2e-tags.mjs
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8765";
const results = [];
const step = async (name, fn) => {
  try { await fn(); results.push(true); console.log("PASS  " + name); }
  catch (e) { results.push(false); console.log("FAIL  " + name + " " + e.message); }
};

const browser = await chromium.launch({ channel: "msedge", headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errs = [];
page.on("pageerror", (e) => errs.push(e.message));

try {
  await step("详情页添加标签", async () => {
    await page.goto(BASE + "/#/sample/2", { waitUntil: "networkidle" });
    await page.waitForSelector("text=样品", { timeout: 15000 }).catch(() => {});
    await page.waitForTimeout(1200);
    const add = page.getByTitle("添加标签");
    await add.waitFor({ timeout: 10000 });
    await add.click();
    await page.getByPlaceholder("标签名").fill("E2E标签");
    await page.getByTitle("确定").click();
    await page.waitForTimeout(800);
    const chip = page.getByText("E2E标签").first();
    if (!(await chip.isVisible())) throw new Error("标签 chip 未显示");
  });

  await step("列表出现标签筛选条", async () => {
    await page.goto(BASE, { waitUntil: "networkidle" });
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
    const tagBtn = page.getByTitle("筛选「E2E标签」");
    await tagBtn.waitFor({ timeout: 10000 });
  });

  await step("点标签筛选生效", async () => {
    await page.getByTitle("筛选「E2E标签」").click();
    await page.waitForTimeout(800);
    const clear = page.getByTitle("清除标签筛选");
    if (!(await clear.isVisible())) throw new Error("清除按钮未出现");
    await clear.click();
  });

  await step("删除标签", async () => {
    await page.goto(BASE + "/#/sample/2", { waitUntil: "networkidle" });
    await page.waitForTimeout(1200);
    const del = page.getByTitle("删除标签「E2E标签」");
    await del.waitFor({ timeout: 10000 });
    await del.click();
    await page.waitForTimeout(800);
    if (await page.getByTitle("删除标签「E2E标签」").count()) throw new Error("删除后 chip 仍在");
  });
} finally {
  await browser.close();
}

console.log(`\n${results.filter(Boolean).length}/${results.length} 通过`);
console.log("console_errors:", errs.length ? errs : 0);
process.exitCode = results.every(Boolean) && errs.length === 0 ? 0 : 1;
