// Ketcher 文字标注（时间/温度）保存与回载端到端验证
import { chromium } from "playwright";
const BASE = process.env.BASE || "http://127.0.0.1:8768";
const results = [];
const step = async (name, fn) => {
  try { await fn(); results.push(["PASS", name]); console.log("PASS ", name); }
  catch (e) { results.push(["FAIL", name, e.message]); console.log("FAIL ", name, "\n  ", e.message); throw e; }
};
const browser = await chromium.launch({ channel: "msedge", headless: true });
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
page.on("dialog", (d) => d.accept());
page.on("pageerror", (e) => console.log("PAGEERROR:", e.message.slice(0, 200)));
try {
  await page.goto(`${BASE}/#/reaction/1`, { waitUntil: "networkidle" });
  await page.waitForSelector("text=反应式", { timeout: 20000 });

  await step("打开 Ketcher 并载入反应式", async () => {
    await page.locator('button[title="新增绘制"]').click();
    const f = page.frameLocator('iframe[title="Ketcher"]');
    await f.locator('button[title="Add text (Alt+T)"]').waitFor({ timeout: 40000 });
    await page.waitForFunction(() => {
      const b = [...document.querySelectorAll("button")].find(
        (x) => (x.textContent || "").includes("保存") && !x.disabled);
      return Boolean(b);
    }, { timeout: 20000 });
    await page.evaluate(() => {
      document.querySelector('iframe[title="Ketcher"]').contentWindow.postMessage(
        { type: "eln:set", id: 5, data: "CCO>>CC=O" }, "*");
    });
    await page.waitForTimeout(1200);
  });

  await step("在画板上加文字 60C_TEXT", async () => {
    const f = page.frameLocator('iframe[title="Ketcher"]');
    await f.locator('button[title="Add text (Alt+T)"]').click();
    await page.waitForTimeout(300);
    await page.mouse.click(420, 520);
    await f.locator('[data-testid="text-editor"]').waitFor({ timeout: 15000 });
    await f.locator('[data-testid="text-editor"]').fill("60C_TEXT");
    await f.locator('input[data-testid="OK"]').click();
    await page.waitForTimeout(600);
  });

  await step("保存绘制并回读 ket/svg", async () => {
    await page.getByRole("button", { name: "保存绘制" }).click();
    await page.waitForSelector('img[alt="反应式"]', { timeout: 20000 });
    await page.waitForTimeout(1000);
    const info = await page.evaluate(async () => {
      const d = await (await fetch("/api/reactions/1")).json();
      const dr = (d.drawings || [])[0] || {};
      const full = await (await fetch(`/api/drawings/${dr.id}`)).json();
      return {
        id: dr.id, smiles: dr.smiles, svgLen: (dr.svg || "").length,
        ketHas: (full.ket || "").includes("60C_TEXT"),
        ketLen: (full.ket || "").length,
        svgHasData: (dr.svg || "").startsWith("<?xml"),
      };
    });
    console.log("   SAVED:", JSON.stringify(info));
    if (!info.ketHas) throw new Error("ket 里没有文字");
    if (info.svgLen < 1000) throw new Error("svg 快照缺失");
  });

  await step("重新打开绘制，文字仍在 Ketcher 中", async () => {
    await page.locator('button[title="编辑反应式"]').click();
    const f = page.frameLocator('iframe[title="Ketcher"]');
    await f.locator('button[title="Add text (Alt+T)"]').waitFor({ timeout: 40000 });
    await page.waitForTimeout(1500);
    const ket = await page.evaluate(() => new Promise((resolve) => {
      const onMsg = (e) => {
        if (e.data?.type === "eln:result" && e.data.id === 77) {
          window.removeEventListener("message", onMsg);
          resolve(e.data.ket || "");
        }
      };
      window.addEventListener("message", onMsg);
      document.querySelector('iframe[title="Ketcher"]').contentWindow.postMessage(
        { type: "eln:get", id: 77 }, "*");
      setTimeout(() => resolve("TIMEOUT"), 8000);
    }));
    if (!ket.includes("60C_TEXT")) throw new Error("回载后 ket 没有文字: " + ket.slice(0, 200));
  });

  await page.screenshot({ path: "D:/Temp/agent/eln2-text-annotation.png", fullPage: true });
} finally { await browser.close(); }
console.log(`\n${results.filter((r) => r[0] === "PASS").length}/${results.length} 通过`);
process.exit(results.every((r) => r[0] === "PASS") ? 0 : 1);
