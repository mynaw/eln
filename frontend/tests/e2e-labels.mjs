// 批量标签与自定义尺寸：设置、列表菜单、多选、PDF 出图
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8768";
const r = [];
const step = async (n, f) => {
  try {
    await f();
    console.log("PASS ", n);
    r.push(1);
  } catch (e) {
    console.log("FAIL ", n, "\n  ", e.message);
    r.push(0);
    throw e;
  }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const ctx = await b.newContext({ viewport: { width: 1400, height: 900 } });
const p = await ctx.newPage();
p.on("dialog", (d) => d.accept());

const popups = [];
ctx.on("page", (pg) => {
  if (pg !== p) popups.push(pg);
});

try {
  await step("设置里能存自定义尺寸", async () => {
    await p.goto(BASE, { waitUntil: "networkidle" });
    await p.locator("button[title='设置']").click();
    await p.waitForSelector("text=标签尺寸", { timeout: 15000 });
    await p.getByRole("button", { name: /自定义尺寸/ }).click();
    const nums = p.locator(".fixed.inset-0 input[type=number]");
    await nums.nth(0).fill("80");        // 宽
    await nums.nth(1).fill("40");        // 高
    await p.getByRole("button", { name: "保存设置" }).click();
    await p.waitForSelector("text=已保存", { timeout: 10000 });
    const s = await (await p.request.get(`${BASE}/api/print/settings`)).json();
    if (s.preset !== "custom" || s.custom_w !== 80 || s.custom_h !== 40) {
      throw new Error("自定义尺寸没落库: " + JSON.stringify(s));
    }
    await p.keyboard.press("Escape");
    await p.waitForTimeout(200);
  });

  await step("列表菜单能打整列标签，且按自定义尺寸出图", async () => {
    await p.locator("button[title='更多：导入导出与标签']").click();
    await p.getByRole("button", { name: "打印本列表标签" }).click();
    await p.waitForSelector("text=批量打印标签", { timeout: 15000 });
    await p.waitForFunction(
      () => {
        const d = document.querySelector(".fixed.inset-0");
        return Boolean(d && /共\s*\d+\s*张/.test(d.innerText));
      },
      { timeout: 15000 },
    );
    const dlg = p.locator(".fixed.inset-0");
    const txt = await dlg.innerText();
    if (!/共\s*\d+\s*张/.test(txt)) throw new Error("没显示张数：" + txt.slice(0, 160));
    const box = p.locator(".fixed.inset-0 input[type=number]");
    if ((await box.nth(0).inputValue()) !== "80" || (await box.nth(1).inputValue()) !== "40") {
      throw new Error("没带到自定义宽高");
    }

    // 自定义大尺寸/多样品时 PDF 生成可能 >1.5s：等新窗口事件而不是固定睡眠
    const popupPromise = ctx.waitForEvent("page", { timeout: 15000 }).catch(() => null);
    await dlg.getByRole("button", { name: "生成 PDF" }).click();
    await popupPromise;
    for (let i = 0; i < 30 && !popups.length; i++) await p.waitForTimeout(200);
    if (!popups.length) throw new Error("没有打开新窗口（可能被拦）");
    const url = popups[popups.length - 1].url();
    if (!url.includes("/api/print/labels.pdf")) throw new Error("URL 不对: " + url);
    if (!url.includes("preset=custom")) throw new Error("没带自定义尺寸: " + url);

    const res = await p.request.get(url);
    if (res.status() !== 200) throw new Error("接口 " + res.status());
    if (!(res.headers()["content-type"] || "").includes("pdf")) throw new Error("不是 PDF");
    const n = Number(res.headers()["x-label-count"] || 0);
    if (n < 2) throw new Error("标签张数异常: " + n);
    for (const pg of popups) await pg.close().catch(() => undefined);
    popups.length = 0;
    await p.keyboard.press("Escape");
  });

  await step("多选后只打选中的记录", async () => {
    await p.locator("button[title='更多：导入导出与标签']").click();
    await p.getByRole("button", { name: "多选打印标签" }).click();
    const rows = p.locator("section [role='button']");
    await rows.nth(0).click();
    await rows.nth(1).click();
    await p.waitForSelector("text=已选 2", { timeout: 5000 });
    await p.getByRole("button", { name: "打印", exact: true }).click();
    const dlg = p.locator(".fixed.inset-0");
    await dlg.waitFor();
    await p.waitForFunction(
      () => {
        const d = document.querySelector(".fixed.inset-0");
        return Boolean(d && /共\s*\d+\s*张/.test(d.innerText));
      },
      { timeout: 15000 },
    );
    const txt = await dlg.innerText();
    if (!txt.includes("2 条记录")) throw new Error("条数不对：" + txt.slice(0, 80));
    await dlg.getByRole("button", { name: "生成 PDF" }).click();
    await p.waitForTimeout(1200);
    const url = popups[popups.length - 1]?.url() || "";
    const items = decodeURIComponent(url.split("items=")[1]?.split("&")[0] || "");
    if (items.split(",").length !== 2) throw new Error("items 不是 2 条: " + items);
    for (const pg of popups) await pg.close().catch(() => undefined);
    popups.length = 0;
    await p.keyboard.press("Escape");
  });

  await step("超出范围的自定义尺寸会被拒", async () => {
    const res = await p.request.put(`${BASE}/api/print/settings`, {
      data: { preset: "custom", copies: 1, fields: ["code"], custom_w: 5, custom_h: 3 },
    });
    if (res.status() !== 400) throw new Error("应拒绝 5×3mm，实际 " + res.status());
  });

  await step("清空 items 不会默认打全库", async () => {
    const res = await p.request.get(`${BASE}/api/print/labels.pdf?items=&preset=brady-38x19`);
    if (res.status() !== 400) throw new Error("应 400，实际 " + res.status());
  });

  // 收尾：把设置恢复成常规尺寸，别影响其他测试
  await p.request.put(`${BASE}/api/print/settings`, {
    data: {
      preset: "brady-38x19",
      copies: 2,
      fields: ["code", "cas", "formula", "mw", "date"],
      include_structure: true,
      a4_structure: true,
      custom_w: 80,
      custom_h: 40,
    },
  });
} finally {
  await b.close();
}
console.log(`\n${r.filter(Boolean).length}/${r.length} 通过`);
process.exit(r.every(Boolean) ? 0 : 1);
