import { api } from "../../api";
import type { Collection, ReactionRecord } from "../../api";
import { Button, Dialog, SelectField, TextArea, TextField, useGuardedDialogClose } from "../../ui";
import ReactionTemplateDialog from "../ReactionTemplateDialog";
import { CopyPlus, Loader2 } from "lucide-react";
import { useRef, useState } from "react";
import { ErrorLine, collOptions, num, useSubmit } from "./Common";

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
  const newId = useRef<number | undefined>(undefined);
  const [templateOpen, setTemplateOpen] = useState(false);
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
  }));
  const dirty =
    title !== initial.title || code !== initial.code || coll !== initial.coll ||
    conditions !== initial.conditions || yieldPct !== initial.yieldPct ||
    procedure !== initial.procedure || note !== initial.note;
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
      <div className="grid grid-cols-2 gap-3">
        <TextField label="标题 *" value={title} onChange={setTitle} autoFocus span={2} />
        <TextField label="编号" value={code} onChange={setCode} placeholder="7-48" />
        <TextField label="产率 %" value={yieldPct} onChange={setYieldPct} type="number" />
        <SelectField
          label="归属集合"
          value={coll}
          onChange={setColl}
          options={collOptions(collections)}
          span={2}
        />
        <TextField label="条件" value={conditions} onChange={setConditions} span={2} placeholder="NaH, THF, 0 ℃, 2 h" />
        <TextArea
          label="操作摘要"
          value={procedure}
          onChange={setProcedure}
          rows={5}
          hint="简要说明操作流程；详细步骤请记录在详情页的「操作记录」中"
        />
        <TextArea label="备注" value={note} onChange={setNote} rows={3} />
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
