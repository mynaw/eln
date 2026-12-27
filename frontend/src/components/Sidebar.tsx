import { CalendarDays, ChevronDown, ChevronRight, Inbox, Layers, Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import type { Collection } from "../api";

type Props = {
  items: Collection[];
  active: string;
  onSelect: (value: string) => void;
  orphan: { samples: number; reactions: number };
  totals: { samples: number; reactions: number };
  onCreate: () => void;
  onRename: (c: Collection) => void;
  onDelete: (c: Collection) => void;
  onCalendar: () => void;
};

export default function Sidebar({
  items,
  active,
  onSelect,
  orphan,
  totals,
  onCreate,
  onRename,
  onDelete,
  onCalendar,
}: Props) {
  const [expanded, setExpanded] = useState<Set<number>>(new Set());

  const childrenOf = useMemo(() => {
    const map = new Map<number | null, Collection[]>();
    for (const c of items) {
      const list = map.get(c.parent_id);
      if (list) list.push(c);
      else map.set(c.parent_id, [c]);
    }
    return map;
  }, [items]);

  useEffect(() => {
    if (items.length === 0) return;
    setExpanded((prev) => (prev.size > 0 ? prev : new Set(items.map((c) => c.id))));
  }, [items]);

  const toggle = (id: number) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const renderTree = (
    parent: number | null,
    depth: number,
    seen: Set<number> = new Set(),
  ): ReactNode[] => {
    const nodes = childrenOf.get(parent) ?? [];
    return nodes.flatMap((node) => {
      // 数据里若出现 parent_id 成环，这里必须兜住，否则递归到栈溢出整页白屏
      if (seen.has(node.id) || depth > 12) return [];
      const kids = childrenOf.get(node.id) ?? [];
      const open = expanded.has(node.id);
      const isActive = active === String(node.id);
      const row = (
        <div
          key={node.id}
          role="button"
          tabIndex={0}
          onClick={() => onSelect(String(node.id))}
          onKeyDown={(e) => {
            if (e.key === "Enter") onSelect(String(node.id));
          }}
          className={
            "group flex w-full cursor-pointer items-center gap-1.5 rounded-md py-[6px] pr-1.5 text-left text-[12.5px] transition-colors " +
            (isActive ? "bg-accent-soft font-medium text-accent" : "text-ink hover:bg-canvas")
          }
          style={{ paddingLeft: 8 + depth * 14 }}
        >
          <span
            onClick={(e) => {
              e.stopPropagation();
              if (kids.length) toggle(node.id);
            }}
            className={
              "flex h-4 w-4 shrink-0 items-center justify-center " +
              (kids.length ? "text-faint hover:text-ink" : "text-transparent")
            }
          >
            {kids.length > 0 && (open ? <ChevronDown size={13} /> : <ChevronRight size={13} />)}
          </span>
          <Layers size={13} className={isActive ? "text-accent" : "text-faint"} strokeWidth={1.7} />
          <span className="truncate">{node.name}</span>
          <span
            className={
              "ml-auto shrink-0 pl-1 text-[10.5px] tabular-nums group-hover:hidden " +
              (isActive ? "text-accent/70" : "text-faint")
            }
          >
            {/* 药剂是全局库，不计入任何集合；集合只显示反应数 */}
            {node.reactions}
          </span>
          <span className="ml-auto hidden shrink-0 items-center gap-0.5 group-hover:flex">
            <button
              onClick={(e) => {
                e.stopPropagation();
                onRename(node);
              }}
              className="rounded p-0.5 text-faint hover:bg-surface hover:text-ink"
              title="重命名"
            >
              <Pencil size={11} />
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation();
                onDelete(node);
              }}
              className="rounded p-0.5 text-faint hover:bg-surface hover:text-red-600"
              title="删除集合"
            >
              <Trash2 size={11} />
            </button>
          </span>
        </div>
      );
      return open && kids.length
        ? [row, ...renderTree(node.id, depth + 1, new Set(seen).add(node.id))]
        : [row];
    });
  };

  return (
    <aside className="flex w-[228px] shrink-0 flex-col border-r border-line bg-surface">
      <div className="flex items-center justify-between px-3 pb-1 pt-3.5">
        <div className="px-1 text-[11px] font-medium tracking-wide text-faint">集合</div>
        <button
          onClick={onCreate}
          className="rounded p-1 text-faint hover:bg-canvas hover:text-accent"
          title="新建集合"
        >
          <Plus size={13} />
        </button>
      </div>

      <nav className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        <button
          data-testid="sidebar-all"
          onClick={() => onSelect("all")}
          className={
            "flex w-full items-center gap-1.5 rounded-md px-2 py-[6px] text-left text-[12.5px] transition-colors " +
            (active === "all" ? "bg-accent-soft font-medium text-accent" : "text-ink hover:bg-canvas")
          }
        >
          <span className="flex h-4 w-4 items-center justify-center text-faint">
            <Inbox size={13} strokeWidth={1.7} />
          </span>
          <span>全部反应</span>
          <span
            className={
              "ml-auto pl-1 text-[10.5px] tabular-nums " +
              (active === "all" ? "text-accent/70" : "text-faint")
            }
          >
            {/* 药剂为全局库，只在列表「药剂」tab 计数，不并入集合树 */}
            {totals.reactions}
          </span>
        </button>

        <div className="mt-1 space-y-px">{renderTree(null, 0)}</div>

        {orphan.reactions > 0 && (
          <button
            data-testid="sidebar-unclassified"
            onClick={() => onSelect("orphan")}
            className={
              "mt-1 flex w-full items-center gap-1.5 rounded-md px-2 py-[6px] text-left text-[12.5px] transition-colors " +
              (active === "orphan"
                ? "bg-accent-soft font-medium text-accent"
                : "text-muted hover:bg-canvas")
            }
          >
            <span className="h-4 w-4" />
            <span className="truncate">未归类反应</span>
            <span className="ml-auto pl-1 text-[10.5px] tabular-nums text-faint">
              {orphan.reactions}
            </span>
          </button>
        )}
      </nav>

      <div className="flex items-center justify-between border-t border-line px-4 py-2 text-[10.5px] leading-4 text-faint">
        <button onClick={onCalendar} className="flex items-center gap-1 text-accent hover:underline" title="按月查看记录时间">
          <CalendarDays size={12} /> 日历
        </button>
        <a href="/api/export/backup" className="text-accent hover:underline" title="下载整库备份（eln.db + 附件）">
          备份
        </a>
      </div>
      <div className="border-t border-line px-4 py-1 text-[10px] text-faint">读写 · 独立数据库 data/eln.db</div>
    </aside>
  );
}
