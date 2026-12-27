import { api } from "../../api";
import type { Block } from "../../api";
import { Button, Dialog, SelectField, TextArea, TextField, useGuardedDialogClose } from "../../ui";
import { Loader2 } from "lucide-react";
import { useState } from "react";
import { ErrorLine, useSubmit } from "./Common";

export function BlockDialog({
  ownerType,
  ownerId,
  block,
  onClose,
  onSaved,
}: {
  ownerType: "sample" | "reaction";
  ownerId: number;
  block?: Block;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [kind, setKind] = useState(block?.kind ?? "text");
  const c = block?.content ?? {};
  const [md, setMd] = useState(c.md ?? "");
  const [title, setTitle] = useState(c.title ?? "");
  const [time, setTime] = useState(c.time ?? "");
  const [body, setBody] = useState(c.body ?? "");
  const [done, setDone] = useState(c.done ? "1" : "0");
  const [smiles, setSmiles] = useState(c.smiles ?? "");
  const [caption, setCaption] = useState(c.caption ?? "");
  const [cols, setCols] = useState((c.cols ?? []).join(", "));
  const [rows, setRows] = useState((c.rows ?? []).map((r) => r.join(" | ")).join("\n"));
  const [expr, setExpr] = useState(c.expr ?? "");
  const [note, setNote] = useState(c.note ?? "");
  const { busy, err, run } = useSubmit(onSaved);

  // 打开弹窗时的初始快照：任一字段（含类型切换）不同即视为有未保存修改
  const [initial] = useState(() => ({
    kind: block?.kind ?? "text",
    md: c.md ?? "",
    title: c.title ?? "",
    time: c.time ?? "",
    body: c.body ?? "",
    done: c.done ? "1" : "0",
    smiles: c.smiles ?? "",
    caption: c.caption ?? "",
    cols: (c.cols ?? []).join(", "),
    rows: (c.rows ?? []).map((r) => r.join(" | ")).join("\n"),
    expr: c.expr ?? "",
    note: c.note ?? "",
  }));
  const dirty =
    kind !== initial.kind || md !== initial.md || title !== initial.title ||
    time !== initial.time || body !== initial.body || done !== initial.done ||
    smiles !== initial.smiles || caption !== initial.caption || cols !== initial.cols ||
    rows !== initial.rows || expr !== initial.expr || note !== initial.note;
  const requestClose = useGuardedDialogClose({ dirty, busy, onClose });

  const build = (): Record<string, unknown> => {
    if (kind === "step") return { title, time, body, done: done === "1" };
    if (kind === "chem") return { smiles, caption };
    if (kind === "table")
      return {
        cols: cols.split(",").map((s) => s.trim()).filter(Boolean),
        rows: rows
          .split("\n")
          .filter((l) => l.trim())
          .map((l) => l.split("|").map((s) => s.trim())),
      };
    if (kind === "calc") return { expr, note };
    return { md };
  };

  const submit = () =>
    run(async () => {
      const content = build();
      if (block) await api.patchBlock(block.id, { kind, content });
      else await api.addBlock({ owner_type: ownerType, owner_id: ownerId, kind, content });
    });

  return (
    <Dialog
      title={block ? "编辑笔记块" : "添加笔记块"}
      onClose={requestClose}
      dirty={dirty}
      busy={busy}
      width="620px"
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
          label="类型"
          value={kind}
          onChange={setKind}
          options={[
            { value: "text", label: "文本" },
            { value: "step", label: "步骤" },
            // 【临时隐藏 2026-12-08】需要时取消下面两行的注释即可恢复
            // { value: "chem", label: "结构" },
            { value: "table", label: "表格" },
            // { value: "calc", label: "计算" },
          ]}
        />
        <div />
        {kind === "text" && (
          <TextArea label="内容（支持 ## 标题、- 列表、**加粗**）" value={md} onChange={setMd} rows={8} />
        )}
        {kind === "step" && (
          <>
            <TextField label="步骤标题" value={title} onChange={setTitle} />
            <TextField label="耗时" value={time} onChange={setTime} placeholder="10 min" />
            <TextArea label="步骤内容" value={body} onChange={setBody} rows={4} />
            <SelectField
              label="状态"
              value={done}
              onChange={setDone}
              options={[
                { value: "0", label: "未完成" },
                { value: "1", label: "已完成" },
              ]}
            />
          </>
        )}
        {kind === "chem" && (
          <>
            <TextArea label="SMILES" value={smiles} onChange={setSmiles} rows={3} mono />
            <TextField label="说明" value={caption} onChange={setCaption} span={2} />
          </>
        )}
        {kind === "table" && (
          <>
            <TextField label="列（逗号分隔）" value={cols} onChange={setCols} span={2} />
            <TextArea
              label="行（每行一条，用 | 分隔）"
              value={rows}
              onChange={setRows}
              rows={6}
              mono
              hint="例：0 min | 3 | 0"
            />
          </>
        )}
        {kind === "calc" && (
          <>
            <TextArea label="表达式" value={expr} onChange={setExpr} rows={3} mono />
            <TextField label="说明" value={note} onChange={setNote} span={2} />
          </>
        )}
        <ErrorLine err={err} />
      </div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- Ketcher
