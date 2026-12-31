import { FlaskConical, RotateCw, Search, Settings as SettingsIcon, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import type { AuthStatus, Collection, Health, ReactionListItem, SampleListItem, SearchItem } from "./api";
import { sortByName } from "./sortutil";
import CalendarDialog from "./components/CalendarDialog";
import DetailPane from "./components/DetailPane";
import ListPane from "./components/ListPane";
import Sidebar from "./components/Sidebar";
import Login from "./Login";
import SettingsDialog from "./components/SettingsDialog";
import {
  CollectionDialog,
  EditReactionDialog,
  EditSampleDialog,
} from "./components/EditDialogs";
import { CollectionLockDialog } from "./components/dialogs/CollectionLockDialog";
import { CollectionDeleteDialog } from "./components/dialogs/CollectionDeleteDialog";

export type Tab = "samples" | "reactions";
export type Selection = { kind: "sample" | "reaction"; id: number } | null;

/** 深链接：#/sample/12 或 #/reaction/1，桌面和网页共用同一套地址。 */
function parseHash(): Selection {
  const m = /#\/(sample|reaction)\/(\d+)/.exec(window.location.hash);
  if (!m) return null;
  return { kind: m[1] as "sample" | "reaction", id: Number(m[2]) };
}

export default function App() {
  const boot = parseHash();
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [collections, setCollections] = useState<Collection[]>([]);
  const [orphan, setOrphan] = useState({ samples: 0, reactions: 0 });
  const [coll, setColl] = useState("all");
  const [tagFilter, setTagFilter] = useState<string[]>([]);
  const [tagOptions, setTagOptions] = useState<{
    samples: { name: string; color: string }[];
    reactions: { name: string; color: string }[];
  }>({ samples: [], reactions: [] });
  const [tab, setTab] = useState<Tab>(boot?.kind === "reaction" ? "reactions" : "samples");
  const [query, setQuery] = useState("");
  const [q, setQ] = useState("");
  const [samples, setSamples] = useState<SampleListItem[]>([]);
  const [reactions, setReactions] = useState<ReactionListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sel, setSel] = useState<Selection>(boot);
  const [version, setVersion] = useState(0);
  const [creating, setCreating] = useState<null | "sample" | "reaction">(null);
  const [mode, setMode] = useState<"text" | "sub" | "sim">("text");
  const [results, setResults] = useState<SearchItem[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [searchNonce, setSearchNonce] = useState(0);
  // 记录检索请求序号：清空/切换筛选或发起新请求后，旧请求（包括 abort 竞态）不得再回写状态
  const searchSeq = useRef(0);
  // 来自日历 / 哈希 / 新建保存的跳转目标；目标暂不在当前列表时保留它，不被自动改选成 list[0]
  const [navSel, setNavSel] = useState<Selection>(boot);
  // 桌面壳靠 /api/ui-ready 判断页面就绪：仅在认证通过后发一次
  const uiReadySent = useRef(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [collDialog, setCollDialog] = useState<
    { mode: "create" | "rename"; target?: Collection; parentId?: number | null;
      kind?: "sample" | "reaction" } | null
  >(null);
  const [lockDialog, setLockDialog] = useState<
    { target: Collection; mode: "lock" | "unlock" | "sign" } | null
  >(null);
  const [deleteDialog, setDeleteDialog] = useState<Collection | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const bump = () => setVersion((v) => v + 1);
  // 全局刷新：重载数据 + 强制所有 SVG 图片跳过缓存重新拉取。
  // 新建记录时浏览器会缓存空占位图，保存结构后同一 URL 不重新请求 → 显示 Fail。
  const refreshAll = () => {
    bump();
    const stamp = Date.now();
    document.querySelectorAll<HTMLImageElement>("img[src*='/api/structure/']").forEach((img) => {
      const u = new URL(img.src, window.location.origin);
      u.searchParams.set("_r", String(stamp));
      img.src = u.toString();
    });
  };
  const ready = auth !== null && (!auth.enabled || !!auth.me);

  useEffect(() => {
    api
      .authStatus()
      .catch(() => ({ enabled: false, me: null, users: [], can_register: false,
                      admin: null, env_locked: false }) as AuthStatus)
      .then(setAuth);
  }, []);

  useEffect(() => {
    if (!ready || uiReadySent.current) return;
    uiReadySent.current = true;
    fetch("/api/ui-ready", { credentials: "same-origin" }).catch(() => undefined);
  }, [ready]);

  useEffect(() => {
    if (!ready) return;
    const ac = new AbortController();
    api
      .health(ac.signal)
      .then(setHealth)
      .catch(() => setHealth({ ok: false, db: "未连接" }));
    api
      .collections(ac.signal)
      .then((d) => {
        setCollections(d.items);
        setOrphan(d.orphan);
      })
      .catch(() => undefined);
    api
      .tags(ac.signal)
      .then((d) => setTagOptions({ samples: d.samples, reactions: d.reactions }))
      .catch(() => undefined);
    return () => ac.abort();
  }, [version, ready]);

  useEffect(() => {
    const t = setTimeout(() => setQ(query.trim()), 220);
    return () => clearTimeout(t);
  }, [query]);

  useEffect(() => {
    if (!ready) return;
    const ac = new AbortController();
    setLoading(true);
    setError(null);
    // 药剂库与反应库同级互不隶属：药剂按当前药剂库筛选，反应按当前反应库筛选；
    // 反应组成选药走 /api/samples?collection=all，可跨所有药剂库选择。
    Promise.all([
      api.samples(coll, q, ac.signal, tagFilter),
      api.reactions(coll, q, ac.signal, tagFilter),
    ])
      .then(([s, r]) => {
        if (ac.signal.aborted) return;
        setSamples(sortByName(s, (x) => x.name));
        setReactions(r);
        setError(null);
      })
      .catch((e: unknown) => {
        if (ac.signal.aborted) return;
        if (e instanceof DOMException && e.name === "AbortError") return;
        // 请求失败时不保留旧集合/旧筛选的数据，避免把旧数据当成新集合的结果展示
        setSamples([]);
        setReactions([]);
        setError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!ac.signal.aborted) setLoading(false);
      });
    return () => ac.abort();
  }, [coll, q, version, ready, tagFilter]);

  // 结构检索（子结构/相似度）走独立结果集；文本检索仍用普通列表过滤
  useEffect(() => {
    const seq = ++searchSeq.current;
    if (mode === "text" || !q || !ready) {
      setResults(null);
      setSearchError(null);
      setSearching(false);
      return;
    }
    const ac = new AbortController();
    setSearching(true);
    setSearchError(null);
    api
      .search(q, mode, coll, tagFilter, ac.signal)
      .then((d) => {
        if (seq !== searchSeq.current || ac.signal.aborted) return;
        setResults(d.items);
        setSearchError(null);
      })
      .catch((e: unknown) => {
        if (seq !== searchSeq.current || ac.signal.aborted) return;
        if (e instanceof DOMException && e.name === "AbortError") return;
        // 检索失败不能伪装成「没有匹配」：清掉旧结果并单独记错误
        setResults(null);
        setSearchError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (seq === searchSeq.current) setSearching(false);
      });
    return () => {
      ac.abort();
      // 请求被取消/依赖变化时立即结束「检索中」，旧请求的 finally 已因序号不匹配而失效
      if (seq === searchSeq.current) setSearching(false);
    };
  }, [mode, q, coll, tagFilter, version, ready, searchNonce]);

  const list = tab === "samples" ? samples : reactions;
  const kind: "sample" | "reaction" = tab === "samples" ? "sample" : "reaction";

  useEffect(() => {
    if (list.length === 0) {
      // 深链接/新建跳转目标还没进入列表时保留选中；其余空列表（切到空库、
      // 筛选无结果、记录被移出当前库）清掉详情，避免继续显示不属于当前列表的记录。
      if (!navSel) setSel(null);
      return;
    }
    setSel((prev) => {
      const sameKind = prev?.kind === kind;
      const stillThere = sameKind && list.some((x) => x.id === prev.id);
      if (stillThere) return prev;
      // 日历 / 哈希 / 新建保存的跳转目标：列表还停留在旧筛选或旧集合数据时，
      // 不能静默 setSel(list[0]) 把目标换掉；等目标进入列表（下面 effect 会解除标记）
      if (prev && navSel && prev.kind === navSel.kind && prev.id === navSel.id) return prev;
      return { kind, id: list[0].id };
    });
  }, [kind, list, navSel]);

  // 跳转目标已出现在当前列表里 → 解除保留标记，后续用户主动筛选恢复正常的自动选择
  useEffect(() => {
    if (!navSel) return;
    if (navSel.kind === kind && list.some((x) => x.id === navSel.id)) setNavSel(null);
  }, [kind, list, navSel]);

  const totals = useMemo(
    () => ({ samples: health?.samples ?? 0, reactions: health?.reactions ?? 0 }),
    [health?.samples, health?.reactions],
  );

  useEffect(() => {
    if (sel) window.history.replaceState(null, "", `#/${sel.kind}/${sel.id}`);
  }, [sel]);

  /** 统一清筛选：搜索词、防抖后的 q、标签、结构检索结果及错误/检索中状态全部复位。 */
  const clearFilters = () => {
    searchSeq.current += 1;
    setQuery("");
    setQ("");
    setTagFilter([]);
    setResults(null);
    setSearchError(null);
    setSearching(false);
    setNavSel(null);
  };

  const onQueryChange = (v: string) => {
    setQuery(v);
    setSearchError(null);
    setNavSel(null);
    if (v.trim() === "") {
      // 清空输入立即停止「检索中」，不必等 220ms 防抖；旧请求因序号失效不再回写
      searchSeq.current += 1;
      setSearching(false);
      setResults(null);
      setQ("");
    }
  };

  const changeMode = (next: "text" | "sub" | "sim") => {
    setMode(next);
    if (next === "text") {
      // 切回文本检索时立刻复位检索态，避免旧结构检索的「检索中…」残留
      searchSeq.current += 1;
      setSearching(false);
      setResults(null);
      setSearchError(null);
    }
  };

  useEffect(() => {
    const onHash = () => {
      const next = parseHash();
      if (!next) return;
      clearFilters();
      setTab(next.kind === "reaction" ? "reactions" : "samples");
      setColl("all");
      setSel(next);
      setNavSel(next);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const sampleLibs = collections.filter((c) => c.kind === "sample");
  const reactionLibs = collections.filter((c) => c.kind === "reaction");
  const sampleDefaultId = sampleLibs.find((c) => c.is_default)?.id ?? null;
  const reactionDefaultId = reactionLibs.find((c) => c.is_default)?.id ?? null;
  const currentLibId = (() => {
    if (coll === "all" || coll === "orphan") return null;
    const c = collections.find((x) => String(x.id) === coll);
    return c && ((tab === "samples" && c.kind === "sample")
      || (tab === "reactions" && c.kind === "reaction")) ? c.id : null;
  })();

  const onCreated = (newKind: "sample" | "reaction", id?: number) => {
    setCreating(null);
    bump();
    clearFilters();
    if (id) {
      setTab(newKind === "sample" ? "samples" : "reactions");
      const target: Selection = { kind: newKind, id };
      setSel(target);
      setNavSel(target);
    }
  };

  const deleteCollection = (c: Collection) => {
    // [原删除流程已注释 2026-12-30：改为登录密码二次确认弹窗]
    // if (!window.confirm(
    //   `删除${c.kind === "sample" ? "药剂库" : "反应库"}「${c.name}」？里面的${
    //     c.kind === "sample" ? "药剂" : "反应"}会移到默认库，不会被删。`
    // )) return;
    // try {
    //   await api.deleteCollection(c.id);
    //   if (coll === String(c.id)) setColl("all");
    //   bump();
    // } catch (e) {
    //   window.alert(e instanceof Error ? e.message : String(e));
    // }
    setDeleteDialog(c);
  };

  if (!auth) {
    return <div className="flex h-full items-center justify-center text-[12px] text-faint">载入…</div>;
  }

  if (auth.enabled && !auth.me) {
    return (
      <Login
        users={auth.users}
        canRegister={auth.can_register}
        onDone={() => window.location.reload()}
      />
    );
  }

  if (health && !health.ok) {
    return (
      <div className="flex h-full items-center justify-center p-8">
        <div className="max-w-md rounded-xl border border-line bg-surface p-6">
          <div className="flex items-center gap-2 text-amber-700">
            <TriangleAlert size={18} />
            <span className="text-[14px] font-medium">没有连上数据库</span>
          </div>
          <p className="mt-2 text-[12.5px] leading-6 text-muted">
            默认读写{" "}
            <code className="rounded bg-canvas px-1 py-0.5 font-mono text-[11.5px]">
              data/eln.db
            </code>
            ，也可以用环境变量指定：
          </p>
          <pre className="mt-2 overflow-x-auto rounded-lg bg-canvas p-3 font-mono text-[11.5px] leading-5 text-ink">
            set ELN_DB=D:\path\to\eln.db{"\n"}python backend\run_dev.py
          </pre>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <header className="h-14 shrink-0 border-b border-line bg-surface">
        <div className="flex h-full items-center gap-3 px-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent-soft text-accent ring-1 ring-accent-line">
            <FlaskConical size={17} strokeWidth={1.8} />
          </div>
          <div className="leading-tight">
            <div className="text-[13.5px] font-medium tracking-tight">ELN 2.0</div>
            <div className="text-[11px] text-muted">本地 · 可编辑</div>
          </div>
          <span className="ml-1 hidden items-center gap-1.5 rounded-md border border-line bg-canvas px-2 py-1 text-[11px] text-muted md:flex">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
            <span className="font-mono">{health?.db?.split(/[\\/]/).pop() ?? "…"}</span>
          </span>

          <div className="ml-auto flex items-center gap-4">
            <div className="hidden items-center gap-4 lg:flex">
              <Stat label="药剂" value={health?.samples} />
              <Stat label="反应" value={health?.reactions} />
              <Stat label="附件" value={health?.attachments} />
            </div>
            {auth.enabled && auth.me && (
              <div className="flex items-center gap-1.5 text-[11.5px] text-muted">
                <span className="max-w-[120px] truncate">{auth.me.name}</span>
                {auth.me.role === "admin" && (
                  <span className="rounded bg-accent-soft px-1 py-0.5 text-[9.5px] text-accent">
                    管理员
                  </span>
                )}
                <button
                  onClick={async () => {
                    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
                    window.location.reload();
                  }}
                  className="rounded px-1.5 py-0.5 text-faint hover:bg-canvas hover:text-ink"
                >
                  退出
                </button>
              </div>
            )}
            <select
              value={mode}
              onChange={(e) => changeMode(e.target.value as "text" | "sub" | "sim")}
              className="h-8 rounded-md border border-line bg-canvas px-1.5 text-[11.5px] text-muted outline-none focus:border-accent-line"
              title="检索方式"
            >
              <option value="text">文本</option>
              <option value="sub">子结构</option>
              <option value="sim">相似度</option>
            </select>
            <button
              onClick={refreshAll}
              className="rounded-md p-1.5 text-faint transition-colors hover:bg-canvas hover:text-ink"
              title="全局刷新（重载数据与结构图）"
            >
              <RotateCw size={15} />
            </button>
            <button
              onClick={() => setSettingsOpen(true)}
              className="rounded-md p-1.5 text-faint transition-colors hover:bg-canvas hover:text-ink"
              title="设置"
            >
              <SettingsIcon size={15} />
            </button>
            <label className="relative block">
              <Search
                size={14}
                className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-faint"
              />
              <input
                value={query}
                onChange={(e) => onQueryChange(e.target.value)}
                placeholder="搜索名称 / 编号 / CAS"
                spellCheck={false}
                className="h-8 w-60 rounded-md border border-line bg-canvas pl-8 pr-2 text-[12.5px] outline-none transition-colors placeholder:text-faint focus:border-accent-line focus:bg-surface"
              />
            </label>
          </div>
        </div>
      </header>
      {notice && (
        <div data-testid="collection-lock-notice" className="flex items-center gap-2 border-b border-line bg-accent-soft px-4 py-1.5 text-[11.5px] text-accent">
          <span>{notice}</span>
          <button onClick={() => setNotice(null)} className="ml-auto text-[11px] hover:underline">关闭</button>
        </div>
      )}

      <div className="flex min-h-0 flex-1">
        <Sidebar
          items={collections}
          active={coll}
          tab={tab}
          onSelect={(next, kind) => {
            // 标签目录按库类型分开：从反应库切到药剂库时若继续带着「成功」等
            // 反应标签，会把药剂列表过滤成 0 条（2026-12-30 审查）。
            if (kind && (kind === "sample") !== (tab === "samples")) {
              setTagFilter([]);
              setResults(null);
              setSearchError(null);
            }
            setNavSel(null);
            setColl(next);
            if (kind) setTab(kind === "sample" ? "samples" : "reactions");
          }}
          orphan={orphan}
          totals={{ samples: health?.samples ?? 0, reactions: health?.reactions ?? 0 }}
          // [子库功能已注释] 原：onCreate={(kind, parentId) => setCollDialog({ mode: "create", kind, parentId: parentId ?? null })}
          onCreate={(kind) => setCollDialog({ mode: "create", kind, parentId: null })}
          onRename={(c) => setCollDialog({ mode: "rename", target: c })}
          onDelete={deleteCollection}
          onLock={(c, mode) => setLockDialog({ target: c, mode })}
          onCalendar={() => setCalendarOpen(true)}
          onBackup={async () => {
            try {
              const r = await api.backupToDisk();
              setNotice(
                `已备份到 ${r.path}（${(r.size / 1048576).toFixed(2)} MB，含 ${r.attachments} 个附件）；`
                + "如需可一键恢复的备份，请用「设置 → 备份」。",
              );
            } catch (e) {
              setNotice("备份失败：" + (e instanceof Error ? e.message : String(e)));
            }
          }}
        />
        <ListPane
          tab={tab}
          onTab={(next) => {
            setTab(next);
            if (coll !== "all" && coll !== "orphan") setColl("all");
            setNavSel(null);
            clearFilters();
          }}
          samples={samples}
          reactions={reactions}
          loading={loading}
          error={error}
          searchError={searchError}
          sel={sel}
          onSelect={(next) => { setNavSel(null); setSel(next); }}
          totals={totals}
          onCreate={() => setCreating(tab === "samples" ? "sample" : "reaction")}
          results={results}
          searching={searching}
          onRetrySearch={() => setSearchNonce((n) => n + 1)}
          collection={coll}
          sampleLibs={sampleLibs}
          tagFilter={tagFilter}
          onTagFilter={(tags) => { setNavSel(null); setTagFilter(tags); }}
          tagOptions={tagOptions}
          query={q}
          onClearFilters={clearFilters}
          onChanged={bump}
        />
        <DetailPane
          sel={sel}
          collections={reactionLibs}
          sampleLibs={sampleLibs}
          version={version}
          onChanged={bump}
          onBack={() => {
            setNavSel(null);
            setSel(null);
            window.history.replaceState(null, "", "#/");
          }}
        />
      </div>

      {creating === "sample" && (
        <EditSampleDialog
          collections={sampleLibs}
          defaultCollection={currentLibId ?? sampleDefaultId}
          onClose={() => setCreating(null)}
          onSaved={(id) => onCreated("sample", id)}
        />
      )}
      {creating === "reaction" && (
        <EditReactionDialog
          collections={reactionLibs}
          defaultCollection={currentLibId ?? reactionDefaultId}
          onClose={() => setCreating(null)}
          onSaved={(id) => onCreated("reaction", id)}
        />
      )}
      {calendarOpen && (
        <CalendarDialog
          onClose={() => setCalendarOpen(false)}
          onOpen={(kind, id) => {
            clearFilters();
            setTab(kind === "sample" ? "samples" : "reactions");
            setColl("all");            // 记录可能在别的集合，先切全库保证能显示
            const target: Selection = { kind, id };
            setSel(target);
            setNavSel(target);
          }}
        />
      )}
      {settingsOpen && (
        <SettingsDialog
          onClose={() => setSettingsOpen(false)}
          me={auth.me}
          envLocked={auth.env_locked}
          onReload={() => window.location.reload()}
          sel={sel}
          collections={collections}
        />
      )}
      {collDialog && (
        <CollectionDialog
          mode={collDialog.mode}
          target={collDialog.target}
          parentId={collDialog.parentId}
          kind={collDialog.kind ?? "reaction"}
          onClose={() => setCollDialog(null)}
          onSaved={() => {
            setCollDialog(null);
            bump();
          }}
        />
      )}
      {lockDialog && (
        <CollectionLockDialog
          collection={lockDialog.target}
          mode={lockDialog.mode}
          onClose={() => setLockDialog(null)}
          onDone={(message) => {
            setLockDialog(null);
            setNotice(message);
            refreshAll();
          }}
        />
      )}
      {deleteDialog && (
        <CollectionDeleteDialog
          collection={deleteDialog}
          auth={auth}
          onClose={() => setDeleteDialog(null)}
          onDone={(message) => {
            setDeleteDialog(null);
            if (coll === String(deleteDialog.id)) setColl("all");
            setNotice(message);
            refreshAll();
          }}
        />
      )}
    </div>
  );
}

function Stat({ label, value }: { label: string; value?: number }) {
  return (
    <div className="flex items-baseline gap-1">
      <span className="text-[11px] text-faint">{label}</span>
      <span className="text-[13px] font-medium tabular-nums">{value ?? "—"}</span>
    </div>
  );
}
