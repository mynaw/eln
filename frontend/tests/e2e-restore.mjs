// 设置 → 备份：可自由选择任意一份备份恢复，恢复前自动预备份当前数据
// 注意：测试服务需隔离 ELN_DB / ELN_DATA / ELN_BACKUP_ROOT
import { chromium } from "playwright";
const BASE = process.env.BASE || "http://127.0.0.1:8776";
const TARGET = process.env.TARGET_BACKUP || "";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();
const errors = [];
p.on("console", (m) => {
  if (m.type() === "error" && !m.text().includes("status of 404")) errors.push(m.text().slice(0, 180));
});
p.on("pageerror", (e) => errors.push(e.message.slice(0, 180)));
p.on("response", (res) => {
  // 恢复旧备份后，先前自动选中的记录可能已不存在，详情请求 404 属预期
  if (res.status() >= 500) errors.push(`HTTP ${res.status()} ${res.url()}`);
  if (res.status() === 404 && !/\/api\/(samples|reactions)\/\d+/.test(res.url())) {
    errors.push(`HTTP 404 ${res.url()}`);
  }
});

try {
  await step("设置 → 备份列表显示每行恢复按钮", async () => {
    await p.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
    await p.locator("button[title='设置']").click();
    // 侧栏也有「备份」按钮，须限定在设置对话框内查找 tab
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.getByRole("button", { name: "备份", exact: true }).click();
    await p.locator("[data-testid='backup-now']").waitFor({ timeout: 10000 });
    await p.locator("[data-testid^='backup-restore-backup_']").first().waitFor({ timeout: 10000 });
    const n = await p.locator("[data-testid^='backup-restore-backup_']").count();
    if (n < 1) throw new Error("没有恢复按钮");
  });
  await step("选择指定备份并弹出确认框", async () => {
    const sel = TARGET
      ? `[data-testid='backup-restore-${TARGET}']`
      : "[data-testid^='backup-restore-backup_']";
    await p.locator(sel).first().click();
    await p.getByText("确认恢复备份").waitFor({ timeout: 5000 });
    await p.locator("[data-testid='backup-restore-cancel']").click();
    await p.getByText("确认恢复备份").waitFor({ state: "hidden", timeout: 5000 });
  });
  await step("确认恢复并提示自动预备份", async () => {
    const sel = TARGET
      ? `[data-testid='backup-restore-${TARGET}']`
      : "[data-testid^='backup-restore-backup_']";
    await p.locator(sel).first().click();
    await p.locator("[data-testid='backup-restore-confirm']").click();
    await p.getByText("已恢复备份：").waitFor({ timeout: 30000 });
    await p.getByText("恢复前当前数据已自动另存为").waitFor({ timeout: 5000 });
    // 自动预备份需带 _prerestore 后缀，并在列表中单独标示
    const autoName = await p.locator(".font-mono").filter({ hasText: "_prerestore" }).first().innerText();
    if (!autoName.includes("_prerestore")) throw new Error("自动预备份未带 _prerestore 后缀：" + autoName);
    await p.getByText("恢复前自动备份").first().waitFor({ timeout: 5000 });
  });
  await step("刷新页面后数据正常加载", async () => {
    await p.locator("[data-testid='backup-reload']").click();
    await p.waitForLoadState("domcontentloaded");
    await p.locator("button[title='设置']").waitFor({ timeout: 10000 });
  });
  if (errors.length) throw new Error("console/HTTP 错误: " + errors.join("; "));
} finally {
  await b.close();
}
console.log(`${r.filter(Boolean).length}/${r.length} 通过`);
