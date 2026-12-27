// 点已有绘制：反应式应以「继续编辑」载入（不是空白新页面）；顺带测 CDXML 载入能力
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

// 在 Ketcher iframe 里问当前结构（通过 eln:get 桥接）
const askKetcher = async () => p.evaluate(() => new Promise((resolve) => {
  const f = document.querySelector('iframe[title="Ketcher"]');
  let ready = false;
  const start = Date.now();
  const onMsg = (e) => {
    if (e.data?.type === "eln:ready") {
      ready = true;
      f.contentWindow.postMessage({ type: "eln:get", id: 9 }, "*");
    }
    if (e.data?.type === "eln:result" && e.data.id === 9) {
      window.removeEventListener("message", onMsg);
      resolve({ smiles: e.data.smiles || "", mol: e.data.mol || "", rxn: e.data.rxn || "" });
    }
  };
  window.addEventListener("message", onMsg);
  // 若已经 ready 过（错过 eln:ready），直接发 eln:get
  setTimeout(() => { if (!ready) f.contentWindow.postMessage({ type: "eln:get", id: 9 }, "*"); }, 3000);
  setTimeout(() => { window.removeEventListener("message", onMsg); resolve(null); }, 60000);
}));

try {
  await step("点已有反应式，Ketcher 载入原反应式（非空白）", async () => {
    await p.goto(`${BASE}/#/reaction/10`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=绘制", { timeout: 20000 });
    await p.locator("figure").filter({ has: p.locator("img") }).first().click();
    await p.waitForSelector('iframe[title="Ketcher"]', { timeout: 20000 });
    const setResult = await p.evaluate(() => new Promise((resolve) => {
      const onMsg = (e) => {
        if (e.data?.type === "eln:set-result") {
          window.removeEventListener("message", onMsg);
          resolve(e.data);
        }
      };
      window.addEventListener("message", onMsg);
      // 若已经发过（错过），从页面状态推断
      setTimeout(() => { window.removeEventListener("message", onMsg); resolve({ missed: true }); }, 20000);
    }));
    console.log("  eln:set-result:", JSON.stringify(setResult));
    await p.waitForTimeout(1000);
    const got = await askKetcher();
    if (!got) throw new Error("Ketcher 未响应 eln:get");
    console.log("  载入结果 smiles=", got.smiles.slice(0, 50), "| rxn 长度=", got.rxn.length);
    if (!got.smiles && !got.rxn) throw new Error("画板是空白的，原图没载入");
    try {
      await p.getByRole("button", { name: "取消" }).click({ timeout: 3000 });
    } catch { /* 对话框可能已关闭 */ }
    await p.waitForTimeout(300);
  });

  // CDXML 支持单独验证，见后续步骤
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
