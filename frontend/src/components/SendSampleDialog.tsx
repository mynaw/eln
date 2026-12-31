import { useState } from "react";
import { Send } from "lucide-react";
import { api } from "../api";
import type { Collection } from "../api";
import { Dialog } from "../ui";

export default function SendSampleDialog({
  sampleId,
  sampleName,
  currentCollectionId,
  libraries,
  onClose,
  onSent,
}: {
  sampleId: number;
  sampleName: string;
  currentCollectionId?: number | null;
  libraries: Collection[];
  onClose: () => void;
  onSent: (newId: number, targetName: string) => void;
}) {
  const options = libraries.filter((c) => c.id !== currentCollectionId);
  const [target, setTarget] = useState(options[0] ? String(options[0].id) : "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async () => {
    if (!target) { setErr("没有可选的目标药剂库"); return; }
    setBusy(true); setErr(null);
    try {
      const r = await api.sendSample(sampleId, Number(target));
      const name = libraries.find((c) => String(c.id) === target)?.name ?? `库#${target}`;
      onSent(r.id, name);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "发送失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog title="发送到药剂库" subtitle={`复制「${sampleName}」到其它药剂库，原库保留`}
      onClose={onClose} width="420px" busy={busy}
      footer={<>
        <button type="button" onClick={onClose}
          className="rounded border border-line px-3 py-1.5 text-[12px] hover:bg-canvas">取消</button>
        <button type="button" disabled={busy || !target} onClick={() => void submit()}
          className="flex items-center gap-1 rounded bg-accent px-3 py-1.5 text-[12px] text-white disabled:opacity-40">
          <Send size={12} /> 复制并发送
        </button>
      </>}>
      <div className="space-y-2 text-[12px]">
        <div className="text-[11.5px] text-muted">目标药剂库</div>
        {options.length === 0 ? (
          <div className="rounded border border-line bg-canvas px-2.5 py-2 text-faint">
            当前只有一个药剂库，请先新建另一个药剂库再发送。
          </div>
        ) : (
          <select data-testid="send-target-lib" value={target}
            onChange={(e) => setTarget(e.target.value)}
            className="h-9 w-full rounded border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line">
            {options.map((c) => (
              <option key={c.id} value={c.id}>{c.name}{c.is_default ? "（默认）" : ""}</option>
            ))}
          </select>
        )}
        <p className="text-[10.5px] leading-4 text-faint">
          将连同 2D 结构、绘图、笔记块与附件一起复制一份到目标库；新副本可独立编辑，原记录不变。
        </p>
        {err && <div className="rounded border border-red-200 bg-red-50 px-2 py-1 text-[11.5px] text-red-700">{err}</div>}
      </div>
    </Dialog>
  );
}
