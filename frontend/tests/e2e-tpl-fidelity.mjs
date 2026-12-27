// 反应模板块内容保真：从当前反应另存模板 → 应用后 text/chem/step/table/calc 内容不丢失
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const TAG = String(Date.now() % 100000);
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const api = async (path, data) => {
  const res = await fetch(BASE + path, data === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error(`${path} -> ${res.status} ${await res.text()}`);
  return res.json();
};
const listIds = async (title) => {
  const list = await api("/api/reactions");
  const items = Array.isArray(list) ? list : (list.items || []);
  return items.find((x) => x.title === title)?.id ?? null;
};

const blocks = [
  { kind: "text", content: { md: "**氮气保护**下加料" } },
  { kind: "chem", content: { smiles: "CCO", caption: "乙醇" } },
  { kind: "step", content: { title: "加料-step", time: "10:00", body: "分批加入", done: false } },
  { kind: "table", content: { cols: ["SUB", "EQ"], rows: [["7-52-1", "1.2"]] } },
  { kind: "calc", content: { expr: "1+1", note: "=2" } },
];

const rid = (await api("/api/reactions", { title: `E2E块保真-${TAG}` })).id;
for (const blk of blocks) {
  await api("/api/blocks", {
    owner_type: "reaction", owner_id: rid, kind: blk.kind, content: blk.content,
  });
}

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 160)); });

try {
  const tplName = `块保真模板-${TAG}`;
  const newTitle = `E2E块保真应用-${TAG}`;

  await step("从当前反应另存为模板（含 5 种笔记块）", async () => {
    await p.goto(`${BASE}/#/reaction/${rid}`, { waitUntil: "networkidle" });
    await p.locator("[data-testid='tpl-manager-btn']").click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.locator("[data-testid='tpl-tab-reaction']").click();
    await dlg.locator("[data-testid='tpl-r-save']").waitFor({ timeout: 5000 });
    await dlg.locator("input").first().fill(tplName);
    await dlg.locator("[data-testid='tpl-r-save']").click();
    await dlg.getByText(tplName, { exact: true }).first().waitFor({ timeout: 5000 });
  });

  await step("应用模板建新反应，5 种笔记块内容完整保留并显示", async () => {
    const dlg = p.locator(".fixed.inset-0");
    const row = dlg.locator("div[data-testid^='tpl-r-item-']").filter({ hasText: tplName }).first();
    await row.getByRole("button", { name: "应用", exact: true }).click();
    const input = row.locator("input[placeholder='新反应标题']");
    await input.fill(newTitle);
    await input.press("Enter");
    await p.waitForFunction(() => !document.querySelector(".fixed.inset-0"), { timeout: 15000 });
    let nid = null;
    for (let i = 0; i < 20 && !nid; i++) {
      nid = await listIds(newTitle);
      if (!nid) await p.waitForTimeout(250);
    }
    if (!nid) throw new Error("没找到应用模板创建的新反应");
    await p.goto(`${BASE}/#/reaction/${nid}`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=反应组成", { timeout: 15000 });
    await p.getByText("分批加入").waitFor({ timeout: 10000 });
    const body = await p.locator("main").innerText();
    for (const s of ["氮气保护下加料", "乙醇", "加料-step", "10:00", "分批加入",
                     "SUB", "EQ", "7-52-1", "1+1", "=2"]) {
      if (!body.includes(s)) throw new Error("应用后缺少块内容：" + s);
    }
    const detail = await api(`/api/reactions/${nid}`);
    const got = detail.blocks.map((x) => ({ kind: x.kind, content: x.content }));
    if (JSON.stringify(got) !== JSON.stringify(blocks)) {
      throw new Error("块内容未保真：\n got=" + JSON.stringify(got) + "\n want=" + JSON.stringify(blocks));
    }
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过 | console_errors=${errors.length}`);
if (errors.length) console.log("ERRORS:", errors.slice(0, 5));
process.exit(r.every(Boolean) && errors.length === 0 ? 0 : 1);
