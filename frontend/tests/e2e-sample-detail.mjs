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
let tempRid = null;

try {
  // 真实库里的业务库可能已被库级锁定（这是合法状态）；反应详情用例在默认反应库
  // 临时建一条未锁定记录，避免依赖固定 id=1 的锁状态。
  const rr = await p.request.post(`${BASE}/api/reactions`, { data: { title: "__e2e_sample_detail__" } });
  if (rr.status() !== 200) throw new Error("创建临时反应失败：" + rr.status());
  tempRid = (await rr.json()).id;
  await step("药剂详情隐藏绘制与附件", async () => {
    await p.goto(`${BASE}/#/sample/1`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=关键信息", { timeout: 20000 });
    await p.waitForTimeout(400);
    const body = await p.locator("body").innerText();
    if (body.includes("新增绘制") || body.includes("还没有绘制")) throw new Error("药剂详情还显示绘制");
    if (body.includes("添加文件") || body.includes("还没有附件")) throw new Error("药剂详情还显示附件");
  });

  await step("结构显示区固定尺寸、结构卡与关键信息等高对齐且双列紧凑", async () => {
    const struct = p.locator("main section").filter({ hasText: "结构式" }).first();
    const info = p.locator("main section").filter({ hasText: "关键信息" }).first();
    const img = await struct.locator("img").first().boundingBox();
    const sb = await struct.boundingBox();
    const ib = await info.boundingBox();
    if (!img || Math.abs(img.width - 288) > 4 || Math.abs(img.height - 248) > 4) {
      throw new Error("结构图显示范围不固定：" + JSON.stringify(img));
    }
    if (!sb || sb.height > 380) throw new Error("结构卡片过高：" + sb?.height);
    if (!ib || !sb || Math.abs(ib.height - sb.height) > 2 || Math.abs(ib.y - sb.y) > 2) {
      throw new Error("结构卡与关键信息未对齐：" + JSON.stringify({ sb, ib }));
    }
    const cols = await info.locator("dl").first().evaluate((e) => getComputedStyle(e).gridTemplateColumns.split(" ").length);
    if (cols < 2) throw new Error("关键信息未双列排布");
  });

  await step("药剂详情有「备注」且无「实验笔记」", async () => {
    const body = await p.locator("body").innerText();
    if (!body.includes("备注")) throw new Error("没看到备注");
    if (body.includes("实验笔记")) throw new Error("还显示实验笔记旧文案");
  });

  await step("反应详情仍保留反应式绘制与附件", async () => {
    await p.goto(`${BASE}/#/reaction/${tempRid}`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=反应式", { timeout: 20000 });
    await p.waitForTimeout(400);
    if (!(await p.locator("button[title='新增绘制']").count())) throw new Error("反应详情缺绘制入口");
    const body = await p.locator("body").innerText();
    if (!body.includes("添加文件")) throw new Error("反应详情缺附件");
  });
} finally {
  if (tempRid) await p.request.delete(`${BASE}/api/reactions/${tempRid}`).catch(() => {});
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
