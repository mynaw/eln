// 反应详情「关键信息」底部备注栏：剩余区域属于备注、点击编辑、随内容增高、保存/取消、刷新持久化
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS  " + n); r.push(1); }
  catch (e) { console.log("FAIL  " + n + "\n  " + e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1440, height: 960 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message.slice(0, 200)));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); });
let rid = null;

const detail = async (id) => (await (await p.request.get(`${BASE}/api/reactions/${id}`)).json());

try {
  const resp = await p.request.post(`${BASE}/api/reactions`, {
    data: { title: "备注E2E反应", conditions: "POCl3, Py" },
  });
  if (!resp.ok()) throw new Error("创建反应失败 " + resp.status());
  rid = (await resp.json()).id;

  await p.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
  await p.waitForSelector("text=关键信息", { timeout: 20000 });

  const card = p.locator("section").filter({ hasText: "关键信息" }).first();
  const note = p.locator('[data-testid="reaction-note"]');

  await step("关键信息卡内有备注栏，剩余区域全部属于备注", async () => {
    await note.waitFor({ timeout: 10000 });
    const txt = await card.innerText();
    if (!txt.includes("备注")) throw new Error("关键信息卡里没有「备注」");
    if (!txt.includes("点击填写备注")) throw new Error("空备注没有占位提示");
    const cb = await card.boundingBox();
    const nb = await note.boundingBox();
    if (!cb || !nb) throw new Error("取不到卡片/备注区域尺寸");
    // 备注区域铺满卡片剩余空间（底部距卡片底 < 24px，且高度足够）
    const gapBottom = (cb.y + cb.height) - (nb.y + nb.height);
    if (gapBottom > 24 || gapBottom < 0) throw new Error(`备注区域未铺满剩余空间 gapBottom=${gapBottom}`);
    if (nb.height < 60) throw new Error(`备注区域过小 height=${nb.height}`);
    // 关键信息卡与左侧反应式卡同高
    const left = p.locator("section").filter({ hasText: "反应式" }).first();
    const lb = await left.boundingBox();
    if (lb && Math.abs(lb.height - cb.height) > 2) {
      throw new Error(`卡片未等高：反应式 ${lb.height} vs 关键信息 ${cb.height}`);
    }
  });

  await step("点击进入编辑，输入框随内容增高（用多少显示多少）", async () => {
    await note.click({ position: { x: 40, y: 10 } });
    const ta = p.locator('[data-testid="reaction-note-input"]');
    await ta.waitFor({ timeout: 5000 });
    const h1 = (await ta.boundingBox()).height;
    await ta.fill("第一行备注\n第二行备注\n第三行备注");
    await p.waitForTimeout(150);
    const h3 = (await ta.boundingBox()).height;
    if (h3 <= h1 + 20) throw new Error(`输入框未随内容增高：${h1} -> ${h3}`);
  });

  await step("Ctrl+Enter 保存并持久化", async () => {
    await p.keyboard.press("Control+Enter");
    await p.waitForFunction(() => !document.querySelector('[data-testid="reaction-note-input"]'), null, { timeout: 5000 });
    const want = "第一行备注\n第二行备注\n第三行备注";
    let got = "";
    for (let i = 0; i < 20; i++) {
      await p.waitForTimeout(200);
      got = (await detail(rid)).record.note || "";
      if (got === want) break;
    }
    if (got !== want) throw new Error("备注未保存：" + JSON.stringify(got));
    const box = await note.innerText();
    if (!box.includes("第三行备注")) throw new Error("保存后界面未显示备注：" + box);
  });

  await step("刷新页面后备注仍在", async () => {
    await p.reload({ waitUntil: "networkidle" });
    await p.waitForSelector("text=关键信息", { timeout: 20000 });
    const box = await p.locator('[data-testid="reaction-note"]').innerText();
    if (!box.includes("第一行备注") || !box.includes("第三行备注")) {
      throw new Error("刷新后备注丢失：" + box);
    }
  });

  await step("Esc 取消编辑不保存", async () => {
    await p.locator('[data-testid="reaction-note"]').click({ position: { x: 40, y: 10 } });
    const ta = p.locator('[data-testid="reaction-note-input"]');
    await ta.waitFor({ timeout: 5000 });
    await ta.fill("不应被保存的文字");
    await p.keyboard.press("Escape");
    await p.waitForFunction(() => !document.querySelector('[data-testid="reaction-note-input"]'), null, { timeout: 5000 });
    const got = (await detail(rid)).record.note || "";
    if (got.includes("不应被保存")) throw new Error("Esc 后仍被保存了：" + got);
    const box = await p.locator('[data-testid="reaction-note"]').innerText();
    if (!box.includes("第三行备注")) throw new Error("Esc 后未恢复原备注：" + box);
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
} finally {
  if (rid) await p.request.delete(`${BASE}/api/reactions/${rid}`).catch(() => {});
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
