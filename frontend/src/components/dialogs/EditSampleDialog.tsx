import { SAMPLE_ROLES, api, parseRoles } from "../../api";
import type { SampleRecord } from "../../api";
import { Button, Dialog, SelectField, TextArea, TextField, useGuardedDialogClose } from "../../ui";
import { Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ErrorLine, num, useSubmit } from "./Common";

export function EditSampleDialog({
  record,
  onClose,
  onSaved,
}: {
  record?: SampleRecord;
  onClose: () => void;
  onSaved: (id?: number) => void;
}) {
  const [name, setName] = useState(record?.name ?? "");
  const [code, setCode] = useState(record?.code ?? "");
  const [cas, setCas] = useState(record?.cas ?? "");
  const [smiles, setSmiles] = useState(record?.smiles ?? "");
  const [purity, setPurity] = useState(record?.purity ?? "");
  const [state, setState] = useState(record?.state ?? "");
  const [location, setLocation] = useState(record?.location ?? "");
  const [amount, setAmount] = useState(record?.amount != null ? String(record.amount) : "");
  const [unit, setUnit] = useState(record?.unit ?? "g");
  const [note, setNote] = useState(record?.note ?? "");
  const [roles, setRoles] = useState<string[]>(parseRoles(record?.roles));
  const [anomer, setAnomer] = useState(record?.anomer ?? "");
  /* 库存与安全 / 法规合规（2026-12-13） */
  const [supplier, setSupplier] = useState(record?.supplier ?? "");
  const [batch, setBatch] = useState(record?.batch ?? "");
  const [expiryDate, setExpiryDate] = useState(record?.expiry_date ?? "");
  const [storageCond, setStorageCond] = useState(record?.storage_cond ?? "");
  const [openedDate, setOpenedDate] = useState(record?.opened_date ?? "");
  const [stockMin, setStockMin] = useState(record?.stock_min ?? "");
  const [hazard, setHazard] = useState(record?.hazard ?? "");
  const [sdsUrl, setSdsUrl] = useState(record?.sds_url ?? "");
  const [hazardClass, setHazardClass] = useState(record?.hazard_class ?? "");
  const [controlType, setControlType] = useState(record?.control_type ?? "");
  const [filingNo, setFilingNo] = useState(record?.filing_no ?? "");
  const [dualLock, setDualLock] = useState(record?.dual_lock === 1);
  const [casBusy, setCasBusy] = useState(false);
  const [casNote, setCasNote] = useState("");
  // 每次 CAS 查询/输入变更递增；旧请求回来时序号不匹配，不能覆盖新输入。
  const casSeq = useRef(0);
  const newId = useRef<number | undefined>(undefined);
  const { busy, err, run } = useSubmit(() => onSaved(newId.current ?? record?.id));

  // 打开弹窗时的初始快照：任何字段与它不同即视为有未保存修改
  const [initial] = useState(() => ({
    name: record?.name ?? "",
    code: record?.code ?? "",
    cas: record?.cas ?? "",
    smiles: record?.smiles ?? "",
    purity: record?.purity ?? "",
    state: record?.state ?? "",
    location: record?.location ?? "",
    amount: record?.amount != null ? String(record.amount) : "",
    unit: record?.unit ?? "g",
    note: record?.note ?? "",
    roles: parseRoles(record?.roles).join(","),
    anomer: record?.anomer ?? "",
    supplier: record?.supplier ?? "",
    batch: record?.batch ?? "",
    expiryDate: record?.expiry_date ?? "",
    storageCond: record?.storage_cond ?? "",
    openedDate: record?.opened_date ?? "",
    stockMin: record?.stock_min ?? "",
    hazard: record?.hazard ?? "",
    sdsUrl: record?.sds_url ?? "",
    hazardClass: record?.hazard_class ?? "",
    controlType: record?.control_type ?? "",
    filingNo: record?.filing_no ?? "",
    dualLock: record?.dual_lock === 1,
  }));
  const dirty =
    name !== initial.name || code !== initial.code || cas !== initial.cas ||
    smiles !== initial.smiles || purity !== initial.purity || state !== initial.state ||
    location !== initial.location || amount !== initial.amount || unit !== initial.unit ||
    note !== initial.note || roles.join(",") !== initial.roles || anomer !== initial.anomer ||
    supplier !== initial.supplier || batch !== initial.batch ||
    expiryDate !== initial.expiryDate || storageCond !== initial.storageCond ||
    openedDate !== initial.openedDate || stockMin !== initial.stockMin ||
    hazard !== initial.hazard || sdsUrl !== initial.sdsUrl ||
    hazardClass !== initial.hazardClass || controlType !== initial.controlType ||
    filingNo !== initial.filingNo || dualLock !== initial.dualLock;
  const requestClose = useGuardedDialogClose({ dirty, busy, onClose });

  useEffect(() => () => { casSeq.current += 1; }, []);

  const invalidateCasLookup = () => {
    casSeq.current += 1;
    setCasBusy(false);
    setCasNote("");
  };

  const toggleRole = (role: string) =>
    setRoles((prev) => prev.includes(role) ? prev.filter((r) => r !== role) : [...prev, role]);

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
      const body: Record<string, unknown> = {
        name: name.trim(),
        code: code.trim(),
        cas: cas.trim(),
        purity: purity.trim(),
        state: state.trim(),
        location: location.trim(),
        amount: num(amount),
        unit: unit.trim() || "g",
        note: note.trim(),
        roles: roles.join(","),
        anomer: anomer.trim(),
        supplier: supplier.trim(), batch: batch.trim(), expiry_date: expiryDate.trim(),
        storage_cond: storageCond.trim(), opened_date: openedDate.trim(), stock_min: stockMin.trim(),
        hazard: hazard.trim(), sds_url: sdsUrl.trim(), hazard_class: hazardClass.trim(),
        control_type: controlType.trim(), filing_no: filingNo.trim(), dual_lock: dualLock ? 1 : 0,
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

  return (
    <Dialog
      title={record ? "编辑药剂" : "新建药剂"}
      subtitle={record ? record.name : "名称必填，SMILES 会自动算分子式与分子量"}
      onClose={requestClose}
      dirty={dirty}
      busy={busy}
      width="640px"
      footer={
        <>
          <Button onClick={requestClose} disabled={busy}>取消</Button>
          <Button variant="primary" onClick={submit} disabled={busy || !name.trim()}>
            {busy && <Loader2 size={13} className="animate-spin" />}
            保存
          </Button>
        </>
      }
    >
      <div className="grid grid-cols-2 gap-3">
        <TextField label="名称 *" value={name} onChange={setName} autoFocus span={2} />
        <TextField label="编号" value={code} onChange={setCode} placeholder="7-48" />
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
          <TextField label="用量" value={amount} onChange={setAmount} type="number" />
          <TextField label="单位" value={unit} onChange={setUnit} />
        </div>
        <TextArea
          label="SMILES / molfile"
          value={smiles}
          onChange={(v) => { if (v !== smiles) invalidateCasLookup(); setSmiles(v); }}
          rows={3}
          mono
          hint="改了就会重算分子式、分子量，并覆盖 2D 结构；留空表示清除结构"
        />
        {/* 库存与安全 / 法规合规（2026-12-13） */}
        <div className="col-span-2 mt-1 border-t border-line pt-2 text-[11.5px] font-medium text-muted">
          库存与安全
        </div>
        <TextField label="供应商" value={supplier} onChange={setSupplier} placeholder="如 Sigma-Aldrich" />
        <TextField label="生产批号" value={batch} onChange={setBatch} />
        <TextField label="有效期至" value={expiryDate} onChange={setExpiryDate} placeholder="2027-12-31" />
        <TextField label="开封日期" value={openedDate} onChange={setOpenedDate} placeholder="2026-12-13" />
        <TextField label="储存条件" value={storageCond} onChange={setStorageCond} placeholder="冷藏 2–8℃ / 避光 / 干燥" />
        <TextField label="库存下限" value={stockMin} onChange={setStockMin} placeholder="如 5 g" />
        <TextField label="GHS危险性" value={hazard} onChange={setHazard} placeholder="如 H225 高度易燃" />
        <TextField label="SDS链接" value={sdsUrl} onChange={setSdsUrl} placeholder="https://… 或文件路径" span={2} />
        <div className="col-span-2 mt-1 border-t border-line pt-2 text-[11.5px] font-medium text-muted">
          法规合规（危化品 / 易制毒易制爆）
        </div>
        <TextField label="危化品类别" value={hazardClass} onChange={setHazardClass} placeholder="如 易燃液体" />
        <div>
          <div className="mb-1 text-[11.5px] text-muted">管制类别</div>
          <select
            value={controlType}
            onChange={(e) => setControlType(e.target.value)}
            className="w-full rounded-md border border-line bg-surface px-2 py-1.5 text-[12.5px] text-ink outline-none focus:border-accent"
          >
            <option value="">—</option>
            <option value="易制毒一类">易制毒一类</option>
            <option value="易制毒二类">易制毒二类</option>
            <option value="易制毒三类">易制毒三类</option>
            <option value="易制爆">易制爆</option>
            <option value="剧毒">剧毒</option>
            <option value="普通危化品">普通危化品</option>
          </select>
        </div>
        <TextField label="备案编号" value={filingNo} onChange={setFilingNo} />
        <label className="flex items-end gap-2 pb-1.5 text-[12px] text-ink">
          <input type="checkbox" checked={dualLock} onChange={(e) => setDualLock(e.target.checked)}
                 className="accent-accent" />
          双人双锁管理
        </label>
        <TextArea label="备注" value={note} onChange={setNote} rows={3} />
        <div className="col-span-2">
          <div className="mb-1 text-[11.5px] text-muted">角色标签（可多选）</div>
          <div className="flex flex-wrap gap-x-3 gap-y-1.5 rounded-lg border border-line bg-canvas px-2.5 py-2">
            {SAMPLE_ROLES.map((role) => (
              <label key={role} className="flex cursor-pointer items-center gap-1 text-[12px] text-ink">
                <input
                  type="checkbox"
                  checked={roles.includes(role)}
                  onChange={() => toggleRole(role)}
                  className="accent-accent"
                />
                {role}
              </label>
            ))}
          </div>
        </div>
        <ErrorLine err={err} />
      </div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- 反应
