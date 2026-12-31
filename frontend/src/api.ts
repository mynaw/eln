export type Collection = {
  id: number;
  name: string;
  parent_id: number | null;
  kind: "sample" | "reaction";
  is_default: number;
  locked: number;
  samples: number;
  reactions: number;
};

export type SampleListItem = {
  id: number;
  code: string | null;
  name: string;
  name_en: string | null;
  cas: string | null;
  formula: string | null;
  mw: number | null;
  purity: string | null;
  state: string | null;
  location: string | null;
  collection_id: number | null;
  updated: string | null;
  has_mol: number;
  roles: string | null;
  tags: string | null;
  anomer?: string | null;
};

/** 结构化反应模板（23 自有） */
export type RTemplate = {
  id: number;
  name: string;
  conditions: string;
  components: { role: string; sample_id: number | null; label: string | null;
    equivalents: number | null; amount: number | null; unit: string | null }[];
  /** content：旧模板为纯字符串（text→md / chem→smiles）；新模板为完整块内容对象 */
  blocks: { kind: string; content: string | Record<string, unknown> }[];
  created: string;
};
export type RTemplateIn = {
  name: string;
  conditions?: string;
  components?: RTemplate["components"];
  blocks?: RTemplate["blocks"];
};

/** 逗号分隔的药剂分类/功能标签（不再按 / 拆，新标签含「高纯/专用试剂」）。 */
export function parseRoles(text: string | null | undefined): string[] {
  if (!text) return [];
  const out: string[] = [];
  for (const part of String(text).replace(/，/g, ",").split(",")) {
    const s = part.trim();
    if (s && !out.includes(s)) out.push(s);
  }
  return out;
}

export type ReactionListItem = {
  id: number;
  code: string | null;
  title: string;
  conditions: string | null;
  yield_pct: number | null;
  collection_id: number | null;
  updated: string | null;
  locked: number;
  n_comps: number;
  n_atts: number;
  tags: string | null;
};

export type Attachment = {
  id: number;
  kind: string | null;
  title: string | null;
  path: string | null;
  filename: string;
  exists: boolean;
  size: number | null;
};

export type Drawing = {
  id: number;
  title: string | null;
  kind: string | null;
  smiles: string | null;
  ket?: string | null;   // Ketcher 原生格式，保留文字标注
  svg?: string | null;   // Ketcher SVG 快照，用于显示文字
  png?: string | null;   // Ketcher PNG 快照(data URL)，DOCX 位图兜底
};

export type BlockContent = {
  md?: string;
  title?: string;
  time?: string;
  body?: string;
  done?: boolean;
  smiles?: string;
  caption?: string;
  cols?: string[];
  rows?: string[][];
  expr?: string;
  note?: string;
};

export type Block = {
  id: number;
  kind: "text" | "step" | "chem" | "table" | "calc" | string;
  content: BlockContent;
  created?: string;
  updated?: string;
};

export type SampleRecord = SampleListItem & {
  smiles: string | null;
  amount: number | null;
  unit: string | null;
  note: string | null;
  created: string | null;
  locked: number;
  /** 药剂库与反应库同级独立；后端不返回集合路径 */
  collection_path?: string;
  /* 库存与安全 / 法规合规（2026-12-13） */
  supplier: string | null;
  batch: string | null;
  expiry_date: string | null;
  storage_cond: string | null;
  opened_date: string | null;
  stock_min: string | null;
  hazard: string | null;
  sds_url: string | null;
  hazard_class: string | null;
  control_type: string | null;
  filing_no: string | null;
  dual_lock: number | null;
  /** 端基构型：手动 α / β（空=未填，导出时可按结构推定） */
  anomer?: string | null;
  /* GB 30000 / 危化品目录 / GB/T 37885 / InChIKey（2026-12-29） */
  ghs_signal?: string | null;
  ghs_codes?: string | null;
  hazard_list_no?: string | null;
  category_code?: string | null;
  inchikey?: string | null;
  ich_solvent_class?: string | null;
  gmp_starting_material?: number | null;
  location_path?: string | null;
};

