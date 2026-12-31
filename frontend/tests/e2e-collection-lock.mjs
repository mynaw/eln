// 库级锁定：一键定稿/解锁、默认库排除、锁定后写入守卫
// [子库功能已注释 2026-12-30，原测试代码保留在下方注释块中]
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8775";
const r = [];
const step = async (n, f) => {
  try { await f(); console.log("PASS ", n); r.push(1); }
  catch (e) { console.log("FAIL ", n, "\n  ", e.message); r.push(0); throw e; }
};

const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();
const errors = [];
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); });
p.on("pageerror", (e) => errors.push(String(e).slice(0, 200)));
p.on("dialog", (d) => d.accept());

let parentId = null;
const rids = [];
const hoverLib = (id) => p.locator(`[data-testid="sidebar-lib-reaction-${id}"]`).hover();

try {
  await p.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });

  await step("新建反应库与反应、默认库无行操作按钮、子库功能已关闭", async () => {
    const cr = await p.request.post(`${BASE}/api/collections`,
      { data: { name: "E2E锁定库", kind: "reaction" } });
    if (cr.status() !== 200) throw new Error("新建反应库失败：" + cr.status());
    parentId = (await cr.json()).id;
    const rr = await p.request.post(`${BASE}/api/reactions`,
      { data: { title: "E2E库内反应", collection_id: parentId } });
    if (rr.status() !== 200) throw new Error("新建反应失败：" + rr.status());
    rids.push((await rr.json()).id);

    // 带 parent_id 新建子库必须被拒绝
    const cc = await p.request.post(`${BASE}/api/collections`,
      { data: { name: "E2E锁定子库", kind: "reaction", parent_id: parentId } });
    if (cc.status() !== 400) throw new Error("子库功能未关闭：" + cc.status());

    await p.reload({ waitUntil: "networkidle" });
    await hoverLib(parentId);
    if (!(await p.locator(`[data-testid="sidebar-lock-reaction-${parentId}"]`).count())) {
      throw new Error("侧栏缺少锁定按钮");
    }
    if (!(await p.locator(`[data-testid="sidebar-sign-reaction-${parentId}"]`).count())) {
      throw new Error("侧栏缺少批量签名按钮");
    }
    // 默认库不显示任何行操作按钮
    const defaults = await (await p.request.get(`${BASE}/api/collections?kind=reaction`)).json();
    for (const c of defaults.items.filter((x) => x.is_default)) {
      const row = p.locator(`[data-testid="sidebar-lib-reaction-${c.id}"]`);
      await row.hover();
      if (await row.locator("button").count()) throw new Error("默认库仍有操作按钮");
      const r1 = await p.request.post(`${BASE}/api/collections/${c.id}/lock`, { data: { locked: true } });
      const r2 = await p.request.post(`${BASE}/api/collections/${c.id}/lock`,
        { data: { locked: true, sign: true } });
      if (r1.status() !== 400 || r2.status() !== 400) throw new Error("默认库未禁止锁定/归档");
      await hoverLib(parentId);
    }
  });

  await step("一键锁定本库：记录只读、禁止新增与删库、侧栏显示锁图标", async () => {
    await hoverLib(parentId);
    await p.locator(`[data-testid="sidebar-lock-reaction-${parentId}"]`).click();
    const dlg = p.locator(".fixed.inset-0").last();
    await dlg.waitFor({ timeout: 5000 });
    await dlg.locator('[data-testid="collection-lock-confirm"]').click();
    await dlg.locator('[data-testid="collection-lock-result"]').waitFor({ timeout: 10000 });
    const msg = await dlg.locator('[data-testid="collection-lock-result"]').innerText();
    if (!msg.includes("定稿 1 条")) throw new Error("锁定结果不含 1 条：" + msg);
    await dlg.getByRole("button", { name: "完成" }).click();
    await p.locator('[data-testid="collection-lock-notice"]').waitFor({ timeout: 5000 });

    const colls = (await (await p.request.get(`${BASE}/api/collections`)).json()).items;
    if (colls.find((c) => c.id === parentId)?.locked !== 1) throw new Error("本库未标记锁定");
    for (const rid of rids) {
      const bad = await p.request.patch(`${BASE}/api/reactions/${rid}`, { data: { conditions: "改" } });
      if (bad.status() !== 423) throw new Error(`反应 ${rid} 锁定后仍可改：${bad.status()}`);
    }
    const add = await p.request.post(`${BASE}/api/reactions`,
      { data: { title: "锁库内新增", collection_id: parentId } });
    if (add.status() !== 423) throw new Error("锁定库仍可新增：" + add.status());
    const del = await p.request.delete(`${BASE}/api/collections/${parentId}`);
    if (del.status() !== 423) throw new Error("锁定库仍可删除：" + del.status());
    await hoverLib(parentId);
    const row = p.locator(`[data-testid="sidebar-lock-reaction-${parentId}"]`);
    const txt = await row.getAttribute("title");
    if (!txt?.includes("解锁")) throw new Error("侧栏未切换为解锁按钮：" + txt);
  });

  await step("一键解锁后恢复编辑，批量签名弹窗可用", async () => {
    await hoverLib(parentId);
    await p.locator(`[data-testid="sidebar-lock-reaction-${parentId}"]`).click();
    let dlg = p.locator(".fixed.inset-0").last();
    await dlg.locator('[data-testid="collection-lock-confirm"]').click();
    await dlg.locator('[data-testid="collection-lock-result"]').waitFor({ timeout: 10000 });
    const msg = await dlg.locator('[data-testid="collection-lock-result"]').innerText();
    if (!msg.includes("恢复 1 条")) throw new Error("解锁结果不含 1 条：" + msg);
    await dlg.getByRole("button", { name: "完成" }).click();
    for (const rid of rids) {
      const ok = await p.request.patch(`${BASE}/api/reactions/${rid}`, { data: { conditions: "DMF" } });
      if (ok.status() !== 200) throw new Error(`反应 ${rid} 解锁后仍不可改：${ok.status()}`);
    }
    await hoverLib(parentId);
    await p.locator(`[data-testid="sidebar-sign-reaction-${parentId}"]`).click();
    dlg = p.locator(".fixed.inset-0").last();
    await dlg.waitFor({ timeout: 5000 });
    if (!(await dlg.locator('[data-testid="collection-sign-meaning"]').count())) {
      throw new Error("签名弹窗缺少签名含义");
    }
    await dlg.getByRole("button", { name: "取消" }).click();
  });

  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
  console.log(`PASS  全部 ${r.length} 项通过`);
} finally {
  /* [子库功能已注释 2026-12-30，原测试代码保留待恢复]
  let childId = null;
  // 原步骤 1：新建反应库与子库并各加一条反应
  //   const cc = await p.request.post(`${BASE}/api/collections`,
  //     { data: { name: "E2E锁定子库", kind: "reaction", parent_id: parentId } });
  //   childId = (await cc.json()).id;
  //   for (const [title, cid] of [["E2E父库反应", parentId], ["E2E子库反应", childId]]) { ... }
  // 原步骤 2：定稿 2 条、含子库 2 个、禁止在 childId 新增
  // 原步骤 3：解锁 2 条
  // 原清理：for (const cid of [childId, parentId].filter(Boolean)) { ... }
  */
  for (const cid of [parentId].filter(Boolean)) {
    await p.request.post(`${BASE}/api/collections/${cid}/lock`, { data: { locked: false } }).catch(() => {});
  }
  for (const rid of rids) await p.request.delete(`${BASE}/api/reactions/${rid}`).catch(() => {});
  for (const cid of [parentId].filter(Boolean)) {
    await p.request.delete(`${BASE}/api/collections/${cid}`).catch(() => {});
  }
  await b.close();
}
