// 审计修复回归（前端）：
//   P1-3 搜索残留导致日历/哈希/新建打开错误记录
//   P2-2 检索失败被当成“没有匹配”、清空/切模式后“检索中…”卡死、列表失败仍显示旧集合数据
//   P2-9 操作模板空值校验可达
//   P2-10 标签连续修改不丢 / 中文 IME 不误提交 / 组分内联错误可见 / 弹窗脏值与保存中保护 / editBlock 红点
//   P2-11 导出范围文案与禁用
//   P3-5 960 宽无横向溢出
//   P3-6 未登录页不发 /api/ui-ready，登录成功后就绪只发一次
//   以及：操作摘要展示与编辑标签、样本不显示 collection_path、备份删除/未登记附件清理、版本 before_restore 只读
//
// 不依赖后端与数据库：所有 /api 请求由 page.route 返回固定夹具（可模拟延迟/500）。
// 运行：
//   cd frontend
//   cmd /c "npm run build"
//   cmd /c "npx vite preview --port 4173 --strictPort"      # 另一个终端，或只起任意静态服务托管 dist
//   node tests/e2e-audit-fixes.mjs                          # 默认 BASE=http://localhost:4173
// 也可 BASE=http://127.0.0.1:4173 node tests/e2e-audit-fixes.mjs。
// 需要本机 Edge（playwright channel=msedge）。

import { chromium } from "playwright";

const BASE = process.env.BASE || "http://localhost:4173";
const now = "2026-12-26 10:00:00";

const results = [];
const pageErrors = [];
const consoleErrors = [];

