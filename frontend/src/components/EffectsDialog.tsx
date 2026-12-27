import { Loader2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { EffectGroup, EffectsInfo } from "../api";
import { api, effectsSvgUrl } from "../api";
import { Dialog } from "../ui";

const MODES = [
  { key: "inductive", label: "诱导（σ）" },
  { key: "conjugated", label: "共轭（π）" },
  { key: "both", label: "叠加" },
] as const;

export default function EffectsDialog({
  sid,
  name,
  onClose,
}: {
  sid: number;
  name: string;
  onClose: () => void;
}) {
  const [info, setInfo] = useState<EffectsInfo | null>(null);
  const [mode, setMode] = useState<"inductive" | "conjugated" | "both">("inductive");
  const [picked, setPicked] = useState<EffectGroup | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api
      .effects(sid)
      .then(setInfo)
      .catch((e: unknown) => setErr(e instanceof Error ? e.message : String(e)));
  }, [sid]);

  const src = useMemo(
    () => effectsSvgUrl(sid, mode, picked?.atoms ?? null),
    [sid, mode, picked],
  );

  return (
    <Dialog
      title="电子效应"
      subtitle={name}
      onClose={onClose}
      width="880px"
      footer={
        <button onClick={onClose} className="text-[12px] text-muted hover:text-ink">
          关闭
        </button>
      }
    >
      <div className="flex items-center gap-1 rounded-lg bg-canvas p-0.5">
        {MODES.map((m) => (
          <button
            key={m.key}
            onClick={() => setMode(m.key)}
            className={
              "flex-1 rounded-[6px] px-2 py-1.5 text-[12px] transition-colors " +
              (mode === m.key
                ? "bg-surface font-medium text-ink shadow-[0_1px_2px_rgba(16,24,40,0.06)]"
                : "text-muted hover:text-ink")
            }
          >
            {m.label}
          </button>
        ))}
      </div>

      <div className="mt-3 flex h-[360px] items-center justify-center rounded-lg border border-line bg-white">
        <img src={src} alt="电子效应示意图" className="max-h-full max-w-full object-contain" />
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted">
        <span className="flex items-center gap-1">
          <i className="h-2.5 w-2.5 rounded-full bg-[#d64545]" /> δ− 电子云密度高
        </span>
        <span className="flex items-center gap-1">
          <i className="h-2.5 w-2.5 rounded-full bg-[#2b6bd6]" /> δ+ 电子云密度低
        </span>
        <span className="flex items-center gap-1">
          <i className="h-2.5 w-2.5 rounded-sm bg-[#f59e0b]" /> 共轭 / 芳环
        </span>
        <span className="flex items-center gap-1">
          <i className="h-2.5 w-2.5 rounded-full bg-[#7a5cb8]" /> 选中的基团
        </span>
        <span className="ml-auto text-faint">颜色只表示方向与相对强弱，不是量化结果</span>
      </div>

      {err && <div className="mt-3 text-[11.5px] text-red-600">{err}</div>}

      {!info && !err && (
        <div className="mt-3 flex items-center gap-2 text-[12px] text-faint">
          <Loader2 size={13} className="animate-spin" /> 正在分析…
        </div>
      )}

      {info && !info.available && (
        <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11.5px] text-amber-800">
          基团结论不可用：{info.message || "引擎未就绪"}。着色仍可参考。
        </div>
      )}

      {info && info.available && (
        <div className="mt-3">
          <div className="mb-1 flex items-center gap-2">
            <span className="text-[12px] font-medium text-ink">取代基结论</span>
            <span className="text-[10.5px] text-faint">
              σp 是取代基连在苯环上、以 H 为零点的相对值；点一条可在图上圈出
            </span>
          </div>
          {info.groups.length === 0 ? (
            <div className="rounded-lg border border-line px-3 py-2 text-[11.5px] text-muted">
              基团表里没有匹配到这个结构的取代基（表只认精确命中，不推断）。着色仍然有效。
            </div>
          ) : (
            <div className="space-y-1.5">
              {info.groups.map((g) => (
                <button
                  key={`${g.name}-${g.atoms.join("-")}`}
                  onClick={() => setPicked(picked?.name === g.name ? null : g)}
                  className={
                    "block w-full rounded-lg border px-3 py-2 text-left transition-colors " +
                    (picked?.name === g.name
                      ? "border-accent-line bg-accent-soft/60"
                      : "border-line hover:border-accent-line hover:bg-canvas/60")
                  }
                >
                  <div className="flex items-baseline gap-2">
                    <span className="text-[12.5px] font-medium">{g.name}</span>
                    <span className="font-mono text-[10.5px] text-faint">{g.fragment}</span>
                    <span className="ml-auto text-[11px] text-muted">
                      {g.sp != null ? `σp ${g.sp > 0 ? "+" : ""}${g.sp.toFixed(2)}` : "σp —"}
                      {g.sm != null ? ` · σm ${g.sm > 0 ? "+" : ""}${g.sm.toFixed(2)}` : ""}
                    </span>
                  </div>
                  <div className="mt-0.5 text-[11.5px] text-muted">
                    {g.ind}
                    {g.mes ? ` · ${g.mes}` : ""}
                    {g.cls ? ` · 总体${g.cls}` : ""}
                    {g.aromatic ? ` · ${g.aromatic}` : ""}
                  </div>
                  {picked?.name === g.name && (
                    <div className="mt-1.5 border-t border-line/70 pt-1.5 text-[11.5px] leading-5 text-ink/80">
                      {g.dominant && <div>主导：{g.dominant}</div>}
                      {g.note && <div>说明：{g.note}</div>}
                    </div>
                  )}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </Dialog>
  );
}
