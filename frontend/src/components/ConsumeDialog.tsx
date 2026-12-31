import { useState } from "react";
import { inventoryConsume } from "../api";
import { Button, Dialog } from "../ui";

export default function ConsumeDialog({
  sample,
  onClose,
  onChanged,
}: {
  sample: { id: number; name: string; amount?: number | null; unit?: string | null };
  onClose: () => void;
  onChanged: () => void;
}) {
  const [amount, setAmount] = useState("");
  const [unit, setUnit] = useState(sample.unit || "g");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const submit = async () => {
    const v = Number(amount);
    if (!Number.isFinite(v) || v <= 0) { setErr("请输入正数消耗量"); return; }
    setBusy(true); setErr(null);
    try {
      const r = await inventoryConsume({
        sample_id: sample.id, amount: v, unit, note: note.trim() || undefined,
      });
      setDone(r.deducted != null
        ? `已扣减 ${r.deducted} ${unit}，剩余 ${r.remaining}`
        : `已登记消耗流水${r.reason ? `（${r.reason}）` : ""}`);
      onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "登记失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog title="登记库存消耗" subtitle={sample.name} onClose={onClose} width="420px"
      footer={<><Button onClick={onClose}>关闭</Button>
        {!done && <Button variant="primary" disabled={busy} onClick={() => void submit()}>确认消耗</Button>}
      </>}>
      <div className="space-y-3 text-[12.5px]">
        <div className="text-[11.5px] text-faint">当前存量：{sample.amount ?? "—"} {sample.unit ?? "g"}</div>
        <div className="flex gap-2">
          <label className="flex-1">
            <span className="mb-1 block text-[11px] text-muted">本次用量</span>
            <input data-testid="consume-amount" type="number" step="any" value={amount}
              onChange={(e) => setAmount(e.target.value)}
              placeholder="如 1.5"
              className="h-9 w-full rounded border border-line bg-surface px-2 outline-none focus:border-accent-line" />
          </label>
          <label className="w-24">
            <span className="mb-1 block text-[11px] text-muted">单位</span>
            <input value={unit} onChange={(e) => setUnit(e.target.value)}
              className="h-9 w-full rounded border border-line bg-surface px-2 outline-none focus:border-accent-line" />
          </label>
        </div>
        <label className="block">
          <span className="mb-1 block text-[11px] text-muted">用途 / 备注</span>
          <input value={note} onChange={(e) => setNote(e.target.value)}
            placeholder="如 反应用料 / 配制溶液"
            className="h-9 w-full rounded border border-line bg-surface px-2 outline-none focus:border-accent-line" />
        </label>
        <p className="text-[10.5px] text-faint">
          同维度（质量↔质量、体积↔体积）会自动扣减存量；跨维度或未设存量时只留消耗流水，不改动存量。
        </p>
        {err && <div className="rounded border border-red-200 bg-red-50 px-2 py-1 text-red-700">{err}</div>}
        {done && <div className="rounded border border-emerald-200 bg-emerald-50 px-2 py-1 text-emerald-700">{done}</div>}
      </div>
    </Dialog>
  );
}
