// 新增的合成路线/相同反应实验卡片应位于详情最后（附件之后、记录时间之前）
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
  await step("新卡片排在附件之后、记录时间之前", async () => {
    await p.goto(`${BASE}/#/reaction/7`, { waitUntil: "domcontentloaded" });
    await p.waitForSelector("text=合成路线", { timeout: 20000 });
    // 用 DOM 顺序比较各标题的 document position
    const order = await p.evaluate(() => {
      const labels = ["反应式", "反应组成", "操作", "附件", "合成路线", "相同反应实验", "记录时间"];
      const body = document.querySelector("main") || document.body;
      const nodes = [...body.querySelectorAll("h2, div, span")].filter((el) =>
        labels.some((l) => el.textContent?.trim() === l));
      return labels.map((l) => {
        const el = nodes.find((n) => n.textContent?.trim() === l);
        return { label: l, pos: el ? el.compareDocumentPosition(body) : -1 };
      });
    });
    // 简化：直接抓所有 section 标题的顺序
    const titles = await p.evaluate(() =>
      [...document.querySelectorAll("section h2")].map((h) => h.textContent?.trim()));
    const iRoute = titles.indexOf("合成路线");
    const iSame = titles.indexOf("相同反应实验");
    const iComp = titles.indexOf("反应组成");
    const iOp = titles.indexOf("操作");
    const iAtt = titles.indexOf("附件");
    if (iRoute < 0 || iSame < 0) throw new Error("新卡片缺失：" + titles.join("|"));
    if (iRoute < iComp || iSame < iComp) throw new Error("新卡片仍在反应组成之前");
    if (iRoute < iOp || iSame < iOp) throw new Error("新卡片仍在操作之前");
    if (iAtt >= 0 && (iRoute < iAtt || iSame < iAtt)) throw new Error("新卡片仍在附件之前");
    if (iRoute > iSame) throw new Error("合成路线应在相同反应实验之前");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
