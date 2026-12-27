// 22 模块接入：极性变化对话框 + rfpred Rf 预测（端到端）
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
  await step("反应详情有「极性变化」按钮，点击打开对话框", async () => {
    await p.goto(`${BASE}/#/reaction/10`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=极性变化", { timeout: 20000 });
    await p.getByRole("button", { name: "极性变化" }).click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.getByText("反应前 SMILES").waitFor({ timeout: 5000 });
    // 默认填了 reaction10 的反应物/产物
    const vals = await dlg.locator("input.font-mono").evaluateAll((els) => els.map((e) => e.value));
    if (!vals[0] || !vals[1]) throw new Error("没自动填入 scheme 的反应物/产物");
  });

  await step("点对比显示极性与官能团变化", async () => {
    const dlg = p.locator(".fixed.inset-0");
    await dlg.getByRole("button", { name: "对比", exact: true }).click();
    await dlg.getByText("结论：", { exact: false }).waitFor({ timeout: 10000 });
    const t = await dlg.innerText();
    if (!t.includes("logP") || !t.includes("TPSA")) throw new Error("缺描述符表");
  });

  await step("点预测 Rf 得到反应前后数值", async () => {
    const dlg = p.locator(".fixed.inset-0");
    await dlg.getByRole("button", { name: "预测 Rf" }).click();
    await dlg.getByText("反应后 Rf ≈", { exact: false }).waitFor({ timeout: 20000 });
    const t = await dlg.innerText();
    const m = t.match(/Rf ≈\s*([\d.]+)/g);
    if (!m || m.length < 2) throw new Error("Rf 结果不全：" + JSON.stringify(m));
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
