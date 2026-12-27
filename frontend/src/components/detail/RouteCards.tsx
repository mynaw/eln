import { reactionRoute, sameReaction, searchReactions } from "../../api";
import type { RouteEdge } from "../../api";
import { Button } from "../../ui";
import { Card } from "./Primitives";
import { useEffect, useState } from "react";

export function RouteCard({ rid }: { rid: number }) {
  const [data, setData] = useState<{
    node: { code: string; title: string } | null;
    upstream: RouteEdge[]; downstream: RouteEdge[];
  } | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    setData(null);
    setFailed(false);
    reactionRoute(rid)
      .then((r) => { if (alive && r.ok) setData(r); })
      .catch(() => { if (alive) setFailed(true); });
    return () => { alive = false; };
  }, [rid]);

  const goto = (id: number) => { window.location.hash = `#/reaction/${id}`; };
  const chip = (e: RouteEdge, dir: "up" | "down") => (
    <button
      key={`${dir}-${e.from}-${e.to}`}
      onClick={() => goto(dir === "up" ? e.from : e.to)}
      className="rounded border border-line bg-canvas px-2 py-1 text-[11px] text-ink hover:border-accent-line hover:text-accent"
      title={`点击查看 ${dir === "up" ? e.from_code : e.to_code}`}
    >
      {dir === "up" ? e.from_code : e.to_code}
    </button>
  );

  // 没反应式 / 没有连接时不显示，避免空卡片干扰
  if (failed) return null;
  if (!data) return null;
  if (!data.node) return null;
  if (!data.upstream.length && !data.downstream.length) return null;

  return (
    <Card title="合成路线" className="mt-4">
      <div className="space-y-2 text-[12px]">
        {data.upstream.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="w-14 shrink-0 text-faint">上一步</span>
            {data.upstream.map((e) => chip(e, "up"))}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <span className="w-14 shrink-0 text-faint">当前</span>
          <span className="rounded bg-accent-soft px-2 py-1 text-[11px] text-accent">
            {data.node.code || `#${rid}`}
          </span>
        </div>
        {data.downstream.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="w-14 shrink-0 text-faint">下一步</span>
            {data.downstream.map((e) => chip(e, "down"))}
          </div>
        )}
      </div>
    </Card>
  );
}

/** 相同反应实验（Phoenix Experiment Context）：按产率排序 + 反应级子结构搜索 */
export function SameReactionCard({ rid }: { rid: number }) {
  const [same, setSame] = useState<{
    experiments: { id: number; code: string; title: string; yield_pct: number | null }[];
  } | null>(null);
  const [smarts, setSmarts] = useState("");
  const [hits, setHits] = useState<{ id: number; code: string; where: string[] }[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setSame(null); setHits(null); setErr(null);
    sameReaction(rid)
      .then((r) => { if (alive) setSame(r); })
      .catch(() => { if (alive) setSame(null); });
    return () => { alive = false; };
  }, [rid]);

  const doSearch = async () => {
    if (!smarts.trim()) return;
    setBusy(true); setErr(null);
    try {
      const r = await searchReactions(smarts.trim());
      setHits(r.hits);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const goto = (id: number) => { window.location.hash = `#/reaction/${id}`; };
  // 只有一条实验时不显示卡片（没有对比价值），但仍允许从这里做子结构搜索
  const many = (same?.experiments.length ?? 0) > 1;

  return (
    <Card title="相同反应实验" className="mt-4">
      {many ? (
        <div className="space-y-1.5">
          {same!.experiments.map((e) => (
            <button
              key={e.id}
              onClick={() => goto(e.id)}
              className="flex w-full items-center gap-2 rounded border border-line bg-canvas px-2 py-1.5 text-left text-[11.5px] hover:border-accent-line"
            >
              <span className="text-accent">{e.code || `#${e.id}`}</span>
              <span className="min-w-0 flex-1 truncate text-muted">{e.title}</span>
              <span className={e.yield_pct != null ? "text-ink" : "text-faint"}>
                {e.yield_pct != null ? `${e.yield_pct.toFixed(1)} %` : "—"}
              </span>
            </button>
          ))}
        </div>
      ) : (
        <p className="text-[12px] text-faint">库里还没有其它相同反应式的实验。</p>
      )}

      <div className="mt-3 border-t border-line pt-3">
        <label className="mb-1 block text-[11px] text-muted">反应子结构搜索（SMARTS）</label>
        <div className="flex gap-2">
          <input
            value={smarts}
            onChange={(e) => setSmarts(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") void doSearch(); }}
            placeholder="如 [nH]c(=O)[nH]c(=O)"
            className="h-8 min-w-0 flex-1 rounded border border-line bg-surface px-2 font-mono text-[11px] outline-none focus:border-accent-line"
          />
          <Button onClick={() => void doSearch()} disabled={busy || !smarts.trim()}>
            {busy ? "搜索中…" : "搜索"}
          </Button>
        </div>
        {err && <p className="mt-1 text-[11px] text-red-600">{err}</p>}
        {hits && (
          <div className="mt-2 space-y-1">
            <div className="text-[11px] text-faint">命中 {hits.length} 个反应</div>
            {hits.map((h) => (
              <button
                key={h.id}
                onClick={() => goto(h.id)}
                className="flex w-full items-center gap-2 rounded px-2 py-1 text-left text-[11.5px] hover:bg-canvas"
              >
                <span className="text-accent">{h.code}</span>
                <span className="text-faint">{h.where.join(" / ")}</span>
              </button>
            ))}
          </div>
        )}
      </div>
    </Card>
  );
}
