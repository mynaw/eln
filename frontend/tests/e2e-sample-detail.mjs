// 药剂详情：隐藏绘制/附件，「实验笔记」改「备注」；反应详情仍保留绘制/附件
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
  await step("药剂详情隐藏绘制与附件", async () => {
    await p.goto(`${BASE}/#/sample/1`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=关键信息", { timeout: 20000 });
    await p.waitForTimeout(400);
    const body = await p.locator("body").innerText();
    if (body.includes("新增绘制") || body.includes("还没有绘制")) throw new Error("药剂详情还显示绘制");
    if (body.includes("添加文件") || body.includes("还没有附件")) throw new Error("药剂详情还显示附件");
  });

  await step("药剂详情有「备注」且无「实验笔记」", async () => {
    const body = await p.locator("body").innerText();
    if (!body.includes("备注")) throw new Error("没看到备注");
    if (body.includes("实验笔记")) throw new Error("还显示实验笔记旧文案");
  });

  await step("反应详情仍保留反应式绘制与附件", async () => {
    await p.goto(`${BASE}/#/reaction/1`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=反应式", { timeout: 20000 });
    await p.waitForTimeout(400);
    if (!(await p.locator("button[title='新增绘制']").count())) throw new Error("反应详情缺绘制入口");
    const body = await p.locator("body").innerText();
    if (!body.includes("添加文件")) throw new Error("反应详情缺附件");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
