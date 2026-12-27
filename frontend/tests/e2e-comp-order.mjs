// 反应组成排序：产物始终排在列表下方（收率行最后），不按插入顺序夹在中间
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 900 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 160)); });

try {
  await step("产物 id 在中间时，详情 API 仍把产物排在最后", async () => {
    const add = (role, label) => p.request.post(`${BASE}/api/reactions/1/components`, {
      data: { role, label },
    });
    const a = await add("产物", "E2E产物");
    const c = await add("反应物", "E2E末尾反应物");
    if (a.status() !== 200 || c.status() !== 200) throw new Error("添加组分失败");
    const ids = (await a.json()).id, idc = (await c.json()).id;
    if (!(ids < idc)) throw new Error("测试构造失败：产物 id 不在中间");

    const d = await (await p.request.get(`${BASE}/api/reactions/1`)).json();
    const roles = d.comps.map((x) => x.role);
    const lastProduct = roles.lastIndexOf("产物");
    const lastNonProduct = roles.findLastIndex((x) => x !== "产物" && x !== "收率");
    if (lastProduct <= lastNonProduct) throw new Error("API 顺序错误：" + roles.join(","));
  });

  await step("界面组成列表产物行在最下方", async () => {
    await p.goto(`${BASE}/#/reaction/1`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=反应组成", { timeout: 15000 });
    const roles = await p.locator("tbody tr").evaluateAll(
      (rows) => rows.map((tr) => (tr.querySelector("td")?.textContent || "").trim()),
    );
    const lastProduct = roles.lastIndexOf("产物");
    const lastNonProduct = roles.findLastIndex((x) => x !== "产物" && x !== "收率");
    if (lastProduct <= lastNonProduct) throw new Error("界面顺序错误：" + roles.join(","));
    console.log("  行顺序:", roles.join(" → "));
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
console.log("console_errors:", errors.length ? errors : 0);
process.exitCode = r.every(Boolean) && errors.length === 0 ? 0 : 1;
