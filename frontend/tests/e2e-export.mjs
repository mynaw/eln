// 设置 → 导出：自动保存到 exports/，显示路径；DOCX/PDF 矢量、.eln RO-Crate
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

const openExport = async () => {
  await p.locator("button[title='设置']").click();
  const dlg = p.locator(".fixed.inset-0");
  await dlg.getByRole("button", { name: "导出", exact: true }).click();
  await dlg.getByText(".eln 导出范围").waitFor({ timeout: 15000 });
};

const savedPath = async () => {
  const dlg = p.locator(".fixed.inset-0");
  await dlg.getByText("已导出并保存到").waitFor({ timeout: 45000 });
  return await dlg.locator("code").first().innerText();
};

try {
  await step("设置里有导出 tab，含三种格式", async () => {
    await p.goto(`${BASE}/#/sample/1`, { waitUntil: "networkidle" });
    await p.waitForSelector("text=关键信息", { timeout: 20000 });
    await openExport();
    const t = await p.locator(".fixed.inset-0").innerText();
    for (const label of ["DOCX", "PDF", ".eln 包", "矢量"]) {
      if (!t.includes(label)) throw new Error("缺：" + label);
    }
    // .eln 只保留范围区里的一个导出按钮，不再在顶部重复
    if (await p.locator(".fixed.inset-0").getByRole("button", { name: /\.eln 包/ }).count() !== 1) {
      throw new Error(".eln 导出按钮应只有一个");
    }
  });

  await step("DOCX 自动保存并显示路径", async () => {
    await p.locator(".fixed.inset-0").getByRole("button", { name: /DOCX/ }).click();
    const path = await savedPath();
    if (!path.includes("exports") || !path.endsWith(".docx")) throw new Error("路径不对：" + path);
  });

  await step("PDF 自动保存并显示路径", async () => {
    await p.locator(".fixed.inset-0").getByRole("button", { name: /PDF/ }).click();
    const path = await savedPath();
    if (!path.includes("exports") || !path.endsWith(".pdf")) throw new Error("路径不对：" + path);
  });

  await step(".eln 包自动保存并显示路径", async () => {
    await p.locator(".fixed.inset-0").getByRole("button", { name: "下载 .eln 包" }).click();
    const path = await savedPath();
    if (!path.includes("exports") || !path.endsWith(".eln.zip")) throw new Error("路径不对：" + path);
  });

  await step("有「打开所在文件夹」按钮", async () => {
    const n = await p.locator(".fixed.inset-0").getByRole("button", { name: "打开所在文件夹" }).count();
    if (!n) throw new Error("缺按钮");
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
