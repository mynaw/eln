// 反应详情：操作=笔记块（原备注）、绘制并入反应式卡片、导出点后显示保存路径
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
  await step("反应详情显示「操作」标题且是笔记块（有创建时间）", async () => {
    await p.goto(`${BASE}/#/reaction/7`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=操作", { timeout: 20000 });
    const body = await p.locator("body").innerText();
    if (!body.includes("创建 20")) throw new Error("「操作」区里没有笔记块时间戳");
    // 不再有独立的 procedure「操作」卡（里面原本写「还没有操作记录」）
    if (body.includes("还没有操作记录")) throw new Error("旧的 procedure 操作卡还在");
  });

  await step("内嵌绘制缩略图区已隐藏", async () => {
    const body = await p.locator("body").innerText();
    if (body.includes("绘制 ·")) throw new Error("内嵌绘制区应隐藏，但还在");
  });

  await step("反应式卡片有新增/编辑/删除按钮，点大图可编辑", async () => {
    const card = p.locator("section").filter({ hasText: "反应式" }).first();
    for (const title of ["新增绘制", "编辑反应式", "删除反应式"]) {
      if (!(await card.locator(`button[title='${title}']`).count())) {
        throw new Error("缺按钮：" + title);
      }
    }
    // 点大图打开 Ketcher
    await card.locator("div[title='点击在 Ketcher 中编辑']").click();
    await p.waitForSelector('iframe[title="Ketcher"]', { timeout: 20000 });
    await p.getByRole("button", { name: "取消" }).click();
    await p.waitForTimeout(300);
  });

  await step("点导出显示保存路径（不再是 <a> 下载）", async () => {
    await p.goto(`${BASE}/#/reaction/7`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=导出", { timeout: 20000 });
    await p.getByRole("button", { name: "导出", exact: true }).click();
    await p.getByRole("button", { name: "Markdown" }).click();
    await p.getByText("已导出并保存到").waitFor({ timeout: 25000 });
    const code = await p.locator("code").filter({ hasText: /exports/ }).first().innerText();
    if (!code.includes("exports")) throw new Error("保存路径不对：" + code);
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
