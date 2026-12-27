// 收率行可删除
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
  await step("收率行有删除按钮", async () => {
    await p.goto(`${BASE}/#/reaction/10`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=反应组成", { timeout: 20000 });
    const card = p.locator("section").filter({ hasText: "反应组成" }).first();
    const row = card.locator("tbody tr").filter({ hasText: "收率" }).first();
    await row.locator("button[title='删除收率行']").waitFor({ timeout: 5000 });
  });

  await step("点删除后收率行消失", async () => {
    const card = p.locator("section").filter({ hasText: "反应组成" }).first();
    const before = await card.locator("tbody tr").count();
    await card.locator("tbody tr").filter({ hasText: "收率" }).first()
      .locator("button[title='删除收率行']").click();
    await p.waitForTimeout(1200);
    const after = await card.locator("tbody tr").count();
    if (after !== before - 1) throw new Error(`行数没减少：${before} → ${after}`);
    // API 也确认库里没了
    const d = await (await p.request.get(`${BASE}/api/reactions/10`)).json();
    if (d.comps.some((x) => x.role === "收率")) throw new Error("库里还有收率行");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
