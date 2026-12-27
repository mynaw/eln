// 反应式卡片：点大图进入 Ketcher 编辑；标题栏删除按钮可点且不误触发编辑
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
  await step("点反应式大图进入 Ketcher 编辑", async () => {
    await p.goto(`${BASE}/#/reaction/10`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("div[title='点击在 Ketcher 中编辑']", { timeout: 20000 });
    await p.locator("div[title='点击在 Ketcher 中编辑']").click();
    await p.waitForSelector('iframe[title="Ketcher"]', { timeout: 20000 });
    await p.getByRole("button", { name: "取消" }).click();
    await p.waitForTimeout(400);
  });

  await step("标题栏编辑按钮也能进入编辑", async () => {
    await p.locator("button[title='编辑反应式']").click();
    await p.waitForSelector('iframe[title="Ketcher"]', { timeout: 20000 });
    await p.getByRole("button", { name: "取消" }).click();
    await p.waitForTimeout(400);
  });

  await step("删除按钮可点、生效，且不误触发编辑", async () => {
    const del = p.locator("button[title='删除反应式']");
    if (!(await del.count())) throw new Error("删除按钮不存在");
    // 此步会真的删掉测试库 reaction10 的绘制，用隔离库所以安全
    await del.click();                             // 弹确认框已被 accept
    await p.waitForTimeout(800);
    if (await p.locator('iframe[title="Ketcher"]').count()) throw new Error("删除误触发了编辑");
    const body = await p.locator("body").innerText();
    if (!body.includes("这条记录还没有结构或反应式")) throw new Error("绘制未删除");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
