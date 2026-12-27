// 签名 / 只读归档 / 密码解锁
import { chromium } from "playwright";
const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();
p.on("dialog", (d) => d.accept());

try {
  await step("反应详情有「签名」按钮，签名后变只读", async () => {
    await p.goto(`${BASE}/#/reaction/7`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=反应组成", { timeout: 20000 });
    // 先确保未签名（库是干净的）
    await p.getByRole("button", { name: "签名", exact: true }).click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.getByText("设置归档密码", { exact: true }).waitFor({ timeout: 5000 });
    const inputs = dlg.locator("input[type=password]");
    await inputs.nth(0).fill("testpw123");
    await inputs.nth(1).fill("testpw123");
    await dlg.getByRole("button", { name: "确认签名" }).click();
    await p.waitForTimeout(1000);
    // 徽章出现 + 工具栏变签名解锁 + 编辑按钮禁用
    await p.getByText("已签名 · 只读").waitFor({ timeout: 5000 });
    const edit = p.locator("main").getByRole("button", { name: "编辑" }).first();
    if (!await edit.isDisabled()) throw new Error("签名后编辑按钮没禁用");
    await p.getByRole("button", { name: "签名解锁" }).waitFor({ timeout: 5000 });
  });

  await step("错误密码不能解锁", async () => {
    await p.getByRole("button", { name: "签名解锁" }).click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.locator("input[type=password]").fill("wrongpw");
    await dlg.getByRole("button", { name: "确认解锁" }).click();
    await p.waitForTimeout(800);
    await dlg.getByText("归档密码错误").waitFor({ timeout: 5000 });
    await dlg.getByRole("button", { name: "取消" }).click();
  });

  await step("正确密码解锁后恢复可编辑", async () => {
    await p.getByRole("button", { name: "签名解锁" }).click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.locator("input[type=password]").fill("testpw123");
    await dlg.getByRole("button", { name: "确认解锁" }).click();
    await p.waitForTimeout(1500);
    // 用 detail 工具栏内的按钮定位（列表区也有同名按钮）
    const edit = p.locator("main").getByRole("button", { name: "编辑" }).first();
    await edit.waitFor({ state: "visible", timeout: 5000 });
    if (await edit.isDisabled()) throw new Error("解锁后编辑按钮仍禁用");
    await p.getByText("曾签名 · 已解锁").waitFor({ timeout: 5000 });
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
