// 设置 → 备份：一键备份用户数据，每次独立目录不冲突
// 注意：测试服务需设置 ELN_BACKUP_ROOT 指向临时目录，避免污染真实 user_backups/
import { chromium } from "playwright";
const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();
const errors = [];
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 180)); });
p.on("pageerror", (e) => errors.push(e.message.slice(0, 180)));
p.on("response", (res) => { if (res.status() >= 500) errors.push(`HTTP ${res.status()} ${res.url()}`); });

try {
  await step("设置里有备份 tab", async () => {
    await p.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
    await p.locator("button[title='设置']").click();
    // 侧栏也有「备份」按钮，须限定在设置对话框内查找 tab
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.getByRole("button", { name: "备份", exact: true }).click();
    await p.waitForSelector("[data-testid='backup-now']", { timeout: 10000 });
  });
  await step("点击立即备份，显示结果路径与统计", async () => {
    await p.locator("[data-testid='backup-now']").click();
    await p.waitForSelector("text=备份完成：backup_", { timeout: 30000 });
    const code = await p.locator(".text-emerald-900 code").first().innerText();
    if (!code.includes("backup_")) throw new Error("没有显示备份路径：" + code);
  });
  await step("再次点击生成不同目录，不冲突不覆盖", async () => {
    const before = await p.locator("text=/^backup_/").allInnerTexts();
    await p.locator("[data-testid='backup-now']").click();
    await p.waitForTimeout(1200);
    const after = await p.locator("text=/^backup_/").allInnerTexts();
    if (after.length <= before.length) throw new Error("备份目录数未增加");
    if (new Set(after).size !== after.length) throw new Error("出现重复备份目录");
    if (!after[0].startsWith("backup_")) throw new Error("最新备份不在首位");
  });
  await step("已有备份列表和打开文件夹按钮可用", async () => {
    await p.locator("text=/已有备份（/").waitFor({ timeout: 5000 });
    await p.locator("[data-testid='backup-open-folder']").click();
    await p.waitForTimeout(300);
  });
  if (errors.length) throw new Error("console/HTTP 错误: " + errors.join("; "));
} finally {
  await b.close();
}
console.log(`${r.filter(Boolean).length}/${r.length} 通过`);