// ---------------------------------------------------------------- 夹具
const state = {
  accountMode: false,
  loggedIn: false,
  uiReadyHits: 0,
  newReactionId: 99,
  reactions: [
    { id: 16, code: "7-48", title: "M-cpba氧化", conditions: "DCM, 0 ℃", yield_pct: 82, collection_id: 1, updated: now, locked: 0, n_comps: 2, n_atts: 0, tags: null },
    { id: 17, code: "7-49", title: "BzCl二次保护", conditions: "Py, DCM, 0 ℃", yield_pct: 76, collection_id: 1, updated: now, locked: 0, n_comps: 3, n_atts: 0, tags: null },
    { id: 18, code: "7-50", title: "脱保护", conditions: "TFA, DCM", yield_pct: null, collection_id: 1, updated: now, locked: 0, n_comps: 0, n_atts: 0, tags: null },
  ],
  samples: [
    { id: 1, code: "S-001", name: "底物A", cas: "100-00-1", formula: "C10H12O3", mw: 180.16, purity: "98%", state: "固体", location: "A1", collection_id: null, updated: now, has_mol: 1, roles: "反应物", tags: null },
    { id: 2, code: "S-002", name: "BzCl", cas: "98-88-4", formula: "C7H5ClO", mw: 140.57, purity: "AR", state: "液体", location: "B2", collection_id: null, updated: now, has_mol: 1, roles: "试剂", tags: null },
    { id: 3, code: "S-003", name: "M-cpba", cas: "94-71-3", formula: "C7H5ClO3", mw: 218.59, purity: "85%", state: "固体", location: "C3", collection_id: null, updated: now, has_mol: 0, roles: "试剂", tags: null },
  ],
  sample1: {
    kind: "sample",
    record: {
      ...null,
      id: 1, code: "S-001", name: "底物A", cas: "100-00-1", formula: "C10H12O3", mw: 180.16,
      purity: "98%", state: "固体", location: "A1", collection_id: null, updated: now,
      has_mol: 1, roles: "反应物", tags: null, anomer: null,
      // 这个字段即使被后端返回，也不应该在药剂详情头部展示
      collection_path: "不应显示的路径XYZ",
      smiles: "COc1ccc(C)cc1", amount: 10, unit: "g", note: null, created: "2026-11-01 09:00:00",
      locked: 0, supplier: null, batch: null, expiry_date: null, storage_cond: null,
      opened_date: null, stock_min: null, hazard: null, sds_url: null, hazard_class: null,
      control_type: null, filing_no: null, dual_lock: null,
    },
    attachments: [], drawings: [], blocks: [], comps: [],
  },
  reaction17: {
    kind: "reaction",
    record: {
      id: 17, code: "7-49", title: "BzCl二次保护", conditions: "Py, DCM, 0 ℃",
      yield_pct: 76, collection_id: 1, updated: now, locked: 0, n_comps: 3, n_atts: 0,
      tags: JSON.stringify([
        { name: "标签A", color: "#ef4444" },
        { name: "标签B", color: "#3b82f6" },
      ]),
      procedure: "氮气保护下，将 BzCl 滴加到反应液中，0 ℃ 搅拌 2 h。",
      note: null, created: "2026-12-04 09:12:00", collection_path: "项目A",
    },
    attachments: [],
    drawings: [],
    blocks: [
      { id: 1, kind: "text", content: { md: "## 操作步骤\n1. 氮气保护\n2. 滴加 BzCl\n3. 0 ℃ 搅拌 2 h" }, created: "2026-12-04 09:20:00" },
    ],
    comps: [
      { id: 1, role: "反应物", equivalents: 1, amount: 2.5, unit: "g", actual: null, label: null, sample_id: 1, s_name: "底物A", s_code: "S-001", s_mw: 180.16, mw: null, s_formula: "C10H12O3", has_mol: 1 },
      { id: 2, role: "试剂", equivalents: 1.2, amount: 1.5, unit: "g", actual: null, label: null, sample_id: 2, s_name: "BzCl", s_code: "S-002", s_mw: 140.57, mw: null, s_formula: "C7H5ClO", has_mol: 1 },
      { id: 3, role: "产物", equivalents: null, amount: null, unit: "g", actual: null, label: null, sample_id: null, s_name: null, s_code: null, s_mw: null, mw: 260.0, s_formula: null, has_mol: 0 },
    ],
  },
  reaction99: null,
  templates: [],
  templateSeq: 100,
  templateDelayMs: 0,
  rtemplates: [],
  // 标签 PATCH
  tagPatchBodies: [],
  tagPatchDelayMs: 0,
  tagPatchInFlight: 0,
  tagPatchMaxInFlight: 0,
  // 组分 PATCH
  componentPatches: [],
  failComponentPatch: false,
  componentPatchDelayMs: 0,
  // 检索
  searchMode: "ok", // ok | fail | slow
  searchDelayMs: 2200,
  // 列表
  failReactions: false,
  // 备份 / 孤儿附件
  backups: [
    { name: "backup_20261225_100000_aaaaaaaa", dir: "D:\\workspace\\Buddy\\23_ELN2\\user_backups\\backup_20261225_100000_aaaaaaaa", created: "2026-12-25 10:00:00", files: 8, kind: "manual" },
    { name: "backup_20261224_090000_bbbbbbbb_prerestore", dir: "D:\\workspace\\Buddy\\23_ELN2\\user_backups\\backup_20261224_090000_bbbbbbbb_prerestore", created: "2026-12-24 09:00:00", files: 8, kind: "pre_restore", note: "恢复前自动备份" },
  ],
  deletedBackups: [],
  orphans: [
    { path: "D:\\workspace\\Buddy\\23_ELN2\\data\\attachments\\orphans\\a.png", size: 2048 },
    { path: "D:\\workspace\\Buddy\\23_ELN2\\data\\attachments\\orphans\\b.txt", size: 1024 },
  ],
  orphanCleanupBodies: [],
  versions: [
    { kind: "save", created: "2026-12-25 10:00:00", fields: { title: "旧标题" }, n_blocks: 1, n_drawings: 0, n_components: 2, n_attachments: 2 },
    { kind: "save", created: "2026-12-25 11:00:00", fields: { title: "旧标题2" }, n_blocks: 1, n_drawings: 0, n_components: 2, n_attachments: 2 },
    { kind: "before_restore", created: "2026-12-25 11:00:00", fields: { title: "恢复前" }, n_blocks: 2, n_drawings: 0, n_components: 3, n_attachments: 2 },
    { kind: "finalize", created: "2026-12-25 12:00:00", fields: { title: "定稿" }, n_blocks: 2, n_drawings: 1, n_components: 3, n_attachments: 1 },
  ],
  unhandled: [],
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
async function poll(fn, desc, timeout = 7000) {
  const start = Date.now();
  let lastErr = null;
  while (Date.now() - start < timeout) {
    try { if (await fn()) return; } catch (e) { lastErr = e; }
    await sleep(50);
  }
  throw new Error(`等待超时：${desc}${lastErr ? "（" + lastErr.message + "）" : ""}`);
}

// 把夹具恢复为初始状态（用于独立步骤之间）
function resetMutable() {
  state.reactions = state.reactions.filter((r) => r.id !== state.newReactionId);
  state.reaction99 = null;
  state.reaction17.record.tags = JSON.stringify([
    { name: "标签A", color: "#ef4444" },
    { name: "标签B", color: "#3b82f6" },
  ]);
  state.reaction17.comps[0].mw = null;
  state.reaction17.comps[0].equivalents = 1;
  state.reaction17.comps[0].amount = 2.5;
  state.reaction17.blocks = [
    { id: 1, kind: "text", content: { md: "## 操作步骤\n1. 氮气保护\n2. 滴加 BzCl\n3. 0 ℃ 搅拌 2 h" }, created: "2026-12-04 09:20:00" },
  ];
  state.tagPatchBodies = [];
  state.tagPatchInFlight = 0;
  state.tagPatchMaxInFlight = 0;
  state.tagPatchDelayMs = 0;
  state.componentPatches = [];
  state.failComponentPatch = false;
  state.componentPatchDelayMs = 0;
  state.searchMode = "ok";
  state.searchDelayMs = 2200;
  state.failReactions = false;
  state.templates = [];
  state.templateDelayMs = 0;
  state.backups = [
    { name: "backup_20261225_100000_aaaaaaaa", dir: "D:\\workspace\\Buddy\\23_ELN2\\user_backups\\backup_20261225_100000_aaaaaaaa", created: "2026-12-25 10:00:00", files: 8, kind: "manual" },
    { name: "backup_20261224_090000_bbbbbbbb_prerestore", dir: "D:\\workspace\\Buddy\\23_ELN2\\user_backups\\backup_20261224_090000_bbbbbbbb_prerestore", created: "2026-12-24 09:00:00", files: 8, kind: "pre_restore", note: "恢复前自动备份" },
  ];
  state.orphans = [
    { path: "D:\\workspace\\Buddy\\23_ELN2\\data\\attachments\\orphans\\a.png", size: 2048 },
    { path: "D:\\workspace\\Buddy\\23_ELN2\\data\\attachments\\orphans\\b.txt", size: 1024 },
  ];
  state.orphanCleanupBodies = [];
}

const SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>';

async function handleApi(route) {
  const req = route.request();
  const url = new URL(req.url());
  const p = url.pathname;
  const method = req.method();
  let body = null;
  if (method !== "GET" && method !== "HEAD") {
    try { body = req.postDataJSON(); } catch { body = null; }
  }
  const json = (obj, status = 200) =>
    route.fulfill({ status, contentType: "application/json; charset=utf-8", body: JSON.stringify(obj) });
  const q = (url.searchParams.get("q") || "").trim().toLowerCase();

  // ---- 认证 / 就绪 ----
  if (p === "/api/auth/status") {
    if (state.accountMode) {
      const me = { id: "u_1", name: "审计员", role: "admin", quota_mb: 0, created: now };
      return json({
        enabled: true,
        me: state.loggedIn ? me : null,
        users: state.loggedIn ? [] : [{ id: "u_1", name: "admin", role: "admin", quota_mb: 0, created: now }],
        can_register: false, admin: null, env_locked: false,
      });
    }
    return json({ enabled: false, me: null, users: [], can_register: false, admin: null, env_locked: false });
  }
  if (p === "/api/ui-ready") {
    state.uiReadyHits += 1;
    // 未登录时真正的后端会 401；修复后登录页不应发出这个请求
    if (state.accountMode && !state.loggedIn) return json({ detail: "未登录" }, 401);
    return json({ ok: true });
  }
  if (p === "/api/auth/login" && method === "POST") {
    state.loggedIn = true;
    return json({ ok: true, user: { id: "u_1", name: "审计员", role: "admin", quota_mb: 0, created: now } });
  }
  if (p === "/api/cas-key/status") return json({ masked: "" });
  if (p === "/api/client-log") return json({ ok: true });

  // ---- 基础数据 ----
  if (p === "/api/health") {
    return json({ ok: true, db: "D:\\workspace\\Buddy\\23_ELN2\\data\\eln.db", samples: state.samples.length, reactions: state.reactions.length, attachments: 1 });
  }
  if (p === "/api/collections") {
    return json({ items: [{ id: 1, name: "项目A", parent_id: null, samples: 0, reactions: 3 }], orphan: { samples: 0, reactions: 0 } });
  }
  if (p === "/api/tags") return json({ ok: true, samples: [], reactions: [] });

  if (p === "/api/samples" && method === "GET") {
    return json(state.samples.filter((s) => !q || s.name.toLowerCase().includes(q) || (s.code || "").toLowerCase().includes(q)));
  }
  if (p === "/api/reactions" && method === "GET") {
    if (state.failReactions) return json({ detail: "模拟列表读取失败" }, 500);
    const coll = url.searchParams.get("collection") || "all";
    let items = state.reactions;
    if (coll === "orphan") items = [];
    else if (coll !== "all") items = items.filter((r) => String(r.collection_id) === coll);
    if (q) items = items.filter((r) => r.title.toLowerCase().includes(q) || (r.code || "").toLowerCase().includes(q));
    return json(items);
  }
  if (p === "/api/samples/1" && method === "GET") return json(state.sample1);
  if (p === "/api/reactions/17" && method === "GET") return json(state.reaction17);
  if (p === "/api/reactions/17" && method === "PATCH") {
    const rec = state.reaction17.record;
    if (body) {
      for (const key of ["title", "code", "conditions", "yield_pct", "procedure", "note", "collection_id"]) {
        if (key in body) rec[key] = body[key];
      }
      if ("tags" in body) {
        const names = Array.isArray(body.tags) ? body.tags.map((t) => t.name) : [];
        state.tagPatchBodies.push(names);
        state.tagPatchInFlight += 1;
        state.tagPatchMaxInFlight = Math.max(state.tagPatchMaxInFlight, state.tagPatchInFlight);
        if (state.tagPatchDelayMs) await sleep(state.tagPatchDelayMs);
        rec.tags = JSON.stringify(body.tags);
        state.tagPatchInFlight -= 1;
      }
    }
    return json({ ok: true });
  }
  if (p === "/api/reactions/99" && method === "GET") {
    if (!state.reaction99) return json({ detail: "记录不存在" }, 404);
    return json(state.reaction99);
  }
  {
    const rm = /^\/api\/reactions\/(\d+)$/.exec(p);
    if (rm && method === "GET") {
      const id = Number(rm[1]);
      if (id === 17) return json(state.reaction17);
      const item = state.reactions.find((r) => r.id === id);
      if (item) {
        return json({
          kind: "reaction",
          record: { ...item, procedure: "", note: null, created: now, collection_path: "项目A" },
          attachments: [], drawings: [], blocks: [], comps: [],
        });
      }
      return json({ detail: "记录不存在" }, 404);
    }
  }
  if (p === "/api/reactions" && method === "POST") {
    const id = state.newReactionId;
    const rec = {
      id, code: body?.code || null, title: body?.title || "", conditions: body?.conditions || "",
      yield_pct: body?.yield_pct ?? null, collection_id: body?.collection_id ?? 1,
      updated: now, locked: 0, n_comps: 0, n_atts: 0, tags: body?.tags ?? null,
      procedure: body?.procedure || "", note: body?.note || null,
      created: now, collection_path: "项目A",
    };
    state.reaction99 = { kind: "reaction", record: rec, attachments: [], drawings: [], blocks: [], comps: [] };
    state.reactions = [...state.reactions.filter((r) => r.id !== id), rec];
    return json({ id });
  }
  if (p === "/api/samples/1" && method === "PATCH") return json({ ok: true });
  if (p === "/api/reactions/99" && method === "PATCH") return json({ ok: true });

  const compMatch = /^\/api\/components\/(\d+)$/.exec(p);
  if (compMatch && method === "PATCH") {
    if (state.failComponentPatch) {
      if (state.componentPatchDelayMs) await sleep(state.componentPatchDelayMs);
      return json({ detail: "模拟组分保存失败" }, 500);
    }
    const comp = state.reaction17.comps.find((c) => c.id === Number(compMatch[1]));
    if (comp && body) {
      Object.assign(comp, body);
      state.componentPatches.push({ id: comp.id, body });
    }
    if (state.componentPatchDelayMs) await sleep(state.componentPatchDelayMs);
    return json({ ok: true });
  }
  if (p === "/api/reactions/17/recalc" && method === "POST") return json({ changed: 0, note: "重算完成" });
  if (p === "/api/reactions/17/yield" && method === "POST") return json({ ok: true, pct: null, note: "—" });

  if (p.startsWith("/api/sign/status/")) return json({ ok: true, signed: false, pw_set: false });
  if (p.startsWith("/api/routes/reaction/")) return json({ ok: true, node: null, upstream: [], downstream: [] });
  if (p.startsWith("/api/routes/same-reaction/")) return json({ ok: true, canonical: "", experiments: [] });

  if (p === "/api/calendar") {
    const y = Number(url.searchParams.get("year") || 2026);
    const m = Number(url.searchParams.get("month") || 12);
    const mm = String(m).padStart(2, "0");
    return json({
      year: y, month: m,
      events: {
        [`${y}-${mm}-04`]: [{ kind: "reaction", id: 17, title: "BzCl二次保护", time: `${y}-${mm}-04 09:12:00` }],
        [`${y}-${mm}-10`]: [{ kind: "reaction", id: 16, title: "M-cpba氧化", time: `${y}-${mm}-10 11:00:00` }],
      },
    });
  }

  if (p === "/api/search") {
    if (state.searchMode === "fail") return json({ detail: "模拟检索服务异常" }, 500);
    if (state.searchMode === "slow") await sleep(state.searchDelayMs);
    return json({
      mode: url.searchParams.get("mode") || "sub",
      items: [
        { kind: "reaction", id: 16, title: "M-cpba氧化", sub: "反应 · 7-48", score: 0.87 },
        { kind: "sample", id: 3, title: "M-cpba", sub: "药剂 · S-003", score: 0.91 },
      ],
    });
  }

  // ---- 模板 ----
  if (p === "/api/templates" && method === "GET") return json(state.templates);
  if (p === "/api/templates" && method === "POST") {
    if (state.templateDelayMs) await sleep(state.templateDelayMs);
    const t = { id: state.templateSeq++, name: body?.name || "", kind: "text", content: body?.content || "" };
    state.templates.push(t);
    return json({ id: t.id });
  }
  if (/^\/api\/templates\/\d+$/.test(p) && method === "DELETE") return json({ ok: true });
  if (p === "/api/rtemplates" && method === "GET") return json({ ok: true, items: state.rtemplates });
  if (p === "/api/rtemplates" && method === "POST") return json({ ok: true, id: 1 });

  // ---- 版本 ----
  if (p === "/api/versions/reaction/17") return json({ items: state.versions });
  if (p === "/api/versions/sample/1") return json({ items: [] });

  // ---- 设置 / 备份 / 附件清理 ----
  if (p === "/api/print/settings") {
    return json({
      preset: "brady-25x12", copies: 1, fields: ["name"], include_structure: false,
      a4_structure: false, custom_w: 60, custom_h: 30,
    });
  }
  if (p === "/api/backup/user-data/list") {
    return json({ ok: true, dir: "D:\\workspace\\Buddy\\23_ELN2\\user_backups", items: state.backups });
  }
  if (p.startsWith("/api/backup/user-data/") && method === "DELETE") {
    const name = decodeURIComponent(p.slice("/api/backup/user-data/".length));
    state.backups = state.backups.filter((b) => b.name !== name);
    state.deletedBackups.push(name);
    return json({ ok: true, name });
  }
  if (p === "/api/attachments/orphans" && method === "GET") {
    const total = state.orphans.reduce((n, it) => n + it.size, 0);
    return json({ ok: true, items: state.orphans, total_bytes: total, count: state.orphans.length });
  }
  if (p === "/api/attachments/orphans/cleanup" && method === "POST") {
    const paths = Array.isArray(body?.paths) ? body.paths : [];
    state.orphanCleanupBodies.push(paths);
    const before = state.orphans.length;
    state.orphans = state.orphans.filter((it) => !paths.includes(it.path));
    return json({ ok: true, removed: before - state.orphans.length });
  }

  // ---- 静态资源：结构图返回极小 SVG，避免图片 404 噪音 ----
  if (p.startsWith("/api/structure/") || p.startsWith("/api/effects/")) {
    return route.fulfill({ status: 200, contentType: "image/svg+xml", body: SVG });
  }

  state.unhandled.push(`${method} ${p}`);
  return json({ ok: true });
}

// ---------------------------------------------------------------- 浏览器 / 页面
const browser = await chromium.launch({ channel: "msedge", headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
page.setDefaultTimeout(10000);
page.setDefaultNavigationTimeout(20000);

// window.confirm / alert 的处理：默认接受；测试“脏弹窗关闭确认”时可临时切成 dismiss
let dialogAction = "accept";
let lastDialog = null;
page.on("dialog", async (d) => {
  lastDialog = { type: d.type(), message: d.message() };
  try { await (dialogAction === "dismiss" ? d.dismiss() : d.accept()); } catch { /* 页面可能已关闭 */ }
  dialogAction = "accept";
});
page.on("pageerror", (e) => pageErrors.push(e.message));
page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text().slice(0, 200)); });

