// 标签颜色选择与确认：选色 → 确定 → chip 颜色持久化
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 940, height: 760 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 160)); });

try {
  await step("打开反应详情并展开标签编辑", async () => {
    await p.goto(`${BASE}/#/reaction/1`, { waitUntil: "networkidle" });
    await p.waitForTimeout(1000);
    await p.getByTitle("添加标签").click();
    await p.locator("[title^='选择颜色']").first().waitFor({ timeout: 5000 });
  });

  await step("未输入标签名点确定时给出明确提示，不静默无反应", async () => {
    await p.getByTitle("确定").click();
    await p.waitForSelector("text=请先输入标签名", { timeout: 5000 });
    if (await p.getByPlaceholder("标签名").count() !== 1) {
      throw new Error("提示后标签编辑行意外关闭");
    }
  });

  await step("选择颜色后确认，chip 显示所选颜色", async () => {
    const target = "#ec4899";
    await p.getByPlaceholder("标签名").fill("颜色测试");
    const dot = p.getByTitle(`选择颜色 ${target}`);
    await dot.click();
    const border = await dot.evaluate((e) => e.style.borderColor);
    console.log("  selected border:", border);

    // 编辑行必须保持单行，色点与确定/取消按钮不得折行
    const dots = p.locator("[title^='选择颜色']");
    const n = await dots.count();
    const ys = [];
    for (let i = 0; i < n; i++) ys.push((await dots.nth(i).boundingBox()).y);
    const ok = await p.getByTitle("确定").boundingBox();
    const cancel = await p.getByTitle("取消").boundingBox();
    const mid = Math.round(ys[0] + 7);
    const vw = p.viewportSize().width;
    const spread = Math.max(...ys) - Math.min(...ys);
    if (spread > 3 ||
        Math.abs(Math.round(ok.y + ok.height / 2) - mid) > 5 ||
        Math.abs(Math.round(cancel.y + cancel.height / 2) - mid) > 5) {
      throw new Error("标签编辑行折行：" + JSON.stringify({ ys, ok, cancel }));
    }
    if (ok.x + ok.width > vw || cancel.x + cancel.width > vw) {
      throw new Error("确定/取消按钮超出视口：" + JSON.stringify({ ok, cancel, vw }));
    }
    if (process.env.SHOT_DIR) {
      await p.screenshot({ path: process.env.SHOT_DIR + "/tag_color.png" });
    }
    await p.getByTitle("确定").click();
    await p.waitForTimeout(800);
    const chip = p.getByText("颜色测试").first();
    await chip.waitFor({ timeout: 5000 });
    const style = await chip.evaluate((e) => e.getAttribute("style") || "");
    console.log("  chip style:", style);
    if (!style.includes("236, 72, 153") && !style.includes("#ec4899")) {
      throw new Error("chip 颜色不是所选颜色：" + style);
    }
  });

  await step("刷新后标签颜色仍保留", async () => {
    await p.reload({ waitUntil: "networkidle" });
    await p.waitForTimeout(800);
    const chip = p.getByText("颜色测试").first();
    await chip.waitFor({ timeout: 5000 });
    const style = await chip.evaluate((e) => e.getAttribute("style") || "");
    if (!style.includes("236, 72, 153") && !style.includes("#ec4899")) {
      throw new Error("刷新后颜色丢失：" + style);
    }
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
console.log("console_errors:", errors.length ? errors : 0);
process.exitCode = r.every(Boolean) && errors.length === 0 ? 0 : 1;
