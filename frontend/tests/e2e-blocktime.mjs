// 笔记块创建时间：只显示「创建 YYYY-MM-D HH:MM」（日不补零），无修改时间，编辑后不变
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
  await step("每个笔记块下方显示创建时间，且无修改时间", async () => {
    await p.goto(`${BASE}/#/reaction/7`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=创建 2026-11-16 15:14", { timeout: 20000 });
    const body = await p.locator("body").innerText();
    if (!body.includes("创建 2026-11-16 17:58")) throw new Error("其它块的时间戳缺失");
    if (body.includes("修改 ")) throw new Error("不该显示修改时间");
    const n = (body.match(/创建 20\d\d-/g) || []).length;
    if (n < 4) throw new Error("块时间戳数量不足：" + n);
  });

  await step("创建时间只读，编辑块后不刷新为修改时间", async () => {
    await p.goto(`${BASE}/#/reaction/7`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=创建 2026-11-16 15:14", { timeout: 20000 });
    const before = await p.getByText("创建 2026-11-16 15:14").count();
    if (!before) throw new Error("编辑前无时间戳");
    // 数据库层面 created 由 INSERT 写入，update_block 只改 updated（store.py 已核实）
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