await page.route("**/api/**", async (route) => {
  try { await handleApi(route); } catch (e) {
    const msg = String(e?.message || e);
    if (!/Target closed|already handled|Route is already handled|Request is already handled|Target page, context or browser has been closed/i.test(msg)) {
      console.log("MOCK HANDLER ERROR:", msg);
    }
    try { await route.fulfill({ status: 200, contentType: "application/json", body: "{}" }); } catch { /* ignore */ }
  }
});

// ---------------------------------------------------------------- 工具
const searchInput = () => page.getByPlaceholder("搜索名称 / 编号 / CAS");
const modeSelect = () => page.getByTitle("检索方式");
const listPane = () => page.locator("section").filter({ has: page.locator('button[title="更多：导入导出与标签"]') });
const sidebar = () => page.locator("aside");
const main = () => page.locator("main");
const topDialog = () => page.locator("[data-eln-dialog]").last();
const h1 = () => page.locator("main h1");

async function openReaction17() {
  await page.goto(`${BASE}/#/reaction/17`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector("text=反应组成", { timeout: 15000 });
  await page.waitForTimeout(350);
}
async function openSample1() {
  await page.goto(`${BASE}/#/sample/1`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector("text=关键信息", { timeout: 15000 });
  await page.waitForTimeout(300);
}
async function closeDialogByEsc() {
  await page.keyboard.press("Escape");
  await page.waitForTimeout(120);
}
async function openSettingsTab(name) {
  // 防御：如果上一步留下弹窗（同 URL 的 goto 不会重载），先关掉，避免浮层拦截点击
  for (let i = 0; i < 3 && (await page.locator("[data-eln-dialog]").count()) > 0; i++) {
    await page.keyboard.press("Escape");
    await page.waitForTimeout(150);
  }
  await page.locator('button[title="设置"]').click();
  const dlg = topDialog();
  await dlg.waitFor({ state: "visible", timeout: 5000 });
  await dlg.getByRole("button", { name, exact: true }).click();
  await page.waitForTimeout(200);
  return dlg;
}

const step = async (name, fn) => {
  try {
    await fn();
    results.push(true);
    console.log("PASS ", name);
  } catch (e) {
    results.push(false);
    console.log("FAIL ", name, "\n   ", e?.message || e);
    try { await page.keyboard.press("Escape"); } catch { /* ignore */ }
  }
};

try {
  // ------------------------------------------------------------ 0. 首屏
  await step("首屏（单用户）加载并显示列表与详情", async () => {
    resetMutable();
    state.accountMode = false;
    state.loggedIn = false;
    state.uiReadyHits = 0;
    await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
    await listPane().waitFor({ timeout: 5000 });
    await poll(() => listPane().getByText("底物A").count(), "首屏默认药剂列表出现 底物A");
    await listPane().getByRole("button", { name: /^反应\s*\d+$/ }).click();
    await poll(() => listPane().getByText("M-cpba氧化").count(), "反应列表出现 M-cpba氧化");
    await poll(() => state.uiReadyHits >= 1, "单用户就绪后调用 /api/ui-ready");
  });

  // ------------------------------------------------------------ 1. P3-5 960 宽
  await step("P3-5：960×720 宽下 header / 列表 / 详情 / 组成表无横向溢出", async () => {
    await page.setViewportSize({ width: 960, height: 720 });
    await openReaction17();
    await page.waitForTimeout(500);
    const info = await page.evaluate(() => {
      const vw = innerWidth;
      const over = [...document.querySelectorAll("button, input, select, a, h1, textarea")]
        .filter((el) => {
          const r = el.getBoundingClientRect();
          return r.width > 0 && (r.right > vw + 0.5 || r.left < -0.5);
        })
        .map((el) => ({ tag: el.tagName, text: (el.textContent || el.getAttribute("placeholder") || "").trim().slice(0, 24), right: Math.round(el.getBoundingClientRect().right), title: el.getAttribute("title") }));
      const m = document.querySelector("main");
      return {
        vw,
        docScrollW: document.documentElement.scrollWidth,
        mainSW: m ? m.scrollWidth : 0,
        mainCW: m ? m.clientWidth : 0,
        over,
      };
    });
    assert(info.docScrollW <= 960, `document.scrollWidth=${info.docScrollW} > 960`);
    assert(info.mainSW <= info.mainCW + 1, `main 可横向滚动：scrollWidth=${info.mainSW} clientWidth=${info.mainCW}`);
    assert(info.over.length === 0, `以下控件超出 960 视口：${JSON.stringify(info.over)}`);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  // ------------------------------------------------------------ 2. 操作摘要 / 样本头部 / 版本
  await step("反应详情：操作摘要只读展示、操作记录标题、编辑框标签为操作摘要", async () => {
    await openReaction17();
    const heading = main().locator("h2", { hasText: "操作摘要" });
    await heading.waitFor({ timeout: 5000 });
    assert((await heading.count()) === 1, "应只有一处「操作摘要」标题");
    await main().getByText("氮气保护下，将 BzCl 滴加到反应液中，0 ℃ 搅拌 2 h。").waitFor({ timeout: 5000 });
    const recordsHeading = main().locator("h2", { hasText: "操作记录" });
    await recordsHeading.waitFor({ timeout: 5000 });
    assert((await recordsHeading.count()) === 1, "反应详情的笔记区标题应为「操作记录」");

    await main().getByRole("button", { name: "编辑", exact: true }).first().click();
    const dlg = topDialog();
    await dlg.waitFor({ state: "visible", timeout: 5000 });
    const area = dlg.getByLabel("操作摘要");
    await area.waitFor({ timeout: 5000 });
    const val = await area.inputValue();
    assert(val.includes("氮气保护下"), `编辑框「操作摘要」未带出 procedure：${val}`);
    await closeDialogByEsc();
    await poll(async () => (await page.locator("[data-eln-dialog]").count()) === 0, "编辑反应弹窗 Esc 关闭（未修改不弹确认）");
    assert(lastDialog === null, `未修改时 Esc 不应弹确认：${JSON.stringify(lastDialog)}`);
  });

  await step("样本详情不展示 collection_path；反应详情仍展示", async () => {
    await openSample1();
    assert((await h1().innerText()).includes("底物A"), "样本 h1 未显示");
    await main().getByText("不应显示的路径XYZ").waitFor({ state: "detached", timeout: 1000 }).catch(() => { /* 若从未渲染，ok */ });
    assert((await page.getByText("不应显示的路径XYZ").count()) === 0, "样本详情仍显示了 collection_path");
    assert((await page.getByText("底物A").count()) > 0, "样本详情内容未渲染");
    await openReaction17();
    assert((await page.getByText("项目A").count()) > 0, "反应详情仍应显示 collection_path（项目A）");
  });

  await step("版本历史：before_restore 标签/只读、附件数、重复 key 不报警", async () => {
    const before = consoleErrors.length;
    await openReaction17();
    await main().getByRole("button", { name: "历史", exact: true }).click();
    const dlg = topDialog();
    await dlg.waitFor({ state: "visible", timeout: 5000 });
    await poll(async () => (await dlg.getByText("改动前快照").count()) === 2, "两条 save 快照都渲染（旧 key=v.kind 会冲突）");
    assert((await dlg.getByText("恢复前自动快照").count()) === 1, "缺少「恢复前自动快照」标签");
    assert((await dlg.getByText("定稿快照").count()) === 1, "缺少「定稿快照」标签");
    assert((await dlg.getByText("只读").count()) === 1, "before_restore 应显示只读标记");
    const restoreButtons = dlg.getByRole("button", { name: "恢复", exact: true });
    assert((await restoreButtons.count()) === 3, `恢复按钮应只有 3 个（2 save + 1 finalize），实际 ${await restoreButtons.count()}`);
    assert((await dlg.getByText("附件 2 个").count()) >= 1, "版本条目未展示附件数 n_attachments");
    const newErrors = consoleErrors.slice(before).filter((t) => /same key|unique "key"|duplicate/i.test(t));
    assert(newErrors.length === 0, "React 重复 key 警告：" + newErrors.join(" | "));
    await closeDialogByEsc();
    await poll(async () => (await page.locator("[data-eln-dialog]").count()) === 0, "版本弹窗关闭");
  });

  // ------------------------------------------------------------ 3. P1-3
  await step("P1-3：搜索 M-cpba 后切页签清搜索词", async () => {
    resetMutable();
    await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
    await listPane().waitFor({ timeout: 5000 });
    await searchInput().fill("M-cpba");
    await poll(async () => (await listPane().getByText("M-cpba", { exact: true }).count()) >= 1, "药剂列表按搜索词过滤出 M-cpba");
    assert((await listPane().getByText("BzCl二次保护").count()) === 0, "搜索后列表不应包含 BzCl二次保护");
    await listPane().getByRole("button", { name: /^反应\s*\d+$/ }).click();
    await poll(async () => (await searchInput().inputValue()) === "", "切页签后搜索框清空");
    await poll(async () => (await listPane().getByText("BzCl二次保护").count()) >= 1, "切页签后反应列表恢复全量");
    assert((await searchInput().inputValue()) === "", "切页签后搜索框仍有残留");
  });

  await step("P1-3：搜索后从日历打开 BzCl二次保护 → 目标 reaction/17 不被改成 M-cpba氧化", async () => {
    resetMutable();
    await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
    await listPane().waitFor({ timeout: 5000 });
    await listPane().getByRole("button", { name: /^反应\s*\d+$/ }).click();
    await searchInput().fill("M-cpba");
    await poll(async () => (await listPane().getByText("M-cpba氧化").count()) >= 1, "反应列表按搜索词过滤出 M-cpba氧化");
    await poll(async () => (await listPane().getByText("BzCl二次保护").count()) === 0, "过滤后列表不应有 BzCl二次保护");
    await sidebar().getByTitle("按月查看记录时间").click();
    const cal = topDialog();
    await cal.waitFor({ state: "visible", timeout: 5000 });
    const ev = cal.getByRole("button", { name: /BzCl二次保护/ });
    await ev.waitFor({ timeout: 5000 });
    await ev.click();
    await poll(async () => (await h1().count()) === 1 && (await h1().innerText()).includes("BzCl二次保护"), "打开目标反应 17 的详情");
    await page.waitForTimeout(700); // 等列表重载后的自动选择 effect
    assert((await h1().innerText()).includes("BzCl二次保护"), "目标被自动选择成了别的记录：" + (await h1().innerText()));
    assert((await page.evaluate(() => location.hash)) === "#/reaction/17", "hash 不是 #/reaction/17：" + (await page.evaluate(() => location.hash)));
    assert((await searchInput().inputValue()) === "", "日历跳转后搜索词未清空");
    await poll(async () => (await listPane().getByText("BzCl二次保护").count()) >= 1, "清筛选后列表含目标 17");
  });

  await step("P1-3：哈希跳转清搜索并保留目标记录", async () => {
    resetMutable();
    await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
    await listPane().waitFor({ timeout: 5000 });
    await searchInput().fill("M-cpba");
    await poll(async () => (await listPane().getByText("BzCl二次保护").count()) === 0, "搜索后列表暂不含 BzCl二次保护");
    await page.evaluate(() => { window.location.hash = "#/reaction/17"; });
    await poll(async () => (await h1().count()) === 1 && (await h1().innerText()).includes("BzCl二次保护"), "hash 跳转打开 17");
    await page.waitForTimeout(700);
    assert((await h1().innerText()).includes("BzCl二次保护"), "hash 跳转后目标被改选：" + (await h1().innerText()));
    assert((await searchInput().inputValue()) === "", "hash 跳转后搜索词未清空");
    assert((await page.evaluate(() => location.hash)) === "#/reaction/17", "hash 不对");
  });

  await step("P1-3：新建反应保存后清旧筛选并选中新记录", async () => {
    resetMutable();
    await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
    await listPane().waitFor({ timeout: 5000 });
    await listPane().getByRole("button", { name: /^反应\s*\d+$/ }).click();
    await searchInput().fill("M-cpba");
    await poll(async () => (await listPane().getByText("BzCl二次保护").count()) === 0, "搜索后列表不含 17");
    await listPane().getByRole("button", { name: "新建", exact: true }).click();
    const dlg = topDialog();
    await dlg.waitFor({ state: "visible", timeout: 5000 });
    await dlg.getByLabel("标题 *").fill("新建反应E2E");
    // 取消按钮无修改不会确认；这里直接保存
    await dlg.getByRole("button", { name: "保存", exact: true }).click();
    await poll(async () => (await page.locator("[data-eln-dialog]").count()) === 0, "新建反应弹窗保存后关闭");
    await poll(async () => (await h1().count()) === 1 && (await h1().innerText()).includes("新建反应E2E"), "保存后选中新反应 99");
    await page.waitForTimeout(500);
    assert((await h1().innerText()).includes("新建反应E2E"), "保存后选中目标被改选：" + (await h1().innerText()));
    assert((await searchInput().inputValue()) === "", "新建保存后搜索词未清空");
    assert((await page.evaluate(() => location.hash)) === "#/reaction/99", "hash 不是 #/reaction/99");
  });

  // ------------------------------------------------------------ 4. P2-2
  await step("P2-2：/api/search 失败显示错误+重试，不显示“没有匹配的记录”", async () => {
    resetMutable();
    state.searchMode = "fail";
    await openReaction17();
    await modeSelect().selectOption("sub");
    await searchInput().fill("苯环");
    const errBox = page.locator('[data-testid="search-error"]');
    await errBox.waitFor({ state: "visible", timeout: 6000 });
    assert((await errBox.innerText()).includes("模拟检索服务异常"), "错误提示未带后端消息：" + (await errBox.innerText()));
    assert((await page.getByText("没有匹配的记录").count()) === 0, "失败时仍显示“没有匹配的记录”");
    assert((await page.getByText("检索中…").count()) === 0, "失败后仍显示检索中");
    // 重试成功
    state.searchMode = "ok";
    await page.locator('[data-testid="search-retry"]').click();
    await poll(async () => (await errBox.count()) === 0, "重试成功后错误消失");
    await poll(async () => (await listPane().getByText("M-cpba氧化").count()) >= 1, "重试成功后显示检索结果");
    assert((await page.getByText("没有匹配的记录").count()) === 0, "有结果时不应显示没有匹配");
    await searchInput().fill("");
    await modeSelect().selectOption("text");
    await page.waitForTimeout(400);
  });

  await step("P2-2：延迟检索中清空输入 / 切文本 → “检索中…”立即消失且不残留", async () => {
    resetMutable();
    state.searchMode = "slow";
    state.searchDelayMs = 2200;
    await openReaction17();
    await modeSelect().selectOption("sub");
    await searchInput().fill("M-cpba");
    await page.getByText("检索中…").waitFor({ state: "visible", timeout: 3000 });
    await page.waitForTimeout(350);
    await searchInput().fill(""); // 清空输入
    await poll(async () => (await page.getByText("检索中…").count()) === 0, "清空输入后检索中消失", 1200);
    await page.waitForTimeout(700); // 超过旧请求若未 abort 的窗口，确认不复活
    assert((await page.getByText("检索中…").count()) === 0, "清空输入后“检索中…”复活");
    await searchInput().fill("M-cpba");
    await page.getByText("检索中…").waitFor({ state: "visible", timeout: 3000 });
    await page.waitForTimeout(300);
    await modeSelect().selectOption("text"); // 切回文本
    await poll(async () => (await page.getByText("检索中…").count()) === 0, "切文本后检索中立即消失", 800);
    await page.waitForTimeout(600);
    assert((await page.getByText("检索中…").count()) === 0, "切文本后“检索中…”仍残留");
    await searchInput().fill("");
    state.searchMode = "ok";
    await page.waitForTimeout(300);
  });

  await step("P2-2：列表请求失败清空旧集合数据并显示错误，恢复后正常", async () => {
    resetMutable();
    await openReaction17();
    await listPane().getByText("BzCl二次保护").waitFor({ timeout: 5000 });
    state.failReactions = true;
    await sidebar().getByText("项目A", { exact: true }).click();
    await listPane().getByText("读取失败：模拟列表读取失败").waitFor({ timeout: 6000 });
    await poll(async () => (await listPane().getByText("BzCl二次保护").count()) === 0, "失败后列表不保留旧集合的 BzCl二次保护");
    assert((await listPane().getByText("读取失败：模拟列表读取失败").count()) >= 1, "缺少列表错误提示");
    state.failReactions = false;
    await page.locator('[data-testid="sidebar-all"]').click();
    await poll(async () => (await listPane().getByText("BzCl二次保护").count()) >= 1, "恢复后列表重新出现记录");
    assert((await listPane().getByText("读取失败").count()) === 0, "恢复后错误提示未消失");
  });

  // ------------------------------------------------------------ 5. P2-9
  await step("P2-9：模板空值可点保存并显示必填错误；保存中 Esc 关不掉；脏值 Esc 需确认", async () => {
    resetMutable();
    await openReaction17();
    await page.locator('[data-testid="tpl-manager-btn"]').click();
    let dlg = topDialog();
    await dlg.waitFor({ state: "visible", timeout: 5000 });
    const saveBtn = dlg.locator('[data-testid="tpl-op-save"]');
    assert(await saveBtn.isEnabled(), "空值保存按钮不应 disabled（否则校验提示不可达）");
    await saveBtn.click();
    await dlg.getByText("模板名和内容不能为空").waitFor({ timeout: 3000 });
    assert((await page.locator("[data-eln-dialog]").count()) === 1, "校验失败后弹窗不应关闭");

    // 保存中：禁止关闭
    state.templateDelayMs = 900;
    await dlg.getByLabel("模板名").fill("模板E2E");
    await dlg.getByLabel("内容").fill("氮气保护，室温搅拌。");
    await saveBtn.click();
    await poll(async () => (await dlg.locator('button[title="正在保存，暂不能关闭"]').count()) === 1, "保存中关闭按钮禁用/提示");
    await closeDialogByEsc();
    assert((await page.locator("[data-eln-dialog]").count()) === 1, "保存中 Esc 不应关闭弹窗");
    await dlg.getByText("模板E2E", { exact: true }).waitFor({ timeout: 6000 });
    state.templateDelayMs = 0;
    assert((await dlg.getByText("模板名和内容不能为空").count()) === 0, "保存成功后旧错误应清除");

    // 脏值 Esc：先 dismiss → 留在弹窗；再 accept → 关闭
    await dlg.getByLabel("模板名").fill("未保存模板");
    dialogAction = "dismiss";
    lastDialog = null;
    await closeDialogByEsc();
    assert(lastDialog && lastDialog.message.includes("有尚未保存的修改"), "脏值 Esc 未弹确认：" + JSON.stringify(lastDialog));
    assert((await page.locator("[data-eln-dialog]").count()) === 1, "取消确认后弹窗应保留");
    dialogAction = "accept";
    lastDialog = null;
    await closeDialogByEsc();
    await poll(async () => (await page.locator("[data-eln-dialog]").count()) === 0, "确认放弃修改后弹窗关闭");
    assert(lastDialog && lastDialog.message.includes("有尚未保存的修改"), "第二次 Esc 也应先确认");
  });

  // ------------------------------------------------------------ 6. P2-10 标签
  await step("P2-10a：快速连删两个标签都生效（串行队列/乐观更新，不互相覆盖）", async () => {
    resetMutable();
    state.tagPatchDelayMs = 450;
    await openReaction17();
    await page.getByTitle("删除标签「标签A」").waitFor({ timeout: 5000 });
    await page.getByTitle("删除标签「标签A」").click();
    // 第一次 PATCH 还在途时立刻删 B（B 按钮仍在）
    await page.getByTitle("删除标签「标签B」").click();
    await poll(async () => state.tagPatchBodies.length === 2, "两次 PATCH 都已发出");
    await poll(async () => (await page.getByTitle("删除标签「标签A」").count()) === 0 && (await page.getByTitle("删除标签「标签B」").count()) === 0, "两个标签 chip 都消失");
    await poll(async () => (await page.locator('[data-testid="tags-saving"]').count()) === 0, "保存中指示结束");
    assert(state.tagPatchMaxInFlight === 1, `PATCH 未串行：maxInFlight=${state.tagPatchMaxInFlight}`);
    assert(JSON.stringify(state.tagPatchBodies[0]) === JSON.stringify(["标签B"]), `第一次 PATCH 应只删 A：${JSON.stringify(state.tagPatchBodies[0])}`);
    assert(JSON.stringify(state.tagPatchBodies[1]) === JSON.stringify([]), `第二次 PATCH 应删到空：${JSON.stringify(state.tagPatchBodies[1])}`);
    assert(JSON.parse(state.reaction17.record.tags).length === 0, "服务端最终标签不为空：" + state.reaction17.record.tags);
    state.tagPatchDelayMs = 0;
  });

  await step("P2-10a：中文 IME 组词时 Enter 不提交，compositionend 后才提交", async () => {
    resetMutable();
    await openReaction17();
    await page.getByTitle("添加标签").click();
    const input = page.getByPlaceholder("标签名");
    await input.waitFor({ timeout: 3000 });
    await input.fill("中文标签");
    await input.dispatchEvent("compositionstart");
    await input.press("Enter");
    await page.waitForTimeout(300);
    assert(state.tagPatchBodies.length === 0, "IME 组词中 Enter 不应提交 PATCH");
    assert((await input.count()) === 1 && (await input.inputValue()) === "中文标签", "IME 组词中 Enter 不应关闭/清空输入框");
    await input.dispatchEvent("compositionend");
    await input.press("Enter");
    await poll(async () => state.tagPatchBodies.length === 1, "compositionend 后 Enter 应提交");
    await page.getByText("中文标签", { exact: true }).waitFor({ timeout: 3000 });
    assert(JSON.parse(state.reaction17.record.tags).some((t) => t.name === "中文标签"), "服务端未保存中文标签");
  });

  // ------------------------------------------------------------ 7. P2-10 组分内联
  await step("P2-10b：组分内联非法值/PATCH 失败有可见错误且保留草稿，成功才收起输入框", async () => {
    resetMutable();
    await openReaction17();
    const row = page.locator("tr").filter({ has: page.locator('button[title^="库中药剂 180.16"]') }).first();
    await row.waitFor({ timeout: 5000 });
    const errBox = page.locator('[data-testid="component-inline-error"]');

    // MW 非法
    await row.locator('button[title^="库中药剂 180.16"]').click();
    let mwInput = page.locator('input[placeholder="手动输入"]');
    await mwInput.waitFor({ timeout: 3000 });
    await mwInput.fill("-5");
    await mwInput.press("Enter");
    await errBox.waitFor({ state: "visible", timeout: 3000 });
    assert((await errBox.innerText()).includes("摩尔质量需为大于 0"), "MW 非法提示不对：" + (await errBox.innerText()));
    assert((await mwInput.count()) === 1 && (await mwInput.inputValue()) === "-5", "MW 非法后应保留输入框与草稿");
    assert(state.componentPatches.length === 0, "MW 非法不应发 PATCH");

    // MW 合法
    await mwInput.fill("200.5");
    await mwInput.press("Enter");
    await poll(async () => state.componentPatches.length === 1, "MW 合法后发 PATCH");
    await poll(async () => (await page.locator('input[placeholder="手动输入"]').count()) === 0, "MW 保存成功后收起输入框");
    assert(state.componentPatches[0].body.mw === 200.5, "MW PATCH body 不对：" + JSON.stringify(state.componentPatches[0]));
    await poll(async () => (await row.locator('button[title^="库中药剂 180.16"]').innerText()).includes("200.5"), "详情刷新后显示新 MW 200.5");

    // 当量 PATCH 失败
    state.failComponentPatch = true;
    await row.locator('button[title="点击可改当量"]').click();
    let eqInput = page.locator('input[placeholder="当量"]');
    await eqInput.waitFor({ timeout: 3000 });
    await eqInput.fill("2");
    await eqInput.press("Enter");
    await poll(async () => (await errBox.count()) === 1 && (await errBox.innerText()).includes("保存失败：模拟组分保存失败"), "当量 PATCH 失败有可见错误");
    assert((await eqInput.count()) === 1 && (await eqInput.inputValue()) === "2", "PATCH 失败后应保留输入框与草稿");
    assert(state.reaction17.comps[0].equivalents === 1, "PATCH 失败后本地夹具不应被改动");
    state.failComponentPatch = false;
    await eqInput.press("Enter");
    await poll(async () => state.componentPatches.length === 2, "重试后当量 PATCH 成功");
    await poll(async () => (await page.locator('input[placeholder="当量"]').count()) === 0, "当量保存成功后收起输入框");
    assert(state.componentPatches[1].body.equivalents === 2, "当量 PATCH body 不对：" + JSON.stringify(state.componentPatches[1]));
    assert((await errBox.count()) === 0, "成功后旧错误未清除");

    // 用量非法 + Esc 取消
    await row.locator('button[title^="点击可改，"]').click();
    const amtInput = page.locator('input[placeholder="0.56 g"]');
    await amtInput.waitFor({ timeout: 3000 });
    await amtInput.fill("abc");
    await amtInput.press("Enter");
    await poll(async () => (await errBox.count()) === 1 && (await errBox.innerText()).includes("用量格式不正确"), "用量非法有可见错误");
    assert((await amtInput.count()) === 1 && (await amtInput.inputValue()) === "abc", "用量非法后应保留输入框与草稿");
    await amtInput.press("Escape");
    await poll(async () => (await amtInput.count()) === 0, "Esc 取消编辑");
    assert((await errBox.count()) === 0, "Esc 取消后错误提示应清除");
  });

  // ------------------------------------------------------------ 8. P2-10 弹窗 / editBlock 红点
  await step("P2-10c：编辑反应脏值 Esc 需确认（取消保留/确认关闭）", async () => {
    resetMutable();
    await openReaction17();
    await main().getByRole("button", { name: "编辑", exact: true }).first().click();
    let dlg = topDialog();
    await dlg.waitFor({ state: "visible", timeout: 5000 });
    await dlg.getByLabel("标题 *").fill("BzCl二次保护-未保存");
    dialogAction = "dismiss";
    lastDialog = null;
    await closeDialogByEsc();
    assert(lastDialog && lastDialog.message.includes("有尚未保存的修改"), "编辑反应脏值 Esc 未弹确认");
    assert((await page.locator("[data-eln-dialog]").count()) === 1, "取消后弹窗应保留");
    assert((await dlg.getByLabel("标题 *").inputValue()) === "BzCl二次保护-未保存", "取消后草稿应保留");
    dialogAction = "accept";
    lastDialog = null;
    await closeDialogByEsc();
    await poll(async () => (await page.locator("[data-eln-dialog]").count()) === 0, "确认放弃后弹窗关闭");
    assert(lastDialog && lastDialog.message.includes("有尚未保存的修改"), "确认关闭时也应弹确认");
    await page.waitForTimeout(200);
    assert((await h1().innerText()).includes("BzCl二次保护"), "放弃修改不应改标题");
  });

  await step("P2-10c：编辑已有笔记块（editBlock）时红点变未保存，关闭后恢复", async () => {
    resetMutable();
    await openReaction17();
    const dot = page.locator('[data-testid="save-status-dot"]');
    await poll(async () => (await dot.count()) === 1 && (await dot.getAttribute("data-saved")) === "1", "初始红点为已保存");
    const blocksCard = main().locator("section").filter({ has: page.locator("h2", { hasText: "操作记录" }) });
    await blocksCard.locator('button[title="编辑"]').first().click();
    const dlg = topDialog();
    await dlg.waitFor({ state: "visible", timeout: 5000 });
    await poll(async () => (await dot.getAttribute("data-saved")) === "0", "editBlock 打开时红点应为未保存");
    lastDialog = null;
    await closeDialogByEsc(); // 未改内容：不确认，直接关闭
    await poll(async () => (await page.locator("[data-eln-dialog]").count()) === 0, "块编辑弹窗关闭");
    await poll(async () => (await dot.getAttribute("data-saved")) === "1", "关闭弹窗后红点恢复已保存");
    assert(lastDialog === null, "未修改的笔记块 Esc 不应弹确认：" + JSON.stringify(lastDialog));
  });

  // ------------------------------------------------------------ 9. P2-11 导出
  await step("P2-11：导出范围文案/禁用与 batchScope 重置", async () => {
    resetMutable();
    await openReaction17();
    await openSettingsTab("导出");
    const scope = page.locator('[data-testid="eln-scope"]');
    const note = page.locator('[data-testid="eln-scope-note"]');
    await scope.waitFor({ timeout: 5000 });
    await scope.selectOption("1");
    await poll(async () => (await note.innerText()).includes("项目A 集合反应 + 全库药剂"), ".eln 集合范围未注明「项目A 集合反应 + 全库药剂」：" + (await note.innerText()));
    assert((await note.innerText()).includes("全库药剂"), ".eln 集合说明缺全库药剂");

    const kind = page.locator('[data-testid="batch-kind"]');
    const bscope = page.locator('[data-testid="batch-scope"]');
    await kind.selectOption("sample");
    await poll(async () => await bscope.isDisabled(), "批量药剂时集合下拉应禁用");
    assert((await page.locator('[data-testid="batch-sample-note"]').innerText()).includes("药剂为全局库，始终导出全部药剂"), "批量药剂缺全库提示文案");
    assert((await bscope.locator("option").allInnerTexts()).join("").includes("全库药剂"), "批量药剂下拉未显示全库药剂");

    await kind.selectOption("reaction");
    await poll(async () => await bscope.isEnabled(), "切回批量反应后集合下拉恢复可用");
    assert((await bscope.inputValue()) === "all", "切换 batchKind 后 batchScope 应重置为 all：" + (await bscope.inputValue()));
    await bscope.selectOption("1");
    await kind.selectOption("sample");
    await kind.selectOption("reaction");
    await poll(async () => (await bscope.inputValue()) === "all", "再次切换 batchKind 后 batchScope 仍应重置为 all");
    await closeDialogByEsc();
  });

  // ------------------------------------------------------------ 10. 备份 / 孤儿附件
  await step("备份面板：保留策略说明、逐条删除（confirm→DELETE）", async () => {
    resetMutable();
    await openReaction17();
    await openSettingsTab("备份");
    await page.locator('[data-testid="backup-retention-note"]').waitFor({ timeout: 5000 });
    const retention = await page.locator('[data-testid="backup-retention-note"]').innerText();
    assert(retention.includes("最多保留最近 10 个") && retention.includes("手动备份不自动删除"), "保留策略说明不完整：" + retention);
    const del = page.locator('[data-testid="backup-delete-backup_20261225_100000_aaaaaaaa"]');
    await del.waitFor({ timeout: 5000 });
    lastDialog = null;
    await del.click();
    await poll(async () => state.deletedBackups.length === 1, "删除备份应调用 DELETE /api/backup/user-data/{name}");
    assert(state.deletedBackups[0] === "backup_20261225_100000_aaaaaaaa", "DELETE 名称不对：" + state.deletedBackups[0]);
    assert(lastDialog && lastDialog.message.includes("删除备份"), "删除备份应先 confirm：" + JSON.stringify(lastDialog));
    await poll(async () => (await page.locator('[data-testid="backup-delete-backup_20261225_100000_aaaaaaaa"]').count()) === 0, "删除后列表刷新");
    assert((await page.locator('[data-testid="backup-delete-backup_20261224_090000_bbbbbbbb_prerestore"]').count()) === 1, "自动备份条目不应被误删");
    await closeDialogByEsc();
  });

  await step("备份面板：扫描未登记附件→显示数量/大小→确认清理只回传扫描到的 paths", async () => {
    resetMutable();
    await openReaction17();
    await openSettingsTab("备份");
    await page.locator('[data-testid="orphan-scan"]').click();
    const summary = page.locator('[data-testid="orphan-summary"]');
    await summary.waitFor({ state: "visible", timeout: 5000 });
    const expectedPaths = state.orphans.map((x) => x.path);
    const text = await summary.innerText();
    assert(text.includes("2") && text.includes("3.0 KB"), "扫描结果未显示数量/大小：" + text);
    lastDialog = null;
    await page.locator('[data-testid="orphan-cleanup"]').click();
    await poll(async () => state.orphanCleanupBodies.length === 1, "清理应 POST /api/attachments/orphans/cleanup");
    assert(JSON.stringify(state.orphanCleanupBodies[0]) === JSON.stringify(expectedPaths), "清理请求体应只包含扫描返回的 paths：" + JSON.stringify(state.orphanCleanupBodies[0]));
    assert(lastDialog && lastDialog.message.includes("未登记附件"), "清理前应先 confirm：" + JSON.stringify(lastDialog));
    await poll(async () => (await page.locator('[data-testid="orphan-note"]').count()) === 1 && (await page.locator('[data-testid="orphan-note"]').innerText()).includes("已清理 2 个"), "清理后显示成功提示");
    await poll(async () => (await summary.innerText()).includes("0") && (await summary.innerText()).includes("0 B"), "清理后自动重扫显示 0 个：" + (await summary.innerText()));
    assert(state.orphans.length === 0, "夹具中孤儿附件应清空");
    await closeDialogByEsc();
  });

  // ------------------------------------------------------------ 11. 登录页 / ui-ready
  await step("P3-6：未登录页不请求 /api/ui-ready（无 401 噪音）；登录成功就绪后只发一次", async () => {
    state.accountMode = true;
    state.loggedIn = false;
    state.uiReadyHits = 0;
    const errorsBefore = consoleErrors.length;
    await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: "登录", exact: true }).waitFor({ timeout: 8000 });
    await page.waitForTimeout(700);
    assert(state.uiReadyHits === 0, `未登录登录页不应请求 /api/ui-ready，实际 ${state.uiReadyHits} 次`);
    const pwd = page.locator('input[type="password"]').first();
    assert((await pwd.getAttribute("placeholder")) === "至少 8 位", "登录页密码 placeholder 应为「至少 8 位」，实际：" + (await pwd.getAttribute("placeholder")));
    assert(consoleErrors.slice(errorsBefore).filter((t) => t.includes("401")).length === 0, "登录页出现 401 console 噪音：" + consoleErrors.slice(errorsBefore).join(" | "));

    await pwd.fill("pass1234");
    await page.getByRole("button", { name: "登录", exact: true }).click();
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
    await poll(async () => state.uiReadyHits === 1, "登录成功就绪后调用一次 /api/ui-ready");
    await page.waitForTimeout(500);
    assert(state.uiReadyHits === 1, `登录就绪后 /api/ui-ready 应只发一次，实际 ${state.uiReadyHits} 次`);
    assert(state.loggedIn === true, "mock 登录状态未置为已登录");
  });

  await step("账户面板密码提示同步为至少 8 位（单用户模式）", async () => {
    state.accountMode = false;
    state.loggedIn = false;
    await page.goto(`${BASE}/`, { waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-testid="sidebar-all"]', { timeout: 15000 });
    await openSettingsTab("账户");
    const ph = page.getByPlaceholder("至少 8 位");
    await ph.first().waitFor({ timeout: 5000 });
    assert((await page.getByPlaceholder("至少 6 位").count()) === 0, "账户面板仍残留「至少 6 位」提示");
    await closeDialogByEsc();
  });
} finally {
  await browser.close();
}

const mockUnhandled = [...new Set(state.unhandled)];
console.log(`\n${results.filter(Boolean).length}/${results.length} 通过`);
console.log(`pageErrors=${pageErrors.length}${pageErrors.length ? " " + JSON.stringify(pageErrors.slice(0, 5)) : ""}`);
const httpErrNoise = consoleErrors.filter((t) => /Failed to load resource|status of 500|status of 401/i.test(t));
const otherConsole = consoleErrors.filter((t) => !httpErrNoise.includes(t));
console.log(`consoleErrors=${consoleErrors.length}（其中模拟 500/401 资源噪音 ${httpErrNoise.length} 条；其余 ${otherConsole.length} 条）`);
if (otherConsole.length) console.log("OTHER CONSOLE ERRORS:", otherConsole.slice(0, 8));
if (mockUnhandled.length) console.log("UNHANDLED MOCK PATHS:", mockUnhandled);
process.exit(results.every(Boolean) && pageErrors.length === 0 ? 0 : 1);
