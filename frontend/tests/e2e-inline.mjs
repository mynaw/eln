// 内联编辑端到端测试：点值 → 输入 → 回车保存 → 刷新后仍在
// 运行：node tests/e2e-inline.mjs（需先在 8766 起测试库服务，无账户模式）
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const browser = await chromium.launch({ channel: "msedge", headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 940 } });
page.on("pageerror", (e) => console.log("  [pageerror]", e.message));
const log = [];
const step = async (name, fn) => {
  try { await fn(); log.push(["PASS", name]); console.log("PASS ", name); }
  catch (e) { log.push(["FAIL", name, e.message]); console.log("FAIL ", name, "\n", e.message); throw e; }
};

try {
  await step("打开药剂详情（DBU）", async () => {
    await page.goto(BASE + "/#/sample/12", { waitUntil: "networkidle" });
    await page.waitForSelector("text=库存与安全", { timeout: 15000 });
    await page.waitForSelector("text=法规合规", { timeout: 10000 });
  });

  const supplierBtn = () => {
    const dt = page.locator("dt", { hasText: "供应商" }).first();
    return dt.locator("xpath=following-sibling::dd[1]/button");
  };

  await step("内联编辑供应商（文本，回车保存）", async () => {
    const btn = supplierBtn();
    await btn.click();
    const input = page.locator("dt").filter({ hasText: "供应商" }).first()
      .locator("xpath=following-sibling::dd[1]//input");
    await input.fill("内联测试供应商");
    await input.press("Enter");
    await page.waitForTimeout(700);
    const txt = await btn.textContent();
    if (!txt.includes("内联测试供应商")) throw new Error("保存后未显示新值: " + txt);
  });

  await step("刷新后仍在（持久化验证）", async () => {
    await page.reload({ waitUntil: "networkidle" });
    await page.waitForSelector("text=库存与安全", { timeout: 10000 });
    const txt = await supplierBtn().textContent();
    if (!txt.includes("内联测试供应商")) throw new Error("刷新后丢失: " + txt);
  });

  await step("内联编辑管制类别（下拉）", async () => {
    const dt = page.locator("dt", { hasText: "管制类别" }).first();
    await dt.locator("xpath=following-sibling::dd[1]/button").click();
    const sel = dt.locator("xpath=following-sibling::dd[1]//select");
    await sel.selectOption("易制毒三类");
    await page.waitForTimeout(600);
    const txt = await dt.locator("xpath=following-sibling::dd[1]/button").textContent();
    if (!txt.includes("易制毒三类")) throw new Error("下拉保存后未显示: " + txt);
  });

  await step("恢复原值", async () => {
    const dt1 = page.locator("dt", { hasText: "供应商" }).first();
    await dt1.locator("xpath=following-sibling::dd[1]/button").click();
    const inp = dt1.locator("xpath=following-sibling::dd[1]//input");
    await inp.fill(""); await inp.press("Enter");
    await page.waitForTimeout(400);
    const dt2 = page.locator("dt", { hasText: "管制类别" }).first();
    await dt2.locator("xpath=following-sibling::dd[1]/button").click();
    const sel = dt2.locator("xpath=following-sibling::dd[1]//select");
    await sel.selectOption("");
    await page.waitForTimeout(400);
  });

  console.log("\n" + log.map((r) => r.slice(0, 2).join(" ")).join("\n"));
} finally {
  await browser.close();
}