export type ReactionRecord = ReactionListItem & {
  procedure: string | null;
  note: string | null;
  created: string | null;
  collection_path: string;
  setup?: string | null;
  workups?: string | null;
  outcomes?: string | null;
  reaction_type_class?: string | null;
  reaction_type?: string | null;
};

export type Component = {
  id: number;
  role: string;
  equivalents: number | null;
  amount: number | null;
  unit: string | null;
  actual: number | null;
  /** 该行摩尔量（mmol），后端按用量/单位/摩尔质量换算；算不出为 null */
  mmol?: number | null;
  /** label 存的是 SMILES（由反应式自动建的无关联组分）：界面画结构而非显示原文 */
  label_is_smiles?: boolean;
  label: string | null;
  /** 原手填编号/名称（按反应式回填结构后保留） */
  ref_code?: string | null;
  sample_id: number | null;
  /** 功能标签（多选，逗号存库、接口返回数组） */
  function_tags?: string[];
  casreact_code?: string;
  is_desired_product?: number | null;
  impurity_class?: string | null;
  s_name: string | null;
  s_code: string | null;
  s_mw: number | null;
  mw: number | null;
  s_formula: string | null;
  has_mol: number;
};

export type SampleDetail = {
  kind: "sample";
  record: SampleRecord;
  attachments: Attachment[];
  drawings: Drawing[];
  blocks: Block[];
  comps: Component[];
};

export type ReactionDetail = {
  kind: "reaction";
  record: ReactionRecord;
  attachments: Attachment[];
  drawings: Drawing[];
  blocks: Block[];
  comps: Component[];
};

export type Detail = SampleDetail | ReactionDetail;

