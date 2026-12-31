// 反应多选导出：列表勾选若干反应 → 合并 PDF（含标签）/ 所选反应 .eln 包（含关联药剂）。
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8809";
const PY = process.env.PYTHON || "python";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};
const py = (code, arg) => execFileSync(PY, ["-c", code, arg], {
  encoding: "utf-8", windowsHide: true,
  env: { ...process.env, PYTHONIOENCODING: "utf-8" },
});
const pdfText = (file) => py(
  "import sys, pymupdf\n"
  + "d = pymupdf.open(sys.argv[1])\n"
  + "print('\\n'.join(p.get_text() for p in d))\n", file);
const elnRecords = (file) => JSON.parse(py(
  "import sys, zipfile, json\n"
  + "z = zipfile.ZipFile(sys.argv[1])\n"
  + "out = []\n"
  + "for n in z.namelist():\n"
  + "    if n.endswith('/record.json'):\n"
  + "        m = json.loads(z.read(n)).get('meta') or {}\n"
  + "        out.append({'type': m.get('type'), 'title': m.get('title') or m.get('name'), 'tags': m.get('tags')})\n"
  + "print(json.dumps(out, ensure_ascii=False))\n", file));

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
const errors = [];
p.on("pageerror", (e) => errors.push("pageerror: " + e.message));
p.on("console", (m) => {
  if (m.type() === "error" && !/Failed to load resource: the server responded with a status of 4\d\d/.test(m.text())) {
    errors.push("console: " + m.text());
  }
});
const created = [];
async function mkReaction(title, tags) {
  const c = await p.request.post(`${BASE}/api/reactions`, { data: { title } });
  if (c.status() !== 200) throw new Error("创建反应失败：" + c.status());
  const id = (await c.json()).id;
  created.push(id);
  const u = await p.request.patch(`${BASE}/api/reactions/${id}`, {
    data: { tags: tags.map((name) => ({ name, color: "#22c55e" })) },
  });
  if (u.status() !== 200) throw new Error("写入标签失败：" + u.status());
  return id;
}

try {
  const a = await mkReaction("__多选导出A__", ["成功", "反应不完全"]);
  const bId = await mkReaction("__多选导出B__", ["失败"]);
  const c = await mkReaction("__多选导出C__", ["成功"]);

  await p.goto(`${BASE}/#/reaction/${a}`, { waitUntil: "networkidle" });
  await p.waitForSelector("text=关键信息", { timeout: 20000 });
  const enterMulti = async () => {
    await p.locator('button[title="更多：导入导出与标签"]').click();
    await p.locator('[data-testid="menu-multi-export"]').click();
  };

  await step("反应列表进入多选，勾选 2 个反应后合并导出 PDF（含标签、不含未选）", async () => {
    await enterMulti();
    const row = (title) => p.locator('div[role="button"]').filter({ hasText: title }).first();
    await row("__多选导出A__").click();
    await row("__多选导出B__").click();
    await p.locator("text=已选 2").waitFor({ timeout: 5000 });
    await p.locator('[data-testid="multi-export-pdf"]').click();
    const note = p.locator('[data-testid="multi-export-note"]');
    await note.waitFor({ timeout: 30000 });
    const txt = await note.innerText();
    if (!txt.includes("已导出 2 个反应")) throw new Error("导出提示异常：" + txt);
    const path = await note.locator("code").innerText();
    if (!fs.existsSync(path)) throw new Error("PDF 未落盘：" + path);
    const text = pdfText(path).replace(/\s+/g, "");
    for (const want of ["__多选导出A__", "__多选导出B__", "成功、反应不完全", "失败"]) {
      if (!text.includes(want.replace(/\s+/g, ""))) throw new Error("PDF 缺内容：" + want);
    }
    if (text.includes("__多选导出C__")) throw new Error("PDF 含未勾选的 C");
  });

  await step("再次多选导出所选反应 .eln 包：只含勾选反应及关联药剂", async () => {
    await enterMulti();
    const row = (title) => p.locator('div[role="button"]').filter({ hasText: title }).first();
    await row("__多选导出A__").click();
    await row("__多选导出B__").click();
    await p.locator("text=已选 2").waitFor({ timeout: 5000 });
    await p.locator('[data-testid="multi-export-eln"]').click();
    const note = p.locator('[data-testid="multi-export-note"]');
    await note.waitFor({ timeout: 30000 });
    const txt = await note.innerText();
    if (!txt.includes("已导出 2 个反应（.eln 包")) throw new Error("导出提示异常：" + txt);
    const path = await note.locator("code").innerText();
    if (!fs.existsSync(path)) throw new Error(".eln 未落盘：" + path);
    const records = elnRecords(path).filter((x) => x.type === "reaction");
    const titles = records.map((x) => x.title);
    if (titles.length !== 2 || !titles.includes("__多选导出A__") || !titles.includes("__多选导出B__")) {
      throw new Error("ELN 记录不符：" + JSON.stringify(records));
    }
    if (titles.includes("__多选导出C__")) throw new Error("ELN 含未勾选的 C");
    const ra = records.find((x) => x.title === "__多选导出A__");
    if (ra.tags !== "成功、反应不完全") throw new Error("ELN 标签缺失：" + JSON.stringify(ra));
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
  console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
} finally {
  for (const id of created) await p.request.delete(`${BASE}/api/reactions/${id}`).catch(() => {});
  await b.close();
}
