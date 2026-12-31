import { api } from "../../api";
import { SAMPLE_MAIN_CATEGORIES, LEGACY_SAMPLE_MAIN_CATEGORIES, FUNCTION_TAGS, sampleClassification } from "../../roleutil";
import { GHS_SIGNALS, COMMON_GHS_CODES, GHS_H_CODES, CONTROL_TYPES, GB37885_CATEGORIES, categoryPrefix,
  ICH_SOLVENT_CLASSES, ICH_SOLVENT_HINTS } from "../../standards";
import type { Collection, SampleRecord } from "../../api";
import { Button, Dialog, SelectField, TextArea, TextField, useGuardedDialogClose } from "../../ui";
import { Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ErrorLine, num, useSubmit } from "./Common";

export function EditSampleDialog({
  record,
  collections,
  defaultCollection,
  onClose,
  onSaved,
}: {
  record?: SampleRecord;
  collections?: Collection[];
  defaultCollection?: number | null;
  onClose: () => void;
  onSaved: (id?: number) => void;
}) {
  const [name, setName] = useState(record?.name ?? "");
  const [nameEn, setNameEn] = useState(record?.name_en ?? "");
  const [collectionId, setCollectionId] = useState(
    String(record?.collection_id ?? defaultCollection ?? ""));
  const [code, setCode] = useState(record?.code ?? "");
  const [cas, setCas] = useState(record?.cas ?? "");
  const [smiles, setSmiles] = useState(record?.smiles ?? "");
  const [purity, setPurity] = useState(record?.purity ?? "");
  const [state, setState] = useState(record?.state ?? "");
  const [location, setLocation] = useState(record?.location ?? "");
  const [amount, setAmount] = useState(record?.amount != null ? String(record.amount) : "");
  const [unit, setUnit] = useState(record?.unit ?? "g");
  const [note, setNote] = useState(record?.note ?? "");
  const [init] = useState(() => sampleClassification(record?.roles));
  const [main, setMain] = useState(init.main);
  const [functions, setFunctions] = useState<string[]>(init.functions);
  // 旧版角色标签（如「反应物」「试剂」）不在新词表里，但原样保留，
  // 不能因用户打开编辑框、改个纯度就把它清掉。
  const [legacyRoles] = useState<string[]>(init.legacy);
  const rolesValue = [main, ...functions, ...legacyRoles].filter(Boolean).join(",");
  const [anomer, setAnomer] = useState(record?.anomer ?? "");
  /* 库存与安全 / 法规合规（2026-12-13） */
  const [supplier, setSupplier] = useState(record?.supplier ?? "");
  const [batch, setBatch] = useState(record?.batch ?? "");
  const [expiryDate, setExpiryDate] = useState(record?.expiry_date ?? "");
  const [storageCond, setStorageCond] = useState(record?.storage_cond ?? "");
  const [openedDate, setOpenedDate] = useState(record?.opened_date ?? "");
  const [stockMin, setStockMin] = useState(record?.stock_min ?? "");
  const [locationPath, setLocationPath] = useState(record?.location_path ?? "");
  const [hazard, setHazard] = useState(record?.hazard ?? "");
  const [sdsUrl, setSdsUrl] = useState(record?.sds_url ?? "");
  const [hazardClass, setHazardClass] = useState(record?.hazard_class ?? "");
  const [controlType, setControlType] = useState(record?.control_type ?? "");
  const [filingNo, setFilingNo] = useState(record?.filing_no ?? "");
  const [dualLock, setDualLock] = useState(record?.dual_lock === 1);
  /* GB 30000 / 危化品目录 / GB/T 37885（2026-12-29） */
  const [ghsSignal, setGhsSignal] = useState(record?.ghs_signal ?? "");
  const [ghsCodes, setGhsCodes] = useState(record?.ghs_codes ?? "");
  const [hazardListNo, setHazardListNo] = useState(record?.hazard_list_no ?? "");
  const [categoryCode, setCategoryCode] = useState(record?.category_code ?? "");
  const [ichSolventClass, setIchSolventClass] = useState(record?.ich_solvent_class ?? "");
  const [gmpStartingMaterial, setGmpStartingMaterial] = useState(record?.gmp_starting_material === 1);
  type Tab = "basic" | "class" | "stock" | "safety";
  const [tab, setTab] = useState<Tab>("basic");
  const [casBusy, setCasBusy] = useState(false);
  const [casNote, setCasNote] = useState("");
  // 每次 CAS 查询/输入变更递增；旧请求回来时序号不匹配，不能覆盖新输入。
  const casSeq = useRef(0);
  const newId = useRef<number | undefined>(undefined);
  const { busy, err, run } = useSubmit(() => onSaved(newId.current ?? record?.id));

  // 打开弹窗时的初始快照：任何字段与它不同即视为有未保存修改
  const [initial] = useState(() => ({
    name: record?.name ?? "",
    nameEn: record?.name_en ?? "",
    collectionId: String(record?.collection_id ?? defaultCollection ?? ""),
    code: record?.code ?? "",
    cas: record?.cas ?? "",
    smiles: record?.smiles ?? "",
    purity: record?.purity ?? "",
    state: record?.state ?? "",
    location: record?.location ?? "",
    amount: record?.amount != null ? String(record.amount) : "",
    unit: record?.unit ?? "g",
    note: record?.note ?? "",
    roles: [init.main, ...init.functions, ...init.legacy].filter(Boolean).join(","),
    anomer: record?.anomer ?? "",
    supplier: record?.supplier ?? "",
    batch: record?.batch ?? "",
    expiryDate: record?.expiry_date ?? "",
    storageCond: record?.storage_cond ?? "",
    openedDate: record?.opened_date ?? "",
    stockMin: record?.stock_min ?? "",
    locationPath: record?.location_path ?? "",
    hazard: record?.hazard ?? "",
    sdsUrl: record?.sds_url ?? "",
    hazardClass: record?.hazard_class ?? "",
    controlType: record?.control_type ?? "",
    filingNo: record?.filing_no ?? "",
    dualLock: record?.dual_lock === 1,
    ghsSignal: record?.ghs_signal ?? "",
    ghsCodes: record?.ghs_codes ?? "",
    hazardListNo: record?.hazard_list_no ?? "",
    categoryCode: record?.category_code ?? "",
    ichSolventClass: record?.ich_solvent_class ?? "",
    gmpStartingMaterial: record?.gmp_starting_material === 1,
  }));
  const dirty =
    name !== initial.name || nameEn !== initial.nameEn || collectionId !== initial.collectionId ||
    code !== initial.code || cas !== initial.cas ||
    smiles !== initial.smiles || purity !== initial.purity || state !== initial.state ||
    location !== initial.location || amount !== initial.amount || unit !== initial.unit ||
    note !== initial.note || rolesValue !== initial.roles || anomer !== initial.anomer ||
    supplier !== initial.supplier || batch !== initial.batch ||
    expiryDate !== initial.expiryDate || storageCond !== initial.storageCond ||
    openedDate !== initial.openedDate || stockMin !== initial.stockMin ||
    hazard !== initial.hazard || sdsUrl !== initial.sdsUrl ||
    hazardClass !== initial.hazardClass || controlType !== initial.controlType ||
    filingNo !== initial.filingNo || dualLock !== initial.dualLock ||
    ghsSignal !== initial.ghsSignal || ghsCodes !== initial.ghsCodes ||
    hazardListNo !== initial.hazardListNo || categoryCode !== initial.categoryCode ||
    ichSolventClass !== initial.ichSolventClass || gmpStartingMaterial !== initial.gmpStartingMaterial ||
    locationPath !== initial.locationPath;
  const requestClose = useGuardedDialogClose({ dirty, busy, onClose });

  useEffect(() => () => { casSeq.current += 1; }, []);

  const invalidateCasLookup = () => {
    casSeq.current += 1;
    setCasBusy(false);
    setCasNote("");
  };

  const toggleFunction = (tag: string) =>
    setFunctions((prev) => prev.includes(tag) ? prev.filter((t) => t !== tag) : [...prev, tag]);

  const changeMain = (next: string) => {
    setMain(next);
    const allowed = categoryPrefix(next);
    if (categoryCode && allowed && !allowed.split("/").includes(categoryCode[0].toUpperCase())) {
      setCategoryCode("");
    }
  };

  const toggleHCode = (code: string) => {
    const list = ghsCodes.split(",").map((x) => x.trim().toUpperCase()).filter(Boolean);
    const next = list.includes(code) ? list.filter((x) => x !== code) : [...list, code];
    setGhsCodes(next.join(","));
  };

  const resolveCas = async () => {
    if (!cas.trim()) return;
    const seq = ++casSeq.current;
    setCasBusy(true);
    setCasNote("");
    try {
      const d = await api.resolveCas(cas.trim());
      if (seq !== casSeq.current) return;
      setSmiles(d.smiles);
      setCasNote(`已解析：${d.formula || d.smiles}（来源 ${d.source}）`);
    } catch (e) {
      if (seq !== casSeq.current) return;
      setCasNote(e instanceof Error ? e.message : String(e));
    } finally {
      if (seq === casSeq.current) setCasBusy(false);
    }
  };

  const submit = () =>
    run(async () => {
      const cn = name.trim(), en = nameEn.trim();
      if (!cn && !en) throw new Error("中文名与英文名至少填一项");
      const body: Record<string, unknown> = {
        name: cn || en,
        name_en: en || null,
        collection_id: collectionId ? Number(collectionId) : null,
        code: code.trim(),
        cas: cas.trim(),
        purity: purity.trim(),
        state: state.trim(),
        location: location.trim(),
        amount: num(amount),
        unit: unit.trim() || "g",
        note: note.trim(),
        roles: rolesValue,
        anomer: anomer.trim(),
        supplier: supplier.trim(), batch: batch.trim(), expiry_date: expiryDate.trim(),
        storage_cond: storageCond.trim(), opened_date: openedDate.trim(), stock_min: stockMin.trim(),
        hazard: hazard.trim(), sds_url: sdsUrl.trim(), hazard_class: hazardClass.trim(),
        control_type: controlType.trim(), filing_no: filingNo.trim(), dual_lock: dualLock ? 1 : 0,
        ghs_signal: ghsSignal.trim(), ghs_codes: ghsCodes.trim().toUpperCase(),
        hazard_list_no: hazardListNo.trim(), category_code: categoryCode.trim().toUpperCase(),
        ich_solvent_class: ichSolventClass.trim(),
        gmp_starting_material: gmpStartingMaterial ? 1 : 0,
        location_path: locationPath.trim(),
      };
      const changedSmiles = (record?.smiles ?? "") !== smiles;
      if (!record || changedSmiles) body.smiles = smiles.trim();
      if (record) {
        if (!changedSmiles) delete body.smiles;
        await api.patchSample(record.id, body);
      } else {
        const r = await api.createSample(body);
        newId.current = r.id;
      }
    });

  const tabs: { key: Tab; label: string; filled: boolean }[] = [
    { key: "basic", label: "基本信息", filled: true },
    { key: "class", label: "分类与编码", filled: !!(main || functions.length || categoryCode) },
    { key: "stock", label: "库存", filled: !!(supplier || batch || expiryDate || openedDate || storageCond || stockMin) },
    { key: "safety", label: "安全与法规", filled: !!(hazard || ghsSignal || ghsCodes || sdsUrl || hazardClass || controlType || filingNo || dualLock || hazardListNo || ichSolventClass || gmpStartingMaterial) },
  ];

  return (
    <Dialog
      title={record ? "编辑药剂" : "新建药剂"}
      subtitle={record ? record.name : "中文名与英文名至少填一项，SMILES 会自动算分子式与分子量"}
      onClose={requestClose}
      dirty={dirty}
      busy={busy}
      width="680px"
      footer={
        <>
          <Button onClick={requestClose} disabled={busy}>取消</Button>
          <Button variant="primary" onClick={submit} disabled={busy || (!name.trim() && !nameEn.trim())}>
            {busy && <Loader2 size={13} className="animate-spin" />}
            保存
          </Button>
        </>
      }
    >
      <div className="mb-3 flex gap-1 border-b border-line pb-0.5">
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            data-testid={`sample-tab-${t.key}`}
            onClick={() => setTab(t.key)}
            className={`flex items-center gap-1 rounded-t-md px-3 py-1.5 text-[12px] transition-colors ${
              tab === t.key
                ? "bg-accent-soft font-medium text-accent"
                : "text-muted hover:bg-canvas hover:text-ink"
            }`}
          >
            {t.label}
            {t.key !== "basic" && t.filled && (
              <span className="h-1.5 w-1.5 rounded-full bg-accent" title="已填写" />
            )}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-2 gap-3">
        {tab === "basic" && (
          <>
            <TextField label="中文名" value={name} onChange={setName} autoFocus span={2}
              hint="中文名与英文名至少填一项" />
            <TextField label="英文名" value={nameEn} onChange={setNameEn} span={2} />
            <TextField label="编号" value={code} onChange={setCode} placeholder="7-48" />
            {!!collections?.length && (
              <div>
                <div className="mb-1 text-[11.5px] text-muted">所属药剂库</div>
                <select
                  data-testid="sample-library"
                  value={collectionId}
                  onChange={(e) => setCollectionId(e.target.value)}
                  className="h-8 w-full rounded-md border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
                >
                  {collections.map((c) => (
                    <option key={c.id} value={c.id}>{c.name}{c.is_default ? "（默认）" : ""}</option>
                  ))}
                </select>
              </div>
            )}
            <div className="min-w-0">
              <div className="mb-1 text-[11.5px] text-muted">CAS</div>
              <div className="flex gap-1">
                <input
                  value={cas}
                  onChange={(e) => { invalidateCasLookup(); setCas(e.target.value); }}
                  placeholder="如 64-17-5"
                  className="min-w-0 flex-1 rounded-md border border-line bg-surface px-2 py-1.5 text-[12.5px] text-ink outline-none focus:border-accent"
                />
                <button
                  type="button"
                  disabled={!cas.trim() || casBusy}
                  onClick={() => void resolveCas()}
                  title="联网把 CAS 号解析成结构（CAS Common Chemistry / PubChem）"
                  className="shrink-0 rounded-md border border-accent-line bg-accent-soft px-2 text-[11.5px] text-accent hover:bg-accent-soft/70 disabled:opacity-40"
                >
                  {casBusy ? <Loader2 size={12} className="animate-spin" /> : "查结构"}
                </button>
              </div>
              {casNote && <div className="mt-1 text-[10.5px] text-faint">{casNote}</div>}
            </div>
            <TextField label="纯度" value={purity} onChange={setPurity} placeholder="AR / 98%" />
            <TextField label="状态" value={state} onChange={setState} placeholder="固体 / 液体" />
            <SelectField
              label="端基构型（α/β）"
              value={anomer}
              onChange={setAnomer}
              options={[
                { value: "", label: "未指定（导出时按结构推定）" },
                { value: "α", label: "α" },
                { value: "β", label: "β" },
              ]}
            />
            <TextField label="存放位置" value={location} onChange={setLocation} />
            <div className="grid grid-cols-[1fr_72px] gap-2">
              <TextField label="存量" value={amount} onChange={setAmount} type="number" />
              <TextField label="单位" value={unit} onChange={setUnit} />
            </div>
            <div className="col-span-2">
              <TextArea
                label="SMILES / molfile"
                value={smiles}
                onChange={(v) => { if (v !== smiles) invalidateCasLookup(); setSmiles(v); }}
                rows={3}
                mono
                hint="改了就会重算分子式、分子量，并覆盖 2D 结构；留空表示清除结构"
              />
            </div>
            <div className="col-span-2">
              <TextArea label="备注" value={note} onChange={setNote} rows={3} />
            </div>
            <ErrorLine err={err} />
          </>
        )}

        {tab === "class" && (
          <>
            <div className="col-span-2">
              <div className="mb-1 text-[11.5px] text-muted">药剂主类别（单选，GB/T 37885-2019 十类）</div>
              <select
                data-testid="sample-main-category"
                value={main}
                onChange={(e) => changeMain(e.target.value)}
                className="h-8 w-full rounded-md border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
              >
                <option value="">— 未分类 —</option>
                {SAMPLE_MAIN_CATEGORIES.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
                {LEGACY_SAMPLE_MAIN_CATEGORIES.filter((c) => c === main).map((c) => (
                  <option key={c} value={c}>{c}（旧称，建议改选国标名称）</option>
                ))}
              </select>
            </div>
            <TextField
              label="GB/T 37885-2019 分类编码（五位）"
              value={categoryCode}
              onChange={setCategoryCode}
              placeholder={categoryPrefix(main) ? `${categoryPrefix(main)}0302（示例）` : "如 B0302"}
              span={2}
              hint={categoryPrefix(main)
                ? `大类代码 ${categoryPrefix(main)}；格式 = 大类字母 + 中类 2 位 + 小类 2 位（无小类填 00，99 为收容项）`
                : "先选药剂主类别，再填国标五位编码"}
            />
            <div className="col-span-2 text-[10.5px] leading-4 text-faint">
              {GB37885_CATEGORIES.map(([name, code]) => `${code} ${name}`).join(" · ")}
            </div>
            <div className="col-span-2">
              <div className="mb-1 text-[11.5px] text-muted">功能标签（可多选）</div>
              <div className="flex max-h-48 flex-wrap gap-x-3 gap-y-1.5 overflow-y-auto rounded-lg border border-line bg-canvas px-2.5 py-2">
                {FUNCTION_TAGS.map((tag) => (
                  <label key={tag} className="flex cursor-pointer items-center gap-1 text-[12px] text-ink" title={tag}>
                    <input
                      type="checkbox"
                      checked={functions.includes(tag)}
                      onChange={() => toggleFunction(tag)}
                      className="accent-accent"
                    />
                    {tag}
                  </label>
                ))}
              </div>
            </div>
            {legacyRoles.length > 0 && (
              <div className="col-span-2 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-2 text-[11px] leading-5 text-amber-800">
                旧版角色标签（原样保留）：{legacyRoles.join("、")}
                <span className="ml-1 text-[10.5px] opacity-80">· 新分类不使用这些旧称，保存时仍写回记录</span>
              </div>
            )}
            <ErrorLine err={err} />
          </>
        )}

        {tab === "stock" && (
          <>
            <TextField label="供应商" value={supplier} onChange={setSupplier} placeholder="如 Sigma-Aldrich" />
            <TextField label="生产批号" value={batch} onChange={setBatch} />
            <TextField label="有效期至" value={expiryDate} onChange={setExpiryDate} placeholder="2027-12-31" />
            <TextField label="开封日期" value={openedDate} onChange={setOpenedDate} placeholder="2026-12-13" />
            <TextField label="储存条件" value={storageCond} onChange={setStorageCond} placeholder="冷藏 2–8℃ / 避光 / 干燥" />
            <TextField label="库存下限" value={stockMin} onChange={setStockMin} placeholder="如 5 g" />
            <TextField
              label="层级库位（设备/层架/盒/孔）"
              value={locationPath}
              onChange={setLocationPath}
              span={2}
              placeholder="如 冷藏冰箱A/2层/盒03/A1"
              hint="用 / 分隔层级，便于扫码定位与库存盘点；旧的「存放位置」字段仍保留"
            />
            <ErrorLine err={err} />
          </>
        )}

        {tab === "safety" && (
          <>
            <div className="col-span-2 text-[11.5px] font-medium text-muted">GB 30000 GHS 与 SDS</div>
            <TextField label="GHS危险性（自由描述）" value={hazard} onChange={setHazard} placeholder="如 H225 高度易燃" />
            <div>
              <div className="mb-1 text-[11.5px] text-muted">GHS 信号词</div>
              <select
                data-testid="sample-ghs-signal"
                value={ghsSignal}
                onChange={(e) => setGhsSignal(e.target.value)}
                className="h-8 w-full rounded-md border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
              >
                <option value="">—</option>
                {GHS_SIGNALS.map((v) => <option key={v} value={v}>{v}</option>)}
              </select>
            </div>
            <TextField label="危化品目录序号（2015 版）" value={hazardListNo} onChange={setHazardListNo}
                       placeholder="1–4 位数字" />
            <div className="col-span-2">
              <TextField label="H 语句代码（逗号分隔）" value={ghsCodes} onChange={setGhsCodes}
                         placeholder="如 H225,H315" hint="仅接受 H + 3 位数字；下方常用代码可点选" />
              <div className="mt-1 flex max-h-20 flex-wrap gap-1 overflow-y-auto">
                {COMMON_GHS_CODES.map((code) => {
                  const on = ghsCodes.split(",").map((x) => x.trim().toUpperCase()).includes(code);
                  return (
                    <button key={code} type="button" title={`${code} ${GHS_H_CODES[code]}`}
                      onClick={() => toggleHCode(code)}
                      className={`rounded border px-1.5 py-0.5 text-[10.5px] leading-none ${
                        on ? "border-accent-line bg-accent-soft text-accent" : "border-line bg-canvas text-muted"
                      }`}>
                      {code}
                    </button>
                  );
                })}
              </div>
            </div>
            <TextField label="SDS链接" value={sdsUrl} onChange={setSdsUrl} placeholder="https://… 或文件路径" span={2} />
            <div className="col-span-2 mt-1 border-t border-line pt-2 text-[11.5px] font-medium text-muted">
              危化品与管制合规
            </div>
            <TextField label="危化品类别" value={hazardClass} onChange={setHazardClass} placeholder="如 易燃液体" />
            <div>
              <div className="mb-1 text-[11.5px] text-muted">管制类别</div>
              <select
                value={controlType}
                onChange={(e) => setControlType(e.target.value)}
                className="h-8 w-full rounded-md border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
              >
                <option value="">—</option>
                {CONTROL_TYPES.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
            <TextField label="备案编号" value={filingNo} onChange={setFilingNo} />
            <label className="flex items-end gap-2 pb-1.5 text-[12px] text-ink">
              <input type="checkbox" checked={dualLock} onChange={(e) => setDualLock(e.target.checked)}
                     className="accent-accent" />
              双人双锁管理
            </label>
            <div className="col-span-2 mt-1 border-t border-line pt-2 text-[11.5px] font-medium text-muted">
              ICH Q3C / Q7 合规
            </div>
            <div>
              <div className="mb-1 text-[11.5px] text-muted">ICH Q3C 残留溶剂分级</div>
              <select
                data-testid="sample-ich-solvent"
                value={ichSolventClass}
                onChange={(e) => setIchSolventClass(e.target.value)}
                className="h-8 w-full rounded-md border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
              >
                <option value="">— 未分类 —</option>
                {ICH_SOLVENT_CLASSES.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
              <div className="mt-1 text-[10.5px] leading-4 text-faint">
                {ICH_SOLVENT_HINTS[ichSolventClass] || "Class 1 应避免 / Class 2 限制 / Class 3 低毒"}
              </div>
            </div>
            <label className="flex items-end gap-2 pb-1.5 text-[12px] text-ink">
              <input type="checkbox" checked={gmpStartingMaterial}
                     onChange={(e) => setGmpStartingMaterial(e.target.checked)}
                     className="accent-accent" />
              ICH Q7/Q11 GMP 起点物料
            </label>
            <ErrorLine err={err} />
          </>
        )}
      </div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- 反应
