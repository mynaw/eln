import { chromium } from "playwright";
const BASE = process.env.BASE || "http://127.0.0.1:8768";
const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await b.newPage({ viewport: { width: 1200, height: 980 } });
p.on("dialog", d => d.accept());
const r = [];
const step = async (n, f) => { try { await f(); console.log("PASS ", n); r.push(1);} catch(e){ console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; } };

try {
  await step("打开电子效应并渲染着色图", async () => {
    await p.goto(`${BASE}/#/sample/4`, { waitUntil: "networkidle" });
    await p.getByRole("button", { name: "电子效应" }).click();
    await p.waitForSelector("text=诱导（σ）", { timeout: 15000 });
    await p.waitForSelector('img[alt="电子效应示意图"]', { timeout: 15000 });
    const src = await p.locator('img[alt="电子效应示意图"]').getAttribute("src");
    if (!src || !src.includes("mode=inductive")) throw new Error("默认模式不对: " + src);
  });

  await step("切到共轭模式", async () => {
    await p.getByRole("button", { name: "共轭（π）" }).click();
    await p.waitForFunction(() => {
      const img = document.querySelector('img[alt="电子效应示意图"]');
      return img && img.getAttribute("src").includes("mode=conjugated");
    }, { timeout: 10000 });
  });

  await step("点取代基在图高亮", async () => {
    await p.getByRole("button", { name: "叠加" }).click();
    await p.waitForSelector("text=取代基结论", { timeout: 15000 });
    await p.locator("button:has-text('苯甲酰基')").first().click();
    await p.waitForFunction(() => {
      const img = document.querySelector('img[alt="电子效应示意图"]');
      return img && img.getAttribute("src").includes("highlight=");
    }, { timeout: 10000 });
    await p.waitForSelector("text=主导：", { timeout: 5000 });
  });

  await p.screenshot({ path: "../_shots/effects_dialog.png" });
} finally { await b.close(); }
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
