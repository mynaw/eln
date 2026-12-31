import { useState } from "react";
import { ScanLine } from "lucide-react";
import { barcodeSolve } from "../api";
import { Dialog } from "../ui";

export default function ScanDialog({
  defaultKind,
  onClose,
  onPick,
}: {
  defaultKind: "sample" | "reaction";
  onClose: () => void;
  onPick: (kind: "sample" | "reaction", id: number) => void;
}) {
  const [code, setCode] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (!code.trim()) { setErr("请扫码或输入编号"); return; }
    setBusy(true); setErr(null);
    try {
      const r = await barcodeSolve(code.trim(), defaultKind);
      onPick(r.kind, r.id);
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "未识别");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog title="扫码定位" subtitle="扫码枪扫描二维码/条码，或输入 ELN2-S-<id> / ELN2-R-<id>"
      onClose={onClose} width="420px"
      footer={<><button type="button" onClick={onClose}
        className="rounded border border-line px-3 py-1.5 text-[12px]">取消</button>
        <button type="button" disabled={busy} onClick={() => void submit()}
          className="flex items-center gap-1 rounded bg-accent px-3 py-1.5 text-[12px] text-white">
          <ScanLine size={12} /> 定位
        </button>
      </>}>
      <div className="space-y-2 text-[12px]">
        <input data-testid="scan-input" autoFocus value={code}
          onChange={(e) => setCode(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") void submit(); }}
          placeholder="扫码或输入编号，回车直接定位"
          className="h-9 w-full rounded border border-line bg-surface px-2.5 font-mono outline-none focus:border-accent-line" />
        {err && <div className="rounded border border-red-200 bg-red-50 px-2 py-1 text-[11.5px] text-red-700">{err}</div>}
        <p className="text-[10.5px] text-faint">支持 ELN2:S:&lt;id&gt;、ELN2:R:&lt;id&gt;、ELN2-S-&lt;id&gt; 或纯数字编号。</p>
      </div>
    </Dialog>
  );
}
