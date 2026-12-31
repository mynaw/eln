// 绘制功能（新版：集中在反应式卡片标题栏）：新增/编辑进入 Ketcher、备份链接存在
import { chromium } from "playwright";
const BASE = process.env.BASE || "http://127.0.0.1:8768";
const r = [];
const step = async (n, f) => { try { await f(); console.log("PASS ", n); r.push(1);} catch(e){ console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; } };

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
p.on("dialog", d => d.accept());
try {
  await step("反应页有「新增绘制」并能打开 Ketcher", async () => {
    await p.goto(`${BASE}/#/reaction/1`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=反应式", { timeout: 20000 });
    await p.locator('button[title="新增绘制"]').click();
    await p.waitForSelector('iframe[title="Ketcher"]', { timeout: 20000 });
    await p.waitForFunction(() => {
      const btn = [...document.querySelectorAll("button")].find(x => (x.textContent||"").includes("保存") && !x.disabled);
      return Boolean(btn);
    }, { timeout: 30000 });
  });

  await step("取消后回到详情页", async () => {
    await p.getByRole("button", { name: "取消" }).click();
    await p.waitForSelector("text=反应组成", { timeout: 10000 });
  });

  await step("点击已有绘制进入编辑（载入原图）", async () => {
    await p.locator('button[title="编辑反应式"]').click();
    await p.waitForSelector('iframe[title="Ketcher"]', { timeout: 20000 });
    await p.waitForTimeout(1500);
  });

  await step("侧栏有整库备份入口", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    const btn = p.getByTestId("sidebar-backup");
    if (!(await btn.count())) throw new Error("侧栏缺少整库备份按钮");
    await btn.click();
    await p.waitForSelector('[data-testid="collection-lock-notice"]', { timeout: 30000 });
    const txt = await p.getByTestId("collection-lock-notice").innerText();
    if (!txt.includes("ELN2-backup-") || !txt.includes(".zip")) {
      throw new Error("备份未返回落盘路径：" + txt);
    }
  });
} finally { await b.close(); }
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
