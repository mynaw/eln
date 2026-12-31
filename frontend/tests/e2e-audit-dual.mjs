// 双库模拟运行审查：真实交互路径 + API 边界 + 控制台错误
import { chromium } from "playwright";

const BASE = process.env.BASE || "http://127.0.0.1:8766";
const b = await chromium.launch({ channel: "msedge", headless: true });
const p = await (await b.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
const errors = [];
let sid1 = null, sid2 = null, sentId = null, childSid = null, A = null, B = null;
p.on("pageerror", (e) => errors.push("pageerror: " + e.message.slice(0, 200)));
p.on("console", (m) => { if (m.type() === "error") errors.push("console: " + m.text().slice(0, 200)); });

const check = (name, ok, detail = "") =>
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  -> " + detail : ""}`);

const cols = (await (await p.request.get(`${BASE}/api/collections`)).json()).items;
const sampleDef = cols.find((c) => c.kind === "sample" && c.is_default);
const reactionDef = cols.find((c) => c.kind === "reaction" && c.is_default);
const uracil = cols.find((c) => c.name === "尿嘧啶核苷库");
const rxLib = cols.find((c) => c.kind === "reaction" && !c.is_default);

try {
  // 1. 侧栏两组库 + 点击联动 tab
  await p.goto(BASE + "/", { waitUntil: "networkidle" });
  await p.waitForSelector('[data-testid="sidebar-all-samples"]');
  check("两组库与两套默认库", !!sampleDef && !!reactionDef && !!uracil,
    `sampleDef=${sampleDef?.id} reactionDef=${reactionDef?.id} uracil=${uracil?.id}`);

  // 建两个药剂库用于交互
  const la = await p.request.post(`${BASE}/api/collections`, { data: { name: "审查药剂库A", kind: "sample" } });
  const lb = await p.request.post(`${BASE}/api/collections`, { data: { name: "审查药剂库B", kind: "sample" } });
  A = (await la.json()).id; B = (await lb.json()).id;
  await p.reload({ waitUntil: "networkidle" });
  await p.waitForSelector('[data-testid="sidebar-all-samples"]');

  // 点击药剂库 A
  await p.locator('aside [role="button"]').filter({ hasText: "审查药剂库A" }).click();
  await p.waitForTimeout(400);
  const tabA = await p.locator("section button").filter({ hasText: "药剂" }).first().getAttribute("class");
  check("点击药剂库切到药剂 tab", !!tabA && tabA.includes("bg-surface"));

  // 2. 在药剂库 A 下建带英文名的药剂（结构为苯环 SMILES）
  const s1 = await p.request.post(`${BASE}/api/samples`, {
    data: { name: "审查苯甲酸", name_en: "AuditBenzoicAcid", smiles: "O=C(O)c1ccccc1", collection_id: A },
  });
  const s2 = await p.request.post(`${BASE}/api/samples`, {
    data: { name: "审查乙醇", name_en: "AuditEthanol", smiles: "CCO", collection_id: B },
  });
  sid1 = (await s1.json()).id; sid2 = (await s2.json()).id;

  // 3. 文本搜索：英文名 + 库筛选
  const qEn = await (await p.request.get(`${BASE}/api/search?q=AuditBenzoicAcid&mode=text&collection=${A}`)).json();
  check("文本检索支持英文名", qEn.items.some((x) => x.id === sid1), JSON.stringify(qEn.items.map((x) => x.title)));
  const qCross = await (await p.request.get(`${BASE}/api/search?q=审查&mode=text&collection=${A}`)).json();
  check("文本检索按药剂库过滤（不串库）",
    qCross.items.every((x) => x.kind !== "sample" || x.id === sid1),
    JSON.stringify(qCross.items.map((x) => `${x.kind}:${x.id}:${x.title}`)));
  const qSub = await (await p.request.get(`${BASE}/api/search?q=c1ccccc1&mode=sub&collection=${A}`)).json();
  check("子结构检索按药剂库过滤",
    qSub.items.length > 0 && qSub.items.every((x) => x.id === sid1),
    JSON.stringify(qSub.items.map((x) => `${x.id}:${x.title}`)));

  // 4. 按库导出 SDF（验证是否 500）
  const sdf = await p.request.get(`${BASE}/api/export/sdf?collection=${A}`);
  check("按药剂库导出 SDF", sdf.status() === 200,
    `status=${sdf.status()} body=${(await sdf.text()).slice(0, 120).replace(/\n/g, " ")}`);

  // 5. 跨类库归属校验
  const badSample = await p.request.patch(`${BASE}/api/samples/${sid1}`,
    { data: { collection_id: rxLib?.id ?? reactionDef.id } });
  check("拒绝把药剂归到反应库", badSample.status() === 400 || badSample.status() === 422,
    `status=${badSample.status()} body=${(await badSample.text()).slice(0, 150)}`);
  const badReact = await p.request.post(`${BASE}/api/reactions`,
    { data: { title: "审查跨库反应", collection_id: A } });
  check("拒绝把反应归到药剂库", badReact.status() === 400 || badReact.status() === 422,
    `status=${badReact.status()} body=${(await badReact.text()).slice(0, 150)}`);
  const badImport = await p.request.post(`${BASE}/api/import/library`,
    { data: { name: "x.smi", b64: "data:text/plain;base64," + Buffer.from("CCO EtOH\n").toString("base64"),
              collection_id: rxLib?.id ?? reactionDef.id } });
  check("拒绝导入药剂到反应库", badImport.status() === 400,
    `status=${badImport.status()} body=${(await badImport.text()).slice(0, 150)}`);

  // 6. 发送到库（含笔记块与附件）
  await p.request.post(`${BASE}/api/blocks`, {
    data: { owner_type: "sample", owner_id: sid1, kind: "text", content: { md: "审查笔记块" } },
  });
  await p.request.post(`${BASE}/api/attachments`, {
    data: { owner_type: "sample", owner_id: sid1, name: "audit.txt",
            b64: "data:text/plain;base64," + Buffer.from("audit-attachment").toString("base64") },
  });
  await p.goto(`${BASE}/#/sample/${sid1}`, { waitUntil: "networkidle" });
  await p.waitForSelector("text=关键信息");
  const sent = await p.request.post(`${BASE}/api/samples/${sid1}/send`,
    { data: { target_collection_id: B } });
  sentId = (await sent.json()).id;
  const sentDetail = await (await p.request.get(`${BASE}/api/samples/${sentId}`)).json();
  check("发送复制到目标库并保留中英文名",
    sent.status() === 200 && sentDetail.record.collection_id === B
      && sentDetail.record.name_en === "AuditBenzoicAcid",
    JSON.stringify({ status: sent.status(), name_en: sentDetail.record?.name_en }));
  check("复制包含笔记块与附件",
    (sentDetail.blocks || []).some((x) => JSON.stringify(x).includes("审查笔记块"))
      && (sentDetail.attachments || []).length > 0,
    `blocks=${(sentDetail.blocks || []).length} atts=${(sentDetail.attachments || []).length}`);

  // 7. 药剂详情 UI 审查
  check("药剂详情无历史/签名/定稿按钮",
    (await p.getByRole("button", { name: "历史", exact: true }).count()) === 0
    && (await p.getByRole("button", { name: "签名", exact: true }).count()) === 0
    && (await p.getByRole("button", { name: "定稿", exact: true }).count()) === 0);
  check("药剂列表更多菜单仅两项", await (async () => {
    await p.locator('button[title="更多：导入导出与标签"]').click();
    const txt = await p.locator(".fixed.z-50").innerText();
    return txt.includes("结构检索") && txt.includes("导入药剂库")
      && !txt.includes("导出 SDF") && !txt.includes("打印");
  })());

  // 8. 删普通库后条目归入默认库、默认库禁删（子库功能已注释）
  // [子库功能已注释 2026-12-30] 原代码：
  // const child = await p.request.post(`${BASE}/api/collections`,
  //   { data: { name: "审查子库", kind: "sample", parent_id: A } });
  const child = await p.request.post(`${BASE}/api/collections`,
    { data: { name: "审查临时库", kind: "sample" } });
  const childId = (await child.json()).id;
  childSid = (await p.request.post(`${BASE}/api/samples`,
    { data: { name: "审查临时库药剂", collection_id: childId } })).json().id;
  await p.request.delete(`${BASE}/api/collections/${childId}`);
  const childCols = await (await p.request.get(`${BASE}/api/collections?kind=sample`)).json();
  check("删普通库后无残留、默认库禁删", !childCols.items.some((c) => c.id === childId)
    && (await p.request.delete(`${BASE}/api/collections/${sampleDef.id}`)).status() === 400);

  check("无 console/pageerror", errors.length === 0, errors.join(" | "));
} finally {
  for (const id of [sid1, sid2, sentId, childSid].filter(Boolean)) {
    await p.request.delete(`${BASE}/api/samples/${id}`).catch(() => {});
  }
  for (const id of [A, B].filter(Boolean)) {
    await p.request.delete(`${BASE}/api/collections/${id}`).catch(() => {});
  }
  await b.close();
}
