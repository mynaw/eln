// 合成路线：API 返回自洽的节点/边；前端卡片显示上下游，点击可跳转
// 不硬编码种子库的具体节点数与编号，按当前数据动态选取中间节点与链尾节点
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();

try {
  const d = await (await p.request.get(`${BASE}/api/routes`)).json();
  const ids = new Set(d.nodes.map((n) => n.id));
  const up = (id) => d.edges.filter((e) => e.to === id);
  const down = (id) => d.edges.filter((e) => e.from === id);
  const mid = d.nodes.find((n) => up(n.id).length && down(n.id).length);
  const tail = d.nodes.find((n) => up(n.id).length && !down(n.id).length);

  await step("全库路线 API 节点与边自洽", async () => {
    if (!d.nodes.length || !d.edges.length) throw new Error("路线为空");
    for (const e of d.edges) {
      if (!ids.has(e.from) || !ids.has(e.to)) {
        throw new Error(`边指向不存在的节点：${e.from} -> ${e.to}`);
      }
    }
    if (!mid || !tail) throw new Error("当前数据缺少可用的中间节点或链尾节点");
  });

  await step(`反应 ${mid.code} 详情显示合成路线卡片及上下游`, async () => {
    await p.goto(`${BASE}/#/reaction/${mid.id}`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=合成路线", { timeout: 20000 });
    const card = p.locator("section").filter({ hasText: "合成路线" }).first();
    await card.getByText("上一步").waitFor({ timeout: 5000 });
    await card.getByText("下一步").waitFor({ timeout: 5000 });
    const t = await card.innerText();
    for (const code of [up(mid.id)[0].from_code, mid.code, down(mid.id)[0].to_code]) {
      if (!t.includes(code)) throw new Error(`缺 ${code}`);
    }
  });

  await step(`点击上游 ${up(mid.id)[0].from_code} 跳转到对应反应`, async () => {
    const card = p.locator("section").filter({ hasText: "合成路线" }).first();
    await card.getByRole("button", { name: up(mid.id)[0].from_code }).click();
    await p.waitForTimeout(600);
    if (!p.url().includes(`#/reaction/${up(mid.id)[0].from}`)) {
      throw new Error("没跳到上游反应：" + p.url());
    }
  });

  await step(`链尾 ${tail.code} 只显示上一步，无下一步`, async () => {
    await p.goto(`${BASE}/#/reaction/${tail.id}`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=合成路线", { timeout: 20000 });
    const card = p.locator("section").filter({ hasText: "合成路线" }).first();
    const t = await card.innerText();
    if (!t.includes("上一步") || !t.includes(up(tail.id)[0].from_code)) {
      throw new Error("缺上游 " + up(tail.id)[0].from_code);
    }
    if (t.includes("下一步")) throw new Error("链尾不该有下一步");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
