import { smilesUrl } from "../../api";
import type { Block } from "../../api";
import { blockCreatedText } from "../../timeutil";
import { MarkdownLite } from "./MarkdownLite";
import { Card } from "./Primitives";
import { Check, Pencil, Plus, X } from "lucide-react";

export function BlocksSection({
  items,
  locked,
  title = "备注",
  onAdd,
  onEdit,
  onDelete,
}: {
  items: Block[];
  locked: boolean;
  title?: string;
  onAdd: () => void;
  onEdit: (b: Block) => void;
  onDelete: (bid: number) => void;
}) {
  const shown = items.filter((b) => {
    const c = b.content ?? {};
    if (b.kind === "text") return (c.md ?? "").trim() !== "";
    if (b.kind === "chem") return Boolean(c.smiles);
    if (b.kind === "table") return (c.cols?.length ?? 0) > 0;
    if (b.kind === "calc") return Boolean(c.expr);
    return true;
  });

  return (
    <Card
      title={title}
      extra={shown.length ? `${shown.length} 块` : undefined}
      className="mt-4"
      actions={
        !locked ? (
          <button
            onClick={onAdd}
            className="ml-1 flex items-center gap-0.5 rounded px-1 py-0.5 text-[11px] text-accent hover:bg-accent-soft"
          >
            <Plus size={12} />
            记一笔
          </button>
        ) : null
      }
    >
      {shown.length === 0 ? (
        <div className="text-[12px] text-faint">还没有笔记。点右上「记一笔」加一条。</div>
      ) : (
        <div className="space-y-3">
          {shown.map((b, i) => (
            <div key={b.id} className="group relative">
              {!locked && (
                <span className="absolute -right-1 -top-1 flex gap-1 opacity-0 transition-opacity group-hover:opacity-100">
                  <button
                    onClick={() => onEdit(b)}
                    className="rounded border border-line bg-surface p-1 text-faint hover:text-ink"
                    title="编辑"
                  >
                    <Pencil size={10} />
                  </button>
                  <button
                    onClick={() => onDelete(b.id)}
                    className="rounded border border-line bg-surface p-1 text-faint hover:text-red-600"
                    title="删除"
                  >
                    <X size={10} />
                  </button>
                </span>
              )}
              <BlockView block={b} index={i} />
              {(() => {
                const t = blockCreatedText(b.created);
                return t ? (
                  <div className="mt-1.5 pr-0.5 text-right text-[10px] text-[#9aa4b0]">
                    {t}
                  </div>
                ) : null;
              })()}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

export function BlockView({ block, index }: { block: Block; index: number }) {
  const c = block.content;
  if (block.kind === "step") {
    return (
      <div className="flex gap-3">
        <div
          className={
            "mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-[10px] tabular-nums " +
            (c.done ? "border-accent-line bg-accent-soft text-accent" : "border-line text-faint")
          }
        >
          {c.done ? <Check size={11} /> : index + 1}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline gap-2">
            <span className="text-[12.5px] font-medium">{c.title || "未命名步骤"}</span>
            {c.time && <span className="text-[10.5px] text-faint">{c.time}</span>}
          </div>
          {c.body && (
            <p className="mt-0.5 whitespace-pre-wrap text-[12px] leading-5 text-ink/80">{c.body}</p>
          )}
        </div>
      </div>
    );
  }
  if (block.kind === "chem") {
    return (
      <figure className="rounded-lg border border-line bg-white p-2">
        <img
          src={smilesUrl(c.smiles ?? "", 420, 240)}
          alt={c.caption ?? "结构"}
          className="mx-auto h-[130px] object-contain"
        />
        {c.caption && (
          <figcaption className="mt-1 text-center text-[10.5px] text-faint">{c.caption}</figcaption>
        )}
      </figure>
    );
  }
  if (block.kind === "table") {
    return (
      <div className="overflow-x-auto rounded-lg border border-line">
        <table className="w-full text-[11.5px]">
          <thead className="bg-canvas">
            <tr>
              {(c.cols ?? []).map((h, i) => (
                <th key={i} className="px-2.5 py-1.5 text-left font-medium text-muted">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(c.rows ?? []).map((row, ri) => (
              <tr key={ri} className="border-t border-line/60">
                {row.map((cell, ci) => (
                  <td key={ci} className="px-2.5 py-1.5 tabular-nums text-ink/90">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  if (block.kind === "calc") {
    return (
      <div className="rounded-lg bg-canvas px-3 py-2">
        <code className="block whitespace-pre-wrap font-mono text-[11.5px] leading-5 text-ink/90">
          {c.expr}
        </code>
        {c.note && <div className="mt-0.5 text-[10.5px] text-faint">{c.note}</div>}
      </div>
    );
  }
  return <MarkdownLite text={c.md ?? ""} />;
}
