import { api } from "../../api";
import type { Collection } from "../../api";
import { Button, Dialog, TextField, useGuardedDialogClose } from "../../ui";
import { useState } from "react";
import { useSubmit } from "./Common";

export function CollectionDialog({
  mode,
  target,
  // [子库功能已注释 2026-12-30] parentId,
  kind = "reaction",
  onClose,
  onSaved,
}: {
  mode: "create" | "rename";
  target?: Collection;
  parentId?: number | null;
  kind?: "sample" | "reaction";
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(target?.name ?? "");
  const { busy, err, run } = useSubmit(onSaved);
  const dirty = name !== (target?.name ?? "");
  const effectiveKind = (mode === "rename" ? target?.kind : kind) ?? "reaction";
  const requestClose = useGuardedDialogClose({ dirty, busy, onClose });
  const submit = () =>
    run(async () => {
      if (mode === "create") await api.createCollection({
        name: name.trim(),
        // [子库功能已注释 2026-12-30] 原：parent_id: parentId ?? null,
        kind: target?.kind ?? kind,
      });
      else if (target) {
        if (target.is_default) throw new Error("默认库不能改名");
        await api.patchCollection(target.id, { name: name.trim() });
      }
    });

  return (
    <Dialog
      title={mode === "create" ? (effectiveKind === "sample" ? "新建药剂库" : "新建反应库")
        : (effectiveKind === "sample" ? "重命名药剂库" : "重命名反应库")}
      onClose={requestClose}
      dirty={dirty}
      busy={busy}
      width="400px"
      footer={
        <>
          <Button onClick={requestClose} disabled={busy}>取消</Button>
          <Button variant="primary" onClick={submit} disabled={busy || !name.trim()}>
            保存
          </Button>
        </>
      }
    >
      <TextField label={effectiveKind === "sample" ? "药剂库名" : "反应库名"} value={name} onChange={setName} autoFocus />
      {err && <div className="mt-2 text-[11.5px] text-red-600">{err}</div>}
    </Dialog>
  );
}

// ---------------------------------------------------------------- 笔记块
