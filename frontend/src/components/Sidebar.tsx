// [子库功能已注释 2026-12-30] 保留原 ChevronDown / ChevronRight 图标导入
// import { CalendarDays, ChevronDown, ChevronRight, FileSignature, FlaskConical, Inbox, Layers, Lock, Pencil, Plus, Trash2, Unlock } from "lucide-react";
import { CalendarDays, FileSignature, FlaskConical, Inbox, Layers, Lock, Pencil, Plus, Trash2, Unlock } from "lucide-react";
// [子库功能已注释 2026-12-30] 保留原导入
// import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import type { Collection } from "../api";

type LibKind = "sample" | "reaction";

type Props = {
  items: Collection[];
  active: string;
  tab: "samples" | "reactions";
  onSelect: (value: string, kind?: LibKind) => void;
  orphan: { samples: number; reactions: number };
  totals: { samples: number; reactions: number };
  onCreate: (kind: LibKind, parentId?: number | null) => void;
  onRename: (c: Collection) => void;
  onDelete: (c: Collection) => void;
  onLock: (c: Collection, mode: "lock" | "unlock" | "sign") => void;
  onCalendar: () => void;
  onBackup?: () => void;
};

export default function Sidebar({
  items,
  active,
  tab,
  onSelect,
  orphan,
  totals,
  onCreate,
  onRename,
  onDelete,
  onLock,
  onCalendar,
  onBackup,
}: Props) {
  /* [子库功能已注释 2026-12-30，代码保留待恢复] 恢复时取消本块注释并删除 renderFlat
  const [expanded, setExpanded] = useState<Set<number>>(new Set());

  const childrenOf = useMemo(() => {
    const map = new Map<string, Collection[]>();
    for (const c of items) {
      const kind: LibKind = c.kind === "sample" ? "sample" : "reaction";
      const key = `${kind}:${c.parent_id ?? "root"}`;
      const list = map.get(key);
      if (list) list.push(c);
      else map.set(key, [c]);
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

  const byId = useMemo(() => new Map(items.map((c) => [c.id, c])), [items]);
  const lockState = (c: Collection): "self" | "ancestor" | null => {
    if (c.locked) return "self";
    let cur = c.parent_id;
    const seen = new Set<number>([c.id]);
    while (cur != null && !seen.has(cur)) {
      seen.add(cur);
      const p = byId.get(cur);
      if (p?.locked) return "ancestor";
      cur = p?.parent_id ?? null;
    }
    return null;
  };

  const renderTree = (
    parent: number | null,
    depth: number,
    kind: LibKind,
    seen: Set<number> = new Set(),
  ): ReactNode[] => {
    const nodes = childrenOf.get(`${kind}:${parent ?? "root"}`) ?? [];
    return nodes.flatMap((node) => {
      if (seen.has(node.id) || depth > 12) return [];
      const kids = childrenOf.get(`${kind}:${node.id}`) ?? [];
      const open = expanded.has(node.id);
      const isActive = active === String(node.id);
      const count = kind === "sample" ? node.samples : node.reactions;
      const lock = lockState(node);
      const row = (
        <div
          key={`${kind}-${node.id}`}
          data-testid={`sidebar-lib-${kind}-${node.id}`}
          role="button"
          tabIndex={0}
          onClick={() => onSelect(String(node.id), kind)}
          onKeyDown={(e) => {
            if (e.key === "Enter") onSelect(String(node.id), kind);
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
          {kind === "sample"
            ? <FlaskConical size={13} className={isActive ? "text-accent" : "text-faint"} strokeWidth={1.7} />
            : <Layers size={13} className={isActive ? "text-accent" : "text-faint"} strokeWidth={1.7} />}
          <span className="truncate" title={node.is_default ? "默认库：不可删除整库，删除其中条目为彻底删除" : undefined}>
            {node.name}
            {!!node.is_default && <span className="ml-1 text-[10px] text-faint">默认</span>}
          </span>
          {lock && (
            <span className="shrink-0 text-amber-600"
              title={lock === "self" ? "本库已锁定（含子库）" : "继承自上级库锁定"}>
              <Lock size={11} />
            </span>
          )}
          <span
            className={
              "ml-auto shrink-0 pl-1 text-[10.5px] tabular-nums group-hover:hidden " +
              (isActive ? "text-accent/70" : "text-faint")
            }
          >
            {count}
          </span>
          <span className="ml-auto hidden shrink-0 items-center gap-0.5 group-hover:flex">
            {lock !== "ancestor" && (
              <button
                data-testid={`sidebar-lock-${kind}-${node.id}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onLock(node, lock === "self" ? "unlock" : "lock");
                }}
                className="rounded p-0.5 text-faint hover:bg-surface hover:text-amber-600"
                title={lock === "self" ? "解锁本库（含子库）" : "锁定本库（含子库）"}
              >
                {lock === "self" ? <Unlock size={11} /> : <Lock size={11} />}
              </button>
            )}
            <button
              data-testid={`sidebar-sign-${kind}-${node.id}`}
              onClick={(e) => {
                e.stopPropagation();
                onLock(node, "sign");
              }}
              className="rounded p-0.5 text-faint hover:bg-surface hover:text-accent"
              title="批量签名归档本库（含子库）"
            >
              <FileSignature size={11} />
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation();
                onCreate(kind, node.id);
              }}
              className="rounded p-0.5 text-faint hover:bg-surface hover:text-accent"
              title={`在「${node.name}」下新建子库`}
            >
              <Plus size={11} />
            </button>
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
            {!node.is_default && (
              <button
                onClick={(e) => {
                  e.stopPropagation();
                  onDelete(node);
                }}
                className="rounded p-0.5 text-faint hover:bg-surface hover:text-red-600"
                title="删除库（条目归入默认库）"
              >
                <Trash2 size={11} />
              </button>
            )}
          </span>
        </div>
      );
      return open && kids.length
        ? [row, ...renderTree(node.id, depth + 1, kind, new Set(seen).add(node.id))]
        : [row];
    });
  };
  */

  // 扁平库列表：子库功能已关闭，所有库同级展示；默认库不提供锁定与签名归档
  const renderFlat = (kind: LibKind): ReactNode[] =>
    items
      .filter((c) => (c.kind === "sample" ? "sample" : "reaction") === kind)
      .map((node) => {
        const isActive = active === String(node.id);
        const count = kind === "sample" ? node.samples : node.reactions;
        const lock = node.locked ? "self" : null;
        return (
          <div
            key={`${kind}-${node.id}`}
            data-testid={`sidebar-lib-${kind}-${node.id}`}
            role="button"
            tabIndex={0}
            onClick={() => onSelect(String(node.id), kind)}
            onKeyDown={(e) => {
              if (e.key === "Enter") onSelect(String(node.id), kind);
            }}
            className={
              "group flex w-full cursor-pointer items-center gap-1.5 rounded-md py-[6px] pr-1.5 text-left text-[12.5px] transition-colors " +
              (isActive ? "bg-accent-soft font-medium text-accent" : "text-ink hover:bg-canvas")
            }
            style={{ paddingLeft: 8 }}
          >
            <span className="flex h-4 w-4 shrink-0 items-center justify-center text-transparent" />
            {kind === "sample"
              ? <FlaskConical size={13} className={isActive ? "text-accent" : "text-faint"} strokeWidth={1.7} />
              : <Layers size={13} className={isActive ? "text-accent" : "text-faint"} strokeWidth={1.7} />}
            <span className="truncate" title={node.is_default ? "默认库：不可删除整库、不可锁定或归档，删除其中条目为彻底删除" : undefined}>
              {node.name}
              {!!node.is_default && <span className="ml-1 text-[10px] text-faint">默认</span>}
            </span>
            {lock && (
              <span className="shrink-0 text-amber-600" title="本库已锁定">
                <Lock size={11} />
              </span>
            )}
            <span
              className={
                "ml-auto shrink-0 pl-1 text-[10.5px] tabular-nums group-hover:hidden " +
                (isActive ? "text-accent/70" : "text-faint")
              }
            >
              {count}
            </span>
            {/* 默认库不显示任何行操作按钮（添加/删除/锁定/签名/重命名） */}
            {!node.is_default && (
              <span className="ml-auto hidden shrink-0 items-center gap-0.5 group-hover:flex">
                <button
                  data-testid={`sidebar-lock-${kind}-${node.id}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onLock(node, lock === "self" ? "unlock" : "lock");
                  }}
                  className="rounded p-0.5 text-faint hover:bg-surface hover:text-amber-600"
                  title={lock === "self" ? "解锁本库" : "锁定本库"}
                >
                  {lock === "self" ? <Unlock size={11} /> : <Lock size={11} />}
                </button>
                <button
                  data-testid={`sidebar-sign-${kind}-${node.id}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onLock(node, "sign");
                  }}
                  className="rounded p-0.5 text-faint hover:bg-surface hover:text-accent"
                  title="批量签名归档本库"
                >
                  <FileSignature size={11} />
                </button>
                {/* [子库功能已注释] 原「在库下新建子库」按钮：
                    <button onClick={(e) => { e.stopPropagation(); onCreate(kind, node.id); }}
                            title={`在「${node.name}」下新建子库`}><Plus size={11} /></button> */}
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
                  title="删除库（需登录密码确认，条目归入默认库）"
                >
                  <Trash2 size={11} />
                </button>
              </span>
            )}
          </div>
        );
      });

  const allButton = (kind: LibKind) => {
    const activeAll = active === "all" && (tab === "samples") === (kind === "sample");
    return (
      <button
        data-testid={kind === "sample" ? "sidebar-all-samples" : "sidebar-all"}
        onClick={() => onSelect("all", kind)}
        className={
          "flex w-full items-center gap-1.5 rounded-md px-2 py-[6px] text-left text-[12.5px] transition-colors " +
          (activeAll ? "bg-accent-soft font-medium text-accent" : "text-ink hover:bg-canvas")
        }
      >
        <span className="flex h-4 w-4 items-center justify-center text-faint">
          <Inbox size={13} strokeWidth={1.7} />
        </span>
        <span>全部{kind === "sample" ? "药剂" : "反应"}</span>
        <span
          className={
            "ml-auto pl-1 text-[10.5px] tabular-nums " +
            (activeAll ? "text-accent/70" : "text-faint")
          }
        >
          {kind === "sample" ? totals.samples : totals.reactions}
        </span>
      </button>
    );
  };

  return (
    <aside className="flex w-[228px] shrink-0 flex-col border-r border-line bg-surface">
      <nav className="min-h-0 flex-1 overflow-y-auto px-2 pb-2 pt-3">
        <div className="flex items-center justify-between px-1 pb-1 pt-1">
          <div className="text-[11px] font-medium tracking-wide text-faint">药剂库</div>
          <button onClick={() => onCreate("sample")} className="rounded p-1 text-faint hover:bg-canvas hover:text-accent"
            title="新建药剂库">
            <Plus size={13} />
          </button>
        </div>
        {allButton("sample")}
        {/* [子库功能已注释] 原：{renderTree(null, 0, "sample")} */}
        <div className="mt-1 space-y-px">{renderFlat("sample")}</div>
        {orphan.samples > 0 && (
          <button
            data-testid="sidebar-samples-unclassified"
            onClick={() => onSelect("orphan", "sample")}
            className="mt-1 flex w-full items-center gap-1.5 rounded-md px-2 py-[6px] text-left text-[12.5px] text-muted hover:bg-canvas"
          >
            <span className="h-4 w-4" />
            <span className="truncate">未归类药剂</span>
            <span className="ml-auto pl-1 text-[10.5px] text-faint">{orphan.samples}</span>
          </button>
        )}

        <div className="mt-3 flex items-center justify-between border-t border-line px-1 pb-1 pt-3">
          <div className="text-[11px] font-medium tracking-wide text-faint">反应库</div>
          <button onClick={() => onCreate("reaction")} className="rounded p-1 text-faint hover:bg-canvas hover:text-accent"
            title="新建反应库">
            <Plus size={13} />
          </button>
        </div>
        {allButton("reaction")}
        {/* [子库功能已注释] 原：{renderTree(null, 0, "reaction")} */}
        <div className="mt-1 space-y-px">{renderFlat("reaction")}</div>
        {orphan.reactions > 0 && (
          <button
            data-testid="sidebar-unclassified"
            onClick={() => onSelect("orphan", "reaction")}
            className="mt-1 flex w-full items-center gap-1.5 rounded-md px-2 py-[6px] text-left text-[12.5px] text-muted hover:bg-canvas"
          >
            <span className="h-4 w-4" />
            <span className="truncate">未归类反应</span>
            <span className="ml-auto pl-1 text-[10.5px] text-faint">{orphan.reactions}</span>
          </button>
        )}
      </nav>

      <div className="flex items-center justify-between border-t border-line px-4 py-2 text-[10.5px] leading-4 text-faint">
        <button onClick={onCalendar} className="flex items-center gap-1 text-accent hover:underline" title="按月查看记录时间">
          <CalendarDays size={12} /> 日历
        </button>
        <button
          type="button"
          data-testid="sidebar-backup"
          onClick={onBackup}
          className="text-accent hover:underline"
          title="整库备份（eln.db + 附件），直接保存到项目 Downloads/"
        >
          备份
        </button>
      </div>
      <div className="border-t border-line px-4 py-1 text-[10px] text-faint">读写 · 独立数据库 data/eln.db</div>
    </aside>
  );
}
