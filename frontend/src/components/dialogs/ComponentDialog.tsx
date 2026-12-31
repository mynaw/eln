import { api } from "../../api";
import type { Component } from "../../api";
import { sortByName } from "../../sortutil";
import { COMPONENT_ROLES, YIELD_ROLE, FUNCTION_TAGS, ROLE_HINTS, OUTPUT_ROLES } from "../../roleutil";
import { ICH_IMPURITY_CLASSES } from "../../standards";
import { Button, Dialog, SelectField, TextField, useGuardedDialogClose } from "../../ui";
import { Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { ErrorLine, num, useSubmit } from "./Common";

export function ComponentDialog({
  rid,
  comp,
  onClose,
  onSaved,
}: {
  rid: number;
  comp?: Component;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [role, setRole] = useState(comp?.role ?? "反应物");
  const [functions, setFunctions] = useState<string[]>(comp?.function_tags ?? []);
  const [desired, setDesired] = useState(comp ? comp.is_desired_product === 1 : role === "产物");
  const [impurityClass, setImpurityClass] = useState(comp?.impurity_class ?? "");
  const [sampleId, setSampleId] = useState(comp?.sample_id ? String(comp.sample_id) : "");
  const [label, setLabel] = useState(comp?.label ?? "");
  const [eq, setEq] = useState(comp?.equivalents != null ? String(comp.equivalents) : "");
  const [amount, setAmount] = useState(comp?.amount != null ? String(comp.amount) : "");
  const [unit, setUnit] = useState(comp?.unit ?? "g");
  const [actual, setActual] = useState(comp?.actual != null ? String(comp.actual) : "");
  const [mw, setMw] = useState(comp?.mw != null ? String(comp.mw) : "");
  const [samples, setSamples] = useState<{ id: number; name: string; code: string | null }[]>([]);
  const { busy, err, run } = useSubmit(onSaved);

  // 打开弹窗时的初始快照：任一字段不同即视为有未保存修改
  const [initial] = useState(() => ({
    role: comp?.role ?? "反应物",
    functions: (comp?.function_tags ?? []).join(","),
    desired: comp ? comp.is_desired_product === 1 : false,
    impurityClass: comp?.impurity_class ?? "",
    sampleId: comp?.sample_id ? String(comp.sample_id) : "",
    label: comp?.label ?? "",
    eq: comp?.equivalents != null ? String(comp.equivalents) : "",
    amount: comp?.amount != null ? String(comp.amount) : "",
    unit: comp?.unit ?? "g",
    actual: comp?.actual != null ? String(comp.actual) : "",
    mw: comp?.mw != null ? String(comp.mw) : "",
  }));
  const dirty =
    role !== initial.role || functions.join(",") !== initial.functions ||
    desired !== initial.desired || impurityClass !== initial.impurityClass ||
    sampleId !== initial.sampleId || label !== initial.label ||
    eq !== initial.eq || amount !== initial.amount || unit !== initial.unit ||
    actual !== initial.actual || mw !== initial.mw;
  const requestClose = useGuardedDialogClose({ dirty, busy, onClose });

  useEffect(() => {
    const ac = new AbortController();
    api
      .samples("all", "", ac.signal)
      .then((list) => setSamples(
        sortByName(list.map((s) => ({ id: s.id, name: s.name, code: s.code })), (s) => s.name)))
      .catch(() => undefined);
    return () => ac.abort();
  }, []);

  const submit = () =>
    run(async () => {
      const body = {
        role,
        functions: role === "收率" ? undefined : functions,
        is_desired_product: role === "收率" ? undefined : (desired ? 1 : 0),
        impurity_class: role === "收率" ? undefined : impurityClass,
        sample_id: sampleId ? Number(sampleId) : null,
        label: label.trim(),
        equivalents: num(eq),
        amount: num(amount),
        unit: unit.trim() || "g",
        actual: num(actual),
        mw: num(mw),
      };
      if (comp) await api.patchComponent(comp.id, body);
      else await api.addComponent(rid, body);
    });

  return (
    <Dialog
      title={comp ? "编辑组分" : "添加组分"}
      onClose={requestClose}
      dirty={dirty}
      busy={busy}
      footer={
        <>
          <Button onClick={requestClose} disabled={busy}>取消</Button>
          <Button variant="primary" onClick={submit} disabled={busy}>
            {busy && <Loader2 size={13} className="animate-spin" />}
            保存
          </Button>
        </>
      }
    >
      <div className="grid grid-cols-2 gap-3">
        <SelectField
          label="角色（单选）"
          value={role}
          onChange={(r) => { setRole(r); if ((OUTPUT_ROLES as readonly string[]).includes(r)) setDesired(r === "产物"); else setDesired(false); }}
          options={[...COMPONENT_ROLES, YIELD_ROLE].map((r) => ({
            value: r,
            label: r,
          }))}
        />
        <div className="col-span-2 -mt-1 text-[11px] text-faint">
          {ROLE_HINTS[role] || ""}
        </div>
        {role === "收率" ? (
          <>
            <TextField label="产物摩尔质量" value={mw} onChange={setMw} type="number"
              placeholder="MW" />
            <TextField label="质量 (g)" value={actual} onChange={setActual} type="number"
              placeholder="产物实际称量（克）" />
            <ErrorLine err={err} />
          </>
        ) : (
          <>
        <label className="block">
          <span className="mb-1 block text-[11.5px] text-muted">关联药剂</span>
          <select
            value={sampleId}
            onChange={(e) => setSampleId(e.target.value)}
            className="h-8 w-full rounded-md border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
          >
            <option value="">（不关联，用下面的名称）</option>
            {samples.map((s) => (
              <option key={s.id} value={s.id}>
                {s.code ? `${s.code} · ` : ""}
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <TextField
          label="名称 / 标签"
          value={label}
          onChange={setLabel}
          span={2}
          placeholder="不关联药剂时填这里，比如 DCM"
        />
        <TextField label="当量" value={eq} onChange={setEq} type="number" />
        <div className="grid grid-cols-[1fr_72px] gap-2">
          <TextField label="用量" value={amount} onChange={setAmount} type="number" />
          <TextField label="单位" value={unit} onChange={setUnit} />
        </div>
        <TextField label="实测 (g)" value={actual} onChange={setActual} type="number" />
        {(OUTPUT_ROLES as readonly string[]).includes(role) && (
          <label className="col-span-2 flex items-center gap-2 text-[12px] text-ink">
            <input type="checkbox" checked={desired}
                   onChange={(e) => setDesired(e.target.checked)} className="accent-accent" />
            目标产物（ORD is_desired_product，用于区分副产/中间体）
          </label>
        )}
        {(role === "副产物" || role === "副作用产物") && (
          <div className="col-span-2">
            <div className="mb-1 text-[11.5px] text-muted">ICH 杂质类别（可选）</div>
            <select
              data-testid="component-impurity-class"
              value={impurityClass}
              onChange={(e) => setImpurityClass(e.target.value)}
              className="h-8 w-full rounded-md border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
            >
              <option value="">— 不指定 —</option>
              {ICH_IMPURITY_CLASSES.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
        )}
        <div className="col-span-2">
          <div className="mb-1 text-[11.5px] text-muted">功能标签（可多选）</div>
          <div className="flex max-h-36 flex-wrap gap-x-3 gap-y-1.5 overflow-y-auto rounded-lg border border-line bg-canvas px-2.5 py-2">
            {FUNCTION_TAGS.map((tag) => (
              <label key={tag} className="flex cursor-pointer items-center gap-1 text-[12px] text-ink">
                <input
                  type="checkbox"
                  checked={functions.includes(tag)}
                  onChange={() => setFunctions((prev) =>
                    prev.includes(tag) ? prev.filter((t) => t !== tag) : [...prev, tag])}
                  className="accent-accent"
                />
                {tag}
              </label>
            ))}
          </div>
        </div>
        <ErrorLine err={err} />
          </>
        )}
      </div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- 集合