export type Health = {
  ok: boolean;
  db: string;
  samples?: number;
  reactions?: number;
  attachments?: number;
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function errorMessage(status: number, text: string, statusText: string): string {
  let msg = text || statusText;
  try {
    const j = JSON.parse(text);
    if (j && j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
  } catch {
    /* 不是 JSON 就用原文 */
  }
  return msg || `请求失败（${status}）`;
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  // 库列表/详情等 JSON 必须实时：避免浏览器启发式缓存拿到旧库/旧归属
  const res = await fetch(`/api${path}`, { signal, cache: "no-store" });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new ApiError(res.status, errorMessage(res.status, text, res.statusText));
  }
  return (await res.json()) as T;
}

async function send<T>(method: "POST" | "PATCH" | "DELETE" | "PUT", path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text().catch(() => "");
  if (!res.ok) {
    throw new ApiError(res.status, errorMessage(res.status, text, res.statusText));
  }
  return (text ? JSON.parse(text) : {}) as T;
}

/** 合成路线（Synthetic Connections）：从反应式自动检出上下游连接。 */
export type RouteEdge = {
  from: number; to: number; from_code: string; to_code: string; shared: string[];
};
export type RouteNode = {
  id: number; drawing_id: number; code: string; title: string;
  yield_pct: number | null; n_reactants: number; n_products: number;
};
export type RouteData = {
  ok: boolean; nodes: RouteNode[]; edges: RouteEdge[];
  upstream: Record<string, RouteEdge[]>; downstream: Record<string, RouteEdge[]>;
};
export const allRoutes = () => get<RouteData>("/routes");
export const reactionRoute = (rid: number) =>
  get<{ ok: boolean; node: RouteNode; upstream: RouteEdge[]; downstream: RouteEdge[] }>(
    `/routes/reaction/${rid}`);
export const sameReaction = (rid: number) =>
  get<{ ok: boolean; canonical: string; experiments: {
    id: number; code: string; title: string; yield_pct: number | null;
  }[] }>(`/routes/same-reaction/${rid}`);
export const searchReactions = (smarts: string) =>
  get<{ ok: boolean; query: string; hits: {
    id: number; code: string; title: string; yield_pct: number | null; where: string[];
  }[] }>(`/routes/search?smarts=${encodeURIComponent(smarts)}`);

/** 极性变化（复用 22_ELN polarity 模块） */
export type PolarityResult = {
  ok: boolean;
  a: { smiles: string; formula: string; mw: number; logp: number; tpsa: number; hbd: number; hba: number };
  b: { smiles: string; formula: string; mw: number; logp: number; tpsa: number; hbd: number; hba: number };
  delta: { logp: number; tpsa: number; hbd: number; hba: number };
  score: number; verdict: string;
  groups: { name: string; before: number; after: number; delta: number }[];
  ionizable: boolean;
  lines: string[];
};
export const comparePolarity = (before: string, after: string) =>
  send<PolarityResult>("POST", "/polarity/compare", { before, after });

/** TLC Rf 预测（rfpred，独立环境；不可用时返回 503） */
export const RF_SOLVENTS = ["DCM", "MeOH", "MeCN", "Toluene", "Hexane", "Chloroform",
  "Acetone", "EtOH", "diethyl ether", "heptane", "petroleum ether (2-methylpentane)",
  "triethylamine", "EtOAc", "THF"];
export const predictRf = (body: { smiles: string; solvent_a: string; solvent_b: string; percent_a: number }) =>
  send<{ ok: boolean; rf: number } & typeof body>("POST", "/rf/predict", body);

/** 库级锁定：定稿锁定 / 解锁 / 批量签名归档（默认库除外）。 */
export type CollectionLockResult = {
  ok: boolean;
  locked: boolean;
  signed?: boolean;
  records: number;
  skipped?: number;
  skipped_signed?: number;
  collections: number;
  pw_set?: boolean;
};
export const lockCollection = (id: number, body: {
  locked: boolean;
  sign?: boolean;
  archive_pw?: string;
  meaning?: string;
  note?: string;
}) => send<CollectionLockResult>("POST", `/collections/${id}/lock`, body);

export const api = {
  health: (signal?: AbortSignal) => get<Health>("/health", signal),
  collections: (signal?: AbortSignal) =>
    get<{ items: Collection[]; orphan: { samples: number; reactions: number } }>(
      "/collections",
      signal,
    ),
  tags: (signal?: AbortSignal) =>
    get<{ ok: boolean; samples: { name: string; color: string }[];
          reactions: { name: string; color: string }[] }>("/tags", signal),
  samples: (collection: string, q: string, signal?: AbortSignal, tags?: string[]) =>
    get<SampleListItem[]>(
      `/samples?collection=${encodeURIComponent(collection)}&q=${encodeURIComponent(q)}`
      + (tags && tags.length
        ? tags.map((t) => `&tags=${encodeURIComponent(t)}`).join("")
        : ""),
      signal,
    ),
  reactions: (collection: string, q: string, signal?: AbortSignal, tags?: string[]) =>
    get<ReactionListItem[]>(
      `/reactions?collection=${encodeURIComponent(collection)}&q=${encodeURIComponent(q)}`
      + (tags && tags.length
        ? tags.map((t) => `&tags=${encodeURIComponent(t)}`).join("")
        : ""),
      signal,
    ),
  detail: (kind: "sample" | "reaction", id: number, signal?: AbortSignal) =>
    get<Detail>(`/${kind === "sample" ? "samples" : "reactions"}/${id}`, signal),

  createCollection: (body: { name: string; parent_id?: number | null;
                             kind?: "sample" | "reaction" }) =>
    send<{ id: number }>("POST", "/collections", body),
  patchCollection: (id: number, body: { name?: string; parent_id?: number | null }) =>
    send("PATCH", `/collections/${id}`, body),
  deleteCollection: (id: number, password = "") =>
    send("DELETE", `/collections/${id}`, { password }),

  createSample: (body: Record<string, unknown>) => send<{ id: number }>("POST", "/samples", body),
  patchSample: (id: number, body: Record<string, unknown>) =>
    send("PATCH", `/samples/${id}`, body),
  deleteSample: (id: number) => send("DELETE", `/samples/${id}`),
  setStructure: (id: number, source: string) =>
    send<{ smiles: string; formula: string; mw: number }>("POST", `/samples/${id}/structure`, {
      source,
    }),

  createReaction: (body: Record<string, unknown>) =>
    send<{ id: number }>("POST", "/reactions", body),
  patchReaction: (id: number, body: Record<string, unknown>) =>
    send("PATCH", `/reactions/${id}`, body),
  deleteReaction: (id: number) => send("DELETE", `/reactions/${id}`),
  branchReaction: (id: number) => send<{ id: number; code: string; components: number; drawings: number; blocks: number }>(
    "POST", `/reactions/${id}/branch`),

  addComponent: (rid: number, body: Record<string, unknown>) =>
    send<{ id: number }>("POST", `/reactions/${rid}/components`, body),
  /** 从反应式 SMILES 自动建反应物/产物组分并填摩尔质量（幂等） */
  autoComponentsFromScheme: (rid: number, smiles: string) =>
    send<{
      ok: boolean;
      added: number;
      removed?: number;
      invalid?: string[];
      warnings?: string[];
      items: { role: string; label: string; mw: number }[];
      matched_by_order?: {
        id: number; role: string; ref_code: string; label: string; mw: number;
      }[];
    }>(
      "POST", `/reactions/${rid}/components/from-scheme`, { smiles }),
  patchComponent: (cid: number, body: Record<string, unknown>) =>
    send("PATCH", `/components/${cid}`, body),
  deleteComponent: (cid: number) => send("DELETE", `/components/${cid}`),

  uploadAttachment: (body: {
    owner_type: string;
    owner_id: number;
    name: string;
    b64: string;
    auth_token?: string;
  }) => send<{ id: number }>("POST", "/attachments", body),
  /** 大文件流式上传（multipart），>64MB 需带 auth_token；不整体进内存 */
  uploadAttachmentStream: (args: {
    owner_type: string;
    owner_id: number;
    name: string;
    file: File;
    auth_token?: string;
  }) => {
    const fd = new FormData();
    fd.append("owner_type", args.owner_type);
    fd.append("owner_id", String(args.owner_id));
    fd.append("name", args.name);
    if (args.auth_token) fd.append("auth_token", args.auth_token);
    fd.append("file", args.file);
    const headers: Record<string, string> = {};
    if (args.auth_token) headers["X-ELN-Upload-Token"] = args.auth_token;
    return fetch("/api/attachments/stream", { method: "POST", body: fd, headers }).then((res) =>
      res.ok
        ? (res.json() as Promise<{ id: number; kind: string }>)
        : res.text().then((t) => {
            let msg = t;
            try {
              msg = (JSON.parse(t) as { detail?: unknown }).detail as string;
            } catch {
              /* ignore */
            }
            throw new ApiError(res.status, msg || `上传失败（${res.status}）`);
          }),
    );
  },
  /** >64MB 附件：申请一次性上传授权（仅本次有效，可重复请求） */
  authorizeAttachment: (body: { owner_type: string; owner_id: number; name: string; size: number }) =>
    send<{ ok: boolean; token: string; expires_in: number }>("POST", "/attachments/authorize", body),
  deleteAttachment: (id: number) => send("DELETE", `/attachments/${id}`),

  addBlock: (body: { owner_type: string; owner_id: number; kind: string; content: unknown }) =>
    send<{ id: number }>("POST", "/blocks", body),
  patchBlock: (id: number, body: { kind?: string; content?: unknown }) =>
    send("PATCH", `/blocks/${id}`, body),
  deleteBlock: (id: number) => send("DELETE", `/blocks/${id}`),

  setLock: (kind: "sample" | "reaction", id: number, locked: boolean) =>
    send<{ locked: boolean }>("POST", "/lock", { kind, id, locked }),

  search: (
    q: string,
    mode: "text" | "sub" | "sim",
    collection: string,
    tags: string[] = [],
    signal?: AbortSignal,
  ) => {
    const params = new URLSearchParams({ q, mode, collection });
    for (const t of tags) params.append("tags", t);
    return get<{ items: SearchItem[]; mode: string }>(`/search?${params.toString()}`, signal);
  },

  templates: () => get<Template[]>("/templates"),
  addTemplate: (body: { name: string; content: string; kind?: string }) =>
    send<{ id: number }>("POST", "/templates", body),
  deleteTemplate: (id: number) => send("DELETE", `/templates/${id}`),

  versions: (kind: "sample" | "reaction", id: number) =>
    get<{ items: VersionItem[] }>(`/versions/${kind}/${id}`),
  restoreVersion: (kind: "sample" | "reaction", id: number, which: string) =>
    send("POST", `/versions/${kind}/${id}/restore`, { which }),

  importSdf: (body: { name: string; b64: string; collection_id?: number | null }) =>
    send<{ imported: number }>("POST", "/import/sdf", body),
  /** 把药剂完整复制到另一个药剂库（原库保留） */
  sendSample: (sid: number, target_collection_id: number) =>
    send<{ ok: boolean; id: number; source_id: number; target_collection_id: number }>(
      "POST", `/samples/${sid}/send`, { target_collection_id }),
  /** 通用药剂库导入：SDF/MOL/SMILES/CSV/TSV/XLSX/JSON/SQLite */
  importLibrary: (body: {
    name: string;
    b64: string;
    collection_id?: number | null;
    table?: string;
    sheet?: string;
  }) =>
    send<{
      ok: boolean;
      format: string;
      total: number;
      imported: number;
      skipped: number;
      structure_failed: number;
    }>("POST", "/import/library", body),

  saveExport: (body: { fmt: string; kind?: string; oid?: number; collection?: string; ids?: number[] }) =>
    send<{ ok: boolean; filename: string; path: string; size: number }>(
      "POST", "/export/save", body),
  openExportsFolder: () => send<{ ok: boolean; path: string }>("POST", "/export/open-folder"),

  /** 侧栏整库备份：后端直接落盘到项目 Downloads/，返回真实路径 */
  backupToDisk: () => send<{
    ok: boolean; name: string; path: string; size: number; files: number; attachments: number;
  }>("POST", "/export/backup-to-disk", {}),

  /** 用户数据备份：每次在 user_backups/ 下生成独立目录，不覆盖旧备份 */
  backupUserData: () => send<{
    ok: boolean; name: string; dir: string; files: number; bytes: number; created: string;
  }>("POST", "/backup/user-data", {}),
  listUserBackups: () => get<{
    ok: boolean; dir: string;
    items: {
      name: string; dir: string; created?: string; files?: number; db_path?: string;
      /** manual=手动备份；pre_restore=执行恢复前系统自动做的预备份 */
      kind?: string; restored_from?: string; note?: string;
    }[];
  }>("/backup/user-data/list"),
  openBackupFolder: () => send<{ ok: boolean; dir: string }>("POST", "/backup/user-data/open-folder", {}),
  /** 删除一份用户数据备份（手动备份或 _prerestore 自动备份） */
  deleteUserBackup: (name: string) =>
    send<{ ok: boolean; name?: string }>("DELETE", `/backup/user-data/${encodeURIComponent(name)}`),
  /** 从指定备份恢复用户数据（恢复前后端自动为当前数据留一份快照） */
  restoreUserData: (name: string) => send<{
    ok: boolean; name: string; auto_backup: string; auto_backup_kind?: string;
    files: number; created: string; note: string;
  }>("POST", "/backup/user-data/restore", { name }),
  /** 扫描 attachments/ 中未登记到数据库的孤儿附件（只读） */
  listOrphanAttachments: () =>
    get<OrphanAttachmentScan>("/attachments/orphans"),
  /** 清理孤儿附件：只允许传回上一次扫描返回的 paths，由后端二次校验后删除 */
  cleanupOrphanAttachments: (paths: string[]) =>
    send<{ ok: boolean; removed: number; freed_bytes?: number }>(
      "POST", "/attachments/orphans/cleanup", { paths }),

  resolveCas: (cas: string) => send<ResolvedCas>("POST", "/resolve-cas", { cas }),
  calendar: (year: number, month: number, tz?: string, signal?: AbortSignal) =>
    get<CalendarData>(`/calendar?year=${year}&month=${month}${tz ? `&tz=${encodeURIComponent(tz)}` : ""}`, signal),

  /** 批量 PDF 报告（目录 + 合并，保存到 exports/） */
  batchPdf: (body: { kind: string; collection_id?: number | null; ids?: number[]; title?: string }) =>
    send<{ ok: boolean; filename: string; path: string; size: number; count: number }>(
      "POST", "/batchpdf", body),
  /** 结构化反应模板（23 自有） */
  rtemplates: () =>
    get<{ ok: boolean; items: RTemplate[] }>("/rtemplates"),
  addRTemplate: (body: RTemplateIn) =>
    send<{ ok: boolean; id: number }>("POST", "/rtemplates", body),
  deleteRTemplate: (id: number) =>
    send<{ ok: boolean }>("DELETE", `/rtemplates/${id}`),
  applyRTemplate: (id: number, body: { title: string; collection_id?: number | null; code?: string }) =>
    send<{ ok: boolean; id: number; components: number; blocks: number }>(
      "POST", `/rtemplates/${id}/apply`, body),
  /** 记录签名 / 只读归档 */
  signStatus: (kind: "sample" | "reaction", id: number) =>
    get<{ ok: boolean; signed: boolean; pw_set: boolean; signer?: string;
      signed_at?: string; content_hash?: string; status?: string;
      unlocked_by?: string; unlocked_at?: string; reason?: string }>(
      `/sign/status/${kind}/${id}`),
  signRecord: (body: { kind: string; id: number; archive_pw?: string; note?: string;
                      meaning?: string; tsa_url?: string }) =>
    send<{ ok: boolean; signed: boolean; signer: string; signed_at: string; content_hash: string;
           meaning?: string; signature_mode?: string; tsa_gen_time?: string | null; tsa_note?: string }>(
      "POST", "/sign", body),
  unlockRecord: (body: { kind: string; id: number; password: string; reason?: string }) =>
    send<{ ok: boolean; signed: boolean; unlocked_by: string; unlocked_at: string }>(
      "POST", "/sign/unlock", body),
  changeSignPassword: (body: { old?: string; new: string }) =>
    send<{ ok: boolean; pw_set: boolean }>("POST", "/sign/password", body),
  computeYield: (rid: number, body: { mass_g?: number | null; product_mw?: number | null; base_eq?: number }) =>
    send<{ ok: boolean; base_mmol?: number; theo_g?: number; pct?: number; note: string }>(
      "POST", `/reactions/${rid}/yield`, body),
  recalc: (rid: number, componentId: number, mode: "amount" | "equiv") =>
    send<{ changed: number; note: string }>("POST", `/reactions/${rid}/recalc`, {
      component_id: componentId,
      mode,
    }),

  deleteDrawing: (id: number) => send("DELETE", `/drawings/${id}`),
  effects: (sid: number) => get<EffectsInfo>(`/effects/sample/${sid}`),
  printSettings: () => get<PrintSettings>("/print/settings"),
  savePrintSettings: (body: PrintSettings) => send<PrintSettings>("PUT", "/print/settings", body),

  // ---- 账户与管理员 ----
  authStatus: () => get<AuthStatus>("/auth/status"),
  changePassword: (oldPwd: string, newPwd: string) =>
    send("POST", "/auth/password", { old: oldPwd, new: newPwd }),
  adminOverview: () => get<AdminOverview>("/admin/overview"),
  adminCreateUser: (body: { name: string; password: string; quota_mb?: number }) =>
    send<{ user: AuthUser }>("POST", "/admin/users", body),
  adminPatchUser: (
    uid: string,
    body: { name?: string; password?: string; quota_mb?: number; role?: string },
  ) => send<{ user: AuthUser; relogin?: boolean }>("PATCH", `/admin/users/${uid}`, body),
  adminDeleteUser: (uid: string) => send("DELETE", `/admin/users/${uid}`),
  setAuthMode: (body: { enabled: boolean; name?: string; password?: string }) =>
    send<{ enabled: boolean }>("POST", "/admin/auth-mode", body),
  // ---- 设置里的网页开关 ----
  webStatus: () => get<WebStatus>("/web/status"),
  webStart: (lan: boolean) => send<{ ok: boolean; url: string; host: string; warning?: string }>("POST", "/web/start", { lan }),
  webStop: () => send<{ ok: boolean }>("POST", "/web/stop"),

  getDrawing: (id: number) => get<Drawing & { data: string; ket?: string; svg?: string; png?: string }>(`/drawings/${id}`),
  addDrawing: (body: {
    owner_type: "sample" | "reaction";
    owner_id: number;
    title?: string;
    kind?: string;
    smiles?: string;
    data?: string;
    ket?: string;
    svg?: string;
    png?: string;
  }) => send<{ id: number }>("POST", "/drawings", body),
  patchDrawing: (id: number, body: { title?: string; kind?: string; smiles?: string; data?: string; ket?: string; svg?: string; png?: string }) =>
    send("PATCH", `/drawings/${id}`, body),
};

export type CalendarEvent = { kind: "sample" | "reaction"; id: number; title: string; time: string };
export type CalendarData = { events: Record<string, CalendarEvent[]>; year: number; month: number };

export type ResolvedCas = {
  cas: string;
  smiles: string;
  formula: string;
  mw: number | null;
  source: string;
};

export type SearchItem = {
  kind: "sample" | "reaction";
  id: number;
  title: string;
  sub: string;
  score: number | null;
};

export type OrphanAttachment = { path: string; size: number };
export type OrphanAttachmentScan = {
  ok: boolean;
  items: OrphanAttachment[];
  total_bytes: number;
  count: number;
};

export type Template = { id: number; name: string; kind: string; content: string };

export type VersionItem = {
  kind: string;
  created: string;
  fields: Record<string, unknown>;
  n_blocks: number;
  n_drawings: number;
  n_components: number;
  n_attachments?: number;
};

export const structureUrl = (id: number, w: number, h: number) =>
  `/api/structure/sample/${id}.svg?w=${w}&h=${h}`;

export const smilesUrl = (smiles: string, w: number, h: number) =>
  `/api/structure/smiles.svg?q=${encodeURIComponent(smiles)}&w=${w}&h=${h}`;

export const attachmentUrl = (id: number) => `/api/attachment/${id}`;

/** 桌面壳外部浏览器打开同源链接用：批量签发短时访问票据（5 分钟有效）。
 *  pywebview 把 target="_blank" 交给系统浏览器，后者没有 WebView2 的登录 cookie。 */
export async function viewTicketUrls(paths: string[]): Promise<Record<string, string>> {
  if (!paths.length) return {};
  try {
    const d = await send<{ urls: Record<string, string> }>("POST", "/view-tickets", { paths });
    return d.urls || {};
  } catch {
    return {};
  }
}

export const exportUrl = (kind: "sample" | "reaction", id: number, fmt: "md" | "pdf" | "docx") =>
  `/api/export/record/${kind}/${id}?fmt=${fmt}`;

/** .eln（RO-Crate）包：整库 / 指定集合 / 单条记录。 */
export const elnExportUrl = (opts: { collection?: string; kind?: string; oid?: number } = {}) => {
  const p = new URLSearchParams();
  if (opts.oid != null) {
    if (opts.kind) p.set("kind", opts.kind);
    p.set("oid", String(opts.oid));
  } else if (opts.collection && opts.collection !== "all") {
    p.set("collection", opts.collection);
  }
  const q = p.toString();
  return "/api/export/eln" + (q ? "?" + q : "");
};

export const collectionExportUrl = (cid: number) => `/api/export/collection/${cid}?fmt=zip`;

export type EffectGroup = {
  name: string;
  fragment: string;
  atoms: number[];
  cls: string;
  sp: number | null;
  sm: number | null;
  sp_plus: number | null;
  ind: string;
  mes: string;
  dominant: string;
  aromatic: string;
  note: string;
};

export type EffectsInfo = {
  available: boolean;
  smiles: string;
  name: string;
  groups: EffectGroup[];
  message: string;
};

export const effectsSvgUrl = (
  sid: number,
  mode: "inductive" | "conjugated" | "both",
  atoms?: number[] | null,
) =>
  `/api/effects/sample/${sid}/svg?mode=${mode}&w=760&h=460` +
  (atoms && atoms.length ? `&highlight=${atoms.join(",")}` : "");

export type AuthUser = {
  id: string;
  name: string;
  role: "admin" | "user";
  quota_mb: number;
  created: string;
  data_dir?: string;
};

export type WebStatus = {
  running: boolean;
  url: string;
  host: string;
  account_mode: boolean;
  warning?: string;
};

export type AuthStatus = {
  enabled: boolean;
  me: AuthUser | null;
  users: AuthUser[];
  can_register: boolean;
  admin: AuthUser | null;
  env_locked: boolean;
};

export type AdminOverview = {
  auth_on: boolean;
  users: (AuthUser & { used_mb: number })[];
  admin: AuthUser | null;
  data_dir: string;
};

export type LabelPreset =
  | "brady-25x12"
  | "brady-38x19"
  | "brady-50x25"
  | "a4-3x8"
  | "custom";

export type PrintSettings = {
  preset: LabelPreset;
  copies: number;
  fields: string[];
  include_structure: boolean;
  a4_structure: boolean;
  custom_w: number;
  custom_h: number;
};

export const labelUrl = (kind: "sample" | "reaction", id: number) =>
  `/api/print/label/${kind}/${id}.pdf`;

export const printPageUrl = (kind: "sample" | "reaction", id: number) =>
  `/print/${kind}/${id}`;

export type LabelPair = { kind: "sample" | "reaction"; id: number };

export type LabelOptions = {
  preset: LabelPreset;
  copies: number;
  fields: string[];
  structure: boolean;
  customW?: number;
  customH?: number;
};

/** 批量标签 PDF 的地址；items 形如 sample:4,reaction:1 */
export const labelsUrl = (pairs: LabelPair[], o: LabelOptions) => {
  const p = new URLSearchParams();
  p.set("items", pairs.map((x) => `${x.kind}:${x.id}`).join(","));
  p.set("preset", o.preset);
  p.set("copies", String(o.copies));
  p.set("fields", o.fields.join(","));
  p.set("structure", o.structure ? "1" : "0");
  if (o.preset === "custom") {
    p.set("w", String(o.customW ?? 60));
    p.set("h", String(o.customH ?? 30));
  }
  return `/api/print/labels.pdf?${p.toString()}`;
};

export type LabelPlan = {
  preset: string;
  per_page: number;
  labels: number;
  pages: number;
  size: { w: number; h: number } | null;
  over_limit: boolean;
  limit: number;
};

export const labelsPlan = (count: number, o: LabelOptions) => {
  const p = new URLSearchParams();
  p.set("count", String(count));
  p.set("copies", String(o.copies));
  p.set("preset", o.preset);
  if (o.preset === "custom") {
    p.set("w", String(o.customW ?? 60));
    p.set("h", String(o.customH ?? 30));
  }
  return get<LabelPlan>(`/print/labels/plan?${p.toString()}`);
};

export const sdfExportUrl = (collection: string) =>
  `/api/export/sdf?collection=${encodeURIComponent(collection)}`;

export type StructureHit = {
  kind: "sample" | "reaction";
  id: number;
  owner_id?: number;
  name: string;
  code: string;
  smiles: string;
  inchikey: string;
  formula: string;
  mw: number | null;
  score: number;
};

export const structureSearch = (q: string, mode: string, threshold = 0.6) => {
  const p = new URLSearchParams({ q, mode, threshold: String(threshold) });
  return get<{ mode: string; total: number; items: StructureHit[] }>(
    `/search/structure?${p.toString()}`);
};

export type InventoryAlerts = {
  expiring: Array<Record<string, unknown> & { days_left?: number }>;
  low_stock: Array<Record<string, unknown>>;
  empty: Array<Record<string, unknown>>;
  expired: Array<Record<string, unknown> & { days_left?: number }>;
};

export const inventoryConsume = (body: {
  sample_id: number; amount: number; unit?: string; reaction_id?: number; note?: string;
}) => send<{ ok: boolean; deducted: number | null; remaining: number | null; reason: string }>(
  "POST", "/inventory/consume", body);

export const inventoryAlerts = (days = 30) =>
  get<InventoryAlerts>(`/inventory/alerts?days=${days}`);

export const inventoryConsumption = (sampleId?: number) =>
  get<{ items: Array<Record<string, unknown>> }>(
    `/inventory/consumption${sampleId ? `?sample_id=${sampleId}` : ""}`);

export const barcodeSolve = (code: string, defaultKind = "sample") =>
  get<{ ok: boolean; kind: "sample" | "reaction"; id: number; label: string }>(
    `/barcode/solve?code=${encodeURIComponent(code)}&default_kind=${defaultKind}`);

export const barcodeText = (kind: "sample" | "reaction", id: number) =>
  get<{ kind: string; id: number; text: string; short_code: string }>(
    `/barcode/text/${kind}/${id}`);
