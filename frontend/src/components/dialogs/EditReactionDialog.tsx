import { api } from "../../api";
import type { Collection, ReactionRecord } from "../../api";
import { Button, Dialog, SelectField, TextArea, TextField, useGuardedDialogClose } from "../../ui";
import ReactionTemplateDialog from "../ReactionTemplateDialog";
import { CopyPlus, Loader2 } from "lucide-react";
import { useRef, useState } from "react";
import { ErrorLine, collOptions, num, useSubmit } from "./Common";
import { RXNO_CLASSES } from "../../standards";

export function EditReactionDialog({
  record,
  collections,
  defaultCollection,
  onClose,
  onSaved,
}: {
  record?: ReactionRecord;
  collections: Collection[];
  defaultCollection?: number | null;
  onClose: () => void;
  onSaved: (id?: number) => void;
}) {
  const [title, setTitle] = useState(record?.title ?? "");
  const [code, setCode] = useState(record?.code ?? "");
  const [coll, setColl] = useState(
    String(record?.collection_id ?? defaultCollection ?? collections[0]?.id ?? ""),
  );
  const [conditions, setConditions] = useState(record?.conditions ?? "");
  const [yieldPct, setYieldPct] = useState(
    record?.yield_pct != null ? String(record.yield_pct) : "",
  );
  const [procedure, setProcedure] = useState(record?.procedure ?? "");
  const [note, setNote] = useState(record?.note ?? "");
  const [rxnoClass, setRxnoClass] = useState(record?.reaction_type_class ?? "");
  const [reactionType, setReactionType] = useState(record?.reaction_type ?? "");
  const [setup, setSetup] = useState(record?.setup ?? "");
  const [workups, setWorkups] = useState(record?.workups ?? "");
  const [outcomes, setOutcomes] = useState(record?.outcomes ?? "");
  const newId = useRef<number | undefined>(undefined);
  const [templateOpen, setTemplateOpen] = useState(false);
  type Tab = "basic" | "class" | "procedure" | "ord";
  const [tab, setTab] = useState<Tab>("basic");
  const { busy, err, run } = useSubmit(() => onSaved(newId.current ?? record?.id));

  // 打开弹窗时的初始快照：任何字段与它不同即视为有未保存修改
  const [initial] = useState(() => ({
    title: record?.title ?? "",
    code: record?.code ?? "",
    coll: String(record?.collection_id ?? defaultCollection ?? collections[0]?.id ?? ""),
    conditions: record?.conditions ?? "",
    yieldPct: record?.yield_pct != null ? String(record.yield_pct) : "",
    procedure: record?.procedure ?? "",
    note: record?.note ?? "",
    rxnoClass: record?.reaction_type_class ?? "",
    reactionType: record?.reaction_type ?? "",
    setup: record?.setup ?? "",
    workups: record?.workups ?? "",
    outcomes: record?.outcomes ?? "",
  }));
  const dirty =
    title !== initial.title || code !== initial.code || coll !== initial.coll ||
    conditions !== initial.conditions || yieldPct !== initial.yieldPct ||
    procedure !== initial.procedure || note !== initial.note ||
    rxnoClass !== initial.rxnoClass || reactionType !== initial.reactionType ||
    setup !== initial.setup || workups !== initial.workups || outcomes !== initial.outcomes;
  const requestClose = useGuardedDialogClose({ dirty, busy, onClose });

  const submit = () =>
    run(async () => {
      const body: Record<string, unknown> = {
        title: title.trim(),
        code: code.trim(),
        collection_id: coll ? Number(coll) : null,
        conditions: conditions.trim(),
        yield_pct: num(yieldPct),
        procedure: procedure.trim(),
        note: note.trim(),
        reaction_type_class: rxnoClass.trim(),
        reaction_type: reactionType.trim(),
        setup: setup.trim(),
        workups: workups.trim(),
        outcomes: outcomes.trim(),
      };
      if (record) await api.patchReaction(record.id, body);
      else {
        const r = await api.createReaction(body);
        newId.current = r.id;
      }
    });

  return (
    <>
    <Dialog
      title={record ? "编辑反应" : "新建反应"}
      subtitle={record ? record.title : "标题必填；组成与笔记在详情页里加"}
      onClose={requestClose}
      dirty={dirty}
      busy={busy}
      width="680px"
      footer={
        <>
          {!record && (
            <Button variant="ghost" onClick={() => setTemplateOpen(true)} title="用结构化模板一键建反应">
              <CopyPlus size={12} />
              从模板新建
            </Button>
          )}
          <Button onClick={requestClose} disabled={busy}>取消</Button>
          <Button variant="primary" onClick={submit} disabled={busy || !title.trim()}>
            {busy && <Loader2 size={13} className="animate-spin" />}
            保存
          </Button>
        </>
      }
    >
      <div className="mb-3 flex gap-1 border-b border-line pb-0.5">
        {([
          { key: "basic", label: "基本信息", filled: true },
          { key: "class", label: "反应分类", filled: !!(rxnoClass || reactionType) },
          { key: "procedure", label: "操作与备注", filled: !!(procedure || note) },
          { key: "ord", label: "ORD 分区", filled: !!(setup || outcomes || workups) },
        ] as { key: Tab; label: string; filled: boolean }[]).map((t) => (
          <button
            key={t.key}
            type="button"
            data-testid={`reaction-tab-${t.key}`}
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
            <TextField label="标题 *" value={title} onChange={setTitle} autoFocus span={2} />
            <TextField label="编号" value={code} onChange={setCode} placeholder="7-48" />
            <TextField label="产率 %" value={yieldPct} onChange={setYieldPct} type="number" />
            <SelectField
              label="所属反应库"
              value={coll}
              onChange={setColl}
              options={collOptions(collections)}
              span={2}
            />
            <TextField label="条件" value={conditions} onChange={setConditions} span={2}
                       placeholder="NaH, THF, 0 ℃, 2 h" />
          </>
        )}

        {tab === "class" && (
          <>
            <div className="col-span-2 text-[11.5px] font-medium text-muted">
              RXNO 反应分类（Carey 12 大类）
            </div>
            <div>
              <div className="mb-1 text-[11.5px] text-muted">反应大类</div>
              <select
                data-testid="reaction-rxno-class"
                value={rxnoClass}
                onChange={(e) => setRxnoClass(e.target.value)}
                className="h-8 w-full rounded-md border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
              >
                <option value="">— 未分类 —</option>
                {RXNO_CLASSES.map(([name, id]) => (
                  <option key={name} value={name}>{name}{id ? ` (${id})` : ""}</option>
                ))}
              </select>
            </div>
            <TextField label="具体反应类型" value={reactionType} onChange={setReactionType}
                       placeholder="如 Suzuki 偶联 / 羟基胺化" />
          </>
        )}

        {tab === "procedure" && (
          <>
            <TextArea
              label="操作摘要"
              value={procedure}
              onChange={setProcedure}
              rows={6}
              hint="简要说明操作流程；详细步骤请记录在详情页的「操作记录」中"
            />
            <TextArea label="备注" value={note} onChange={setNote} rows={3} />
          </>
        )}

        {tab === "ord" && (
          <>
            <div className="col-span-2 text-[11.5px] font-medium text-muted">
              ORD 结构化分区（装置 / 后处理 / 结果）
            </div>
            <TextField label="装置与气氛 (setup)" value={setup} onChange={setSetup}
                       placeholder="氮气、100 mL 三口瓶、冰浴" />
            <TextField label="结果指标 (outcomes)" value={outcomes} onChange={setOutcomes}
                       placeholder="转化率 95% / dr 4:1 / ee 98%" />
            <TextArea label="后处理 (workups)" value={workups} onChange={setWorkups} rows={2}
                      placeholder="淬灭、萃取、洗涤、干燥、柱层析" />
          </>
        )}
        <ErrorLine err={err} />
      </div>
    </Dialog>
    {templateOpen && (
      <ReactionTemplateDialog
        onClose={() => setTemplateOpen(false)}
        onApplied={(id) => onSaved(id)}
      />
    )}
    </>
  );
}

// ---------------------------------------------------------------- 组成
