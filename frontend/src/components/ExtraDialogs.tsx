import { RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";
import type { VersionItem } from "../api";
import { api } from "../api";
import { formatTimestamp } from "../timeutil";
import { Button, Dialog } from "../ui";

/** 版本快照类型标签：旧快照 kind=save/finalize，后端恢复前还会自动留一份 before_restore。 */
function versionKindLabel(kind: string): string {
  if (kind === "finalize") return "定稿快照";
  if (kind === "before_restore") return "恢复前自动快照";
  if (kind === "save") return "改动前快照";
  return kind || "快照";
}

export function VersionsDialog({
  kind,
  id,
  title,
  onClose,
  onRestored,
}: {
  kind: "sample" | "reaction";
  id: number;
  title: string;
  onClose: () => void;
  onRestored: () => void;
}) {
  const [items, setItems] = useState<VersionItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api
      .versions(kind, id)
      .then((d) => setItems(d.items))
      .catch((e: unknown) => setErr(e instanceof Error ? e.message : String(e)));
  }, [kind, id]);

  const restore = async (which: string) => {
    if (!window.confirm("用这份快照覆盖当前内容？当前改动会丢失。")) return;
    setBusy(true);
    try {
      await api.restoreVersion(kind, id, which);
      onRestored();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog title="版本历史" subtitle={title} onClose={onClose} width="600px">
      {items.length === 0 ? (
        <div className="text-[12px] text-faint">
          还没有快照。每次保存修改会留一份「改动前快照」，定稿时留一份「定稿快照」，
          恢复前自动留一份「恢复前自动快照」。
        </div>
      ) : (
        <div className="space-y-2">
          {items.map((v) => (
            <div key={`${v.kind}-${v.created}`} className="rounded-lg border border-line px-3 py-2.5">
              <div className="flex items-center gap-2">
                <span className="rounded bg-canvas px-1.5 py-0.5 text-[10.5px] text-muted">
                  {versionKindLabel(v.kind)}
                </span>
                <span className="text-[11.5px] text-faint">{formatTimestamp(v.created)}</span>
                {v.kind === "before_restore" ? (
                  <span
                    className="ml-auto rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-700 ring-1 ring-amber-200"
                    title="恢复前自动保存的当前状态快照，仅作只读展示（防止误恢复循环）"
                  >
                    只读
                  </span>
                ) : (
                  <Button onClick={() => void restore(v.kind)} disabled={busy} variant="default">
                    <RotateCcw size={11} />
                    恢复
                  </Button>
                )}
              </div>
              <div className="mt-1.5 text-[11.5px] leading-5 text-muted">
                字段 {Object.keys(v.fields || {}).length} 个 · 笔记 {v.n_blocks} 块 · 绘制{" "}
                {v.n_drawings} 张
                {v.n_components ? ` · 组分 ${v.n_components} 个` : ""}
                {v.n_attachments != null ? ` · 附件 ${v.n_attachments} 个` : ""}
              </div>
            </div>
          ))}
        </div>
      )}
      {err && <div className="mt-2 text-[11.5px] text-red-600">{err}</div>}
    </Dialog>
  );
}
