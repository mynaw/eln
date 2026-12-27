import { api } from "../../api";
import type { Collection } from "../../api";
import { Button, Dialog, TextField, useGuardedDialogClose } from "../../ui";
import { useState } from "react";
import { useSubmit } from "./Common";

export function CollectionDialog({
  mode,
  target,
  parentId,
  onClose,
  onSaved,
}: {
  mode: "create" | "rename";
  target?: Collection;
  parentId?: number | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState(target?.name ?? "");
  const { busy, err, run } = useSubmit(onSaved);
  const dirty = name !== (target?.name ?? "");
  const requestClose = useGuardedDialogClose({ dirty, busy, onClose });
  const submit = () =>
    run(async () => {
      if (mode === "create") await api.createCollection({ name: name.trim(), parent_id: parentId ?? null });
      else if (target) await api.patchCollection(target.id, { name: name.trim() });
    });

  return (
    <Dialog
      title={mode === "create" ? "新建集合" : "重命名集合"}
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
      <TextField label="集合名" value={name} onChange={setName} autoFocus />
      {err && <div className="mt-2 text-[11.5px] text-red-600">{err}</div>}
    </Dialog>
  );
}

// ---------------------------------------------------------------- 笔记块
