// 删除库：弹窗确认 + 登录密码（账户模式）+ 条目收拢到对应默认库
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8775";
const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1400, height: 940 } })).newPage();
const errors = [];
p.on("console", (m) => { if (m.type() === "error") errors.push(m.text().slice(0, 200)); });
p.on("pageerror", (e) => errors.push(String(e).slice(0, 200)));

let cid = null, rid = null;
try {
  await p.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await p.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });

  const cr = await p.request.post(`${BASE}/api/collections`,
    { data: { name: "E2E待删库", kind: "reaction" } });
  if (cr.status() !== 200) throw new Error("新建库失败：" + cr.status());
  cid = (await cr.json()).id;
  const rr = await p.request.post(`${BASE}/api/reactions`,
    { data: { title: "E2E收拢反应", collection_id: cid } });
  rid = (await rr.json()).id;

  await p.reload({ waitUntil: "networkidle" });
  const row = p.locator(`[data-testid="sidebar-lib-reaction-${cid}"]`);
  await row.hover();
  await row.locator('button[title^="删除库"]').click();
  const dlg = p.locator(".fixed.inset-0").last();
  await dlg.waitFor({ timeout: 5000 });
  if (!(await dlg.getByText("需要登录密码确认").count())) {
    throw new Error("删除弹窗未显示密码确认说明");
  }
  const auth = (await (await p.request.get(`${BASE}/api/auth/status`)).json());
  if (auth.enabled && !(await dlg.locator('[data-testid="collection-delete-password"]').count())) {
    throw new Error("账户模式缺少登录密码输入框");
  }
  if (!auth.enabled && await dlg.locator('[data-testid="collection-delete-password"]').count()) {
    throw new Error("单用户模式不应要求登录密码");
  }
  await dlg.locator('[data-testid="collection-delete-confirm"]').click();
  await dlg.waitFor({ state: "hidden", timeout: 10000 });

  const cols = (await (await p.request.get(`${BASE}/api/collections?kind=reaction`)).json()).items;
  if (cols.some((c) => c.id === cid)) throw new Error("库未删除");
  const def = cols.find((c) => c.is_default);
  const detail = (await (await p.request.get(`${BASE}/api/reactions/${rid}`)).json()).record;
  if (detail.collection_id !== def.id) {
    throw new Error(`反应未收拢到默认库：${detail.collection_id} != ${def.id}`);
  }
  const defRow = p.locator(`[data-testid="sidebar-lib-reaction-${def.id}"]`);
  await defRow.hover();
  if (await defRow.locator("button").count()) throw new Error("默认库仍有操作按钮");
  const badRename = await p.request.patch(`${BASE}/api/collections/${def.id}`, { data: { name: "改名" } });
  const badDelete = await p.request.delete(`${BASE}/api/collections/${def.id}`);
  if (badRename.status() !== 400 || badDelete.status() !== 400) {
    throw new Error(`默认库未禁止改名/删除：${badRename.status()}/${badDelete.status()}`);
  }
  if (errors.length) throw new Error("console/page 错误：" + errors.join(" | "));
  console.log("PASS  删除库弹窗与收拢逻辑");
} finally {
  if (rid) await p.request.delete(`${BASE}/api/reactions/${rid}`).catch(() => {});
  if (cid) await p.request.delete(`${BASE}/api/collections/${cid}`).catch(() => {});
  await b.close();
}
