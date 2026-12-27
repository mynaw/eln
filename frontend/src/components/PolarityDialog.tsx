import { ArrowRight, Loader2 } from "lucide-react";
import { useState } from "react";
import { comparePolarity, predictRf, RF_SOLVENTS, type PolarityResult } from "../api";
import { Button, Dialog } from "../ui";

/** 极性变化对话框：复用 22_ELN 的极性模块，对比两个结构的 logP/TPSA/HBD/HBA。 */
export default function PolarityDialog({
  initialBefore = "",
  initialAfter = "",
  onClose,
}: {
  initialBefore?: string;
  initialAfter?: string;
  onClose: () => void;
}) {
  const [before, setBefore] = useState(initialBefore);
  const [after, setAfter] = useState(initialAfter);
  const [result, setResult] = useState<PolarityResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [solventA, setSolventA] = useState("DCM");
  const [solventB, setSolventB] = useState("MeOH");
  const [percentA, setPercentA] = useState(10);
  const [rf, setRf] = useState<{ a: number | null; b: number | null } | null>(null);
  const [rfBusy, setRfBusy] = useState(false);
  const [rfErr, setRfErr] = useState<string | null>(null);

  const runRf = async () => {
    setRfBusy(true); setRfErr(null); setRf(null);
    try {
      const body = { solvent_a: solventA, solvent_b: solventB, percent_a: percentA };
      const ra = before.trim() ? await predictRf({ ...body, smiles: before.trim() }) : null;
      const rb = after.trim() ? await predictRf({ ...body, smiles: after.trim() }) : null;
      setRf({ a: ra ? ra.rf : null, b: rb ? rb.rf : null });
    } catch (e) {
      setRfErr(e instanceof Error ? e.message : String(e));
    } finally {
      setRfBusy(false);
    }
  };

  const run = async () => {
    if (!before.trim() || !after.trim()) {
      setErr("两个 SMILES 都要填");
      return;
    }
    setBusy(true); setErr(null); setResult(null);
    try {
      setResult(await comparePolarity(before.trim(), after.trim()));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      title="极性变化"
      subtitle="对比两个结构的极性描述符与官能团变化（复用 22_ELN 口径）"
      onClose={onClose}
      width="720px"
      footer={<Button onClick={onClose}>关闭</Button>}
    >
      <div className="space-y-4 text-[12.5px]">
        <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2">
          <label>
            <span className="mb-1 block text-[11px] text-muted">反应前 SMILES</span>
            <input
              value={before}
              onChange={(e) => setBefore(e.target.value)}
              placeholder="如 O=C1NC=CC(=O)N1"
              className="h-9 w-full rounded border border-line bg-surface px-2 font-mono text-[11px] outline-none focus:border-accent-line"
            />
          </label>
          <ArrowRight size={16} className="mt-4 text-faint" />
          <label>
            <span className="mb-1 block text-[11px] text-muted">反应后 SMILES</span>
            <input
              value={after}
              onChange={(e) => setAfter(e.target.value)}
              placeholder="反应产物的 SMILES"
              className="h-9 w-full rounded border border-line bg-surface px-2 font-mono text-[11px] outline-none focus:border-accent-line"
            />
          </label>
        </div>
        <Button onClick={() => void run()} disabled={busy}>
          {busy ? <Loader2 size={12} className="animate-spin" /> : null}
          {busy ? "计算中…" : "对比"}
        </Button>
        {err && <p className="text-[11.5px] text-red-600">{err}</p>}

        {result && (
          <div className="space-y-3">
            <div className="rounded-md border border-accent-line bg-accent-soft px-3 py-2 text-[12px] text-accent">
              结论：{result.verdict}（评分 {result.score}）
            </div>
            {result.ionizable && (
              <p className="text-[11px] text-amber-700">
                检测到可电离基团：缓冲液里应以 logD(pH) 为准，logP 只适用于中性分子。
              </p>
            )}
            <table className="w-full border-collapse text-[11.5px]">
              <thead>
                <tr className="border-b border-line text-left text-faint">
                  <th className="py-1">描述符</th><th>反应前</th><th>反应后</th><th>Δ</th>
                </tr>
              </thead>
              <tbody>
                {([
                  ["logP", "logp"], ["TPSA (Å²)", "tpsa"],
                  ["HBD", "hbd"], ["HBA", "hba"],
                ] as const).map(([label, key]) => (
                  <tr key={key} className="border-b border-line/50">
                    <td className="py-1">{label}</td>
                    <td>{result.a[key]}</td>
                    <td>{result.b[key]}</td>
                    <td className={result.delta[key] > 0 ? "text-red-600" : "text-emerald-700"}>
                      {result.delta[key] > 0 ? "+" : ""}{result.delta[key]}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            {result.groups.length > 0 && (
              <div>
                <div className="mb-1 text-[11px] text-muted">官能团变化</div>
                <div className="flex flex-wrap gap-1.5">
                  {result.groups.map((g) => (
                    <span key={g.name} className="rounded border border-line px-1.5 py-0.5 text-[11px]">
                      {g.name} {g.before}→{g.after}
                      <span className={g.delta > 0 ? "ml-1 text-red-600" : "ml-1 text-emerald-700"}>
                        {g.delta > 0 ? "+" : ""}{g.delta}
                      </span>
                    </span>
                  ))}
                </div>
              </div>
            )}

            {result.lines.length > 0 && (
              <div className="rounded-md bg-canvas p-2.5 text-[11.5px] leading-5 text-ink/80">
                {result.lines.map((line, i) => <div key={i}>{line}</div>)}
              </div>
            )}
          </div>
        )}

        <div className="border-t border-line pt-3">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-[12px] font-medium">TLC Rf 预测</span>
            <span className="text-[10px] text-faint">rfpred · 趋势参考，非实测值</span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select value={solventA} onChange={(e) => setSolventA(e.target.value)}
              className="h-8 rounded border border-line bg-surface px-1.5 text-[11px] outline-none">
              {RF_SOLVENTS.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
            <span className="text-[11px] text-faint">/</span>
            <select value={solventB} onChange={(e) => setSolventB(e.target.value)}
              className="h-8 rounded border border-line bg-surface px-1.5 text-[11px] outline-none">
              {RF_SOLVENTS.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
            <label className="flex items-center gap-1 text-[11px] text-muted">
              A 占
              <input type="number" min={0} max={100} value={percentA}
                onChange={(e) => setPercentA(Math.max(0, Math.min(100, Number(e.target.value))))}
                className="h-8 w-14 rounded border border-line bg-surface px-1 text-[11px] outline-none" />%
            </label>
            <Button onClick={() => void runRf()} disabled={rfBusy || (!before.trim() && !after.trim())}>
              {rfBusy ? <Loader2 size={12} className="animate-spin" /> : null}
              {rfBusy ? "预测中…" : "预测 Rf"}
            </Button>
          </div>
          {rfErr && <p className="mt-1 text-[11px] text-red-600">{rfErr}（rfpred 环境未装时会提示）</p>}
          {rf && (
            <div className="mt-2 flex gap-4 text-[12px]">
              {rf.a != null && <span>反应前 Rf ≈ <strong className="text-accent">{rf.a.toFixed(2)}</strong></span>}
              {rf.b != null && <span>反应后 Rf ≈ <strong className="text-accent">{rf.b.toFixed(2)}</strong></span>}
            </div>
          )}
        </div>
      </div>
    </Dialog>
  );
}
