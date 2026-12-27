import {
  DatabaseBackup,
  FolderOpen,
  Info,
  Loader2,
  RefreshCw,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api, type OrphanAttachmentScan } from "../api";
import { Button, Dialog } from "../ui";
import { formatTimestamp } from "../timeutil";

type BackupResult = {
  name: string;
  dir: string;
  files: number;
  bytes: number;
  created: string;
};
type BackupItem = {
  name: string;
  dir: string;
  created?: string;
  files?: number;
  db_path?: string;
  /** manual=手动备份；pre_restore=执行恢复前系统自动做的预备份 */
  kind?: string;
  restored_from?: string;
  note?: string;
};
type RestoreResult = {
  name: string;
  auto_backup: string;
  files: number;
};

/** 设置 → 备份：一键备份用户数据，并可从任意一份已有备份恢复。 */
export default function BackupPanel() {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [last, setLast] = useState<BackupResult | null>(null);
  const [restored, setRestored] = useState<RestoreResult | null>(null);
  const [pending, setPending] = useState<BackupItem | null>(null);
  const [dir, setDir] = useState<string>("");
  const [items, setItems] = useState<BackupItem[]>([]);
  const [deleting, setDeleting] = useState<string | null>(null);
  // 未登记附件（孤儿附件）扫描与清理
  const [orphans, setOrphans] = useState<OrphanAttachmentScan | null>(null);
  const [orphanBusy, setOrphanBusy] = useState(false);
  const [orphanErr, setOrphanErr] = useState<string | null>(null);
  const [orphanNote, setOrphanNote] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const r = await api.listUserBackups();
      setDir(r.dir);
      setItems(r.items);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const doBackup = async () => {
    setBusy(true);
    setErr(null);
    setLast(null);
    setRestored(null);
    try {
      const r = await api.backupUserData();
      setLast({ name: r.name, dir: r.dir, files: r.files, bytes: r.bytes, created: r.created });
      await refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const openFolder = async () => {
    try {
      await api.openBackupFolder();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const doRestore = async () => {
    if (!pending) return;
    const target = pending.name;
    setBusy(true);
    setErr(null);
    setLast(null);
    setRestored(null);
    try {
      const r = await api.restoreUserData(target);
      setRestored({ name: r.name, auto_backup: r.auto_backup, files: r.files });
      setPending(null);
      await refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setPending(null);
    } finally {
      setBusy(false);
    }
  };

  const doDelete = async (it: BackupItem) => {
    if (deleting) return;
    if (!window.confirm(`删除备份「${it.name}」？\n备份目录会从磁盘移除，删除后无法恢复。`)) return;
    setDeleting(it.name);
    setErr(null);
    try {
      await api.deleteUserBackup(it.name);
      if (last?.name === it.name) setLast(null);
      if (restored?.name === it.name) setRestored(null);
      await refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setDeleting(null);
    }
  };

  const scanOrphans = async (okNote?: string) => {
    setOrphanBusy(true);
    setOrphanErr(null);
    setOrphanNote(null);
    try {
      const r = await api.listOrphanAttachments();
      const items = Array.isArray(r.items) ? r.items : [];
      setOrphans({ ...r, items });
      if (okNote) setOrphanNote(okNote);
      else if (items.length === 0) setOrphanNote("未发现未登记附件，无需清理。");
    } catch (e) {
      setOrphans(null);
      setOrphanErr(e instanceof Error ? e.message : String(e));
    } finally {
      setOrphanBusy(false);
    }
  };

  const cleanOrphans = async () => {
    if (!orphans || orphans.items.length === 0) return;
    // 只清理后端刚才扫描返回的路径，不把任何本地拼出来的路径传回去
    const paths = orphans.items.map((it) => it.path).filter((p) => typeof p === "string" && p.length > 0);
    if (!paths.length) return;
    if (!window.confirm(
      `确定清理这 ${paths.length} 个未登记附件？\n共 ${fmtSize(orphans.total_bytes)}，删除后不可恢复。\n` +
      "只删除未被任何记录登记的文件；已登记附件不受影响。"
    )) return;
    setOrphanBusy(true);
    setOrphanErr(null);
    setOrphanNote(null);
    try {
      const r = await api.cleanupOrphanAttachments(paths);
      await scanOrphans(`已清理 ${r.removed ?? paths.length} 个未登记附件。`);
    } catch (e) {
      setOrphanErr(e instanceof Error ? e.message : String(e));
      setOrphanBusy(false);
    }
  };

  const fmtSize = (n: number) =>
    n >= 1024 * 1024
      ? `${(n / 1024 / 1024).toFixed(2)} MB`
      : n >= 1024 ? `${(n / 1024).toFixed(1)} KB` : `${n} B`;

  return (
    <div className="space-y-4 text-[12.5px]">
      <p className="text-faint">
        点击后立即备份当前实验库、附件及账户/设置/找回等用户数据，存到项目内的
        <strong className="text-ink"> user_backups/ </strong>
        独立文件夹。每次备份都有单独目录（时间戳 + 随机后缀），不会覆盖或与之前任何一次冲突。
        执行「恢复」前，系统会先把当前数据自动另存一份，目录名带
        <code className="font-mono"> _prerestore </code>
        后缀并在下方标为「恢复前自动备份」，与手动备份区分。
      </p>
      <p
        className="rounded-md border border-line bg-canvas px-2.5 py-2 text-[11px] leading-5 text-muted"
        data-testid="backup-retention-note"
      >
        <strong className="text-ink">保留策略：</strong>恢复前自动备份（
        <code className="font-mono">_prerestore</code>
        ）最多保留最近 10 个；手动备份最多保留最近 30 份，更早的会自动清理，也可在下方列表中逐条手动删除。
      </p>

      <div className="flex items-center gap-2">
        <Button variant="primary" onClick={() => void doBackup()} disabled={busy} testId="backup-now">
          {busy ? <Loader2 size={13} className="animate-spin" /> : <DatabaseBackup size={13} />}
          {busy ? "正在备份…" : "立即备份用户数据"}
        </Button>
        <Button onClick={() => void openFolder()} disabled={busy} testId="backup-open-folder">
          <FolderOpen size={12} /> 打开备份文件夹
        </Button>
        <Button onClick={() => void refresh()} disabled={busy} testId="backup-refresh">
          <RefreshCw size={12} /> 刷新
        </Button>
      </div>

      {last && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-[12px] leading-5 text-emerald-900">
          <div className="flex items-center gap-1.5 font-medium">
            <Info size={13} /> 备份完成：{last.name}
          </div>
          <code className="mt-1 block break-all rounded bg-white/70 px-2 py-1 font-mono text-[11px]">
            {last.dir}
          </code>
          <div className="mt-1 text-[11px] text-emerald-800">
            {formatTimestamp(last.created) || last.created} · {last.files} 个文件 · {fmtSize(last.bytes)}
          </div>
        </div>
      )}

      {restored && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-[12px] leading-5 text-emerald-900">
          <div className="flex items-center gap-1.5 font-medium">
            <Info size={13} /> 已恢复备份：{restored.name}
          </div>
          <div className="mt-1 text-[11px] text-emerald-800">
            恢复前当前数据已自动另存为 <code className="font-mono">{restored.auto_backup}</code>
            <span className="ml-1 rounded bg-amber-100 px-1 py-0.5 text-[10px] text-amber-800">
              恢复前自动备份
            </span>
            ，恢复文件 {restored.files} 个。请刷新页面加载还原后的数据。
          </div>
          <Button className="mt-2" onClick={() => window.location.reload()} testId="backup-reload">
            <RefreshCw size={12} /> 刷新页面
          </Button>
        </div>
      )}

      {err && <div className="text-[11.5px] text-red-600">{err}</div>}

      <div>
        <div className="mb-1.5 flex items-center justify-between">
          <h3 className="text-[12px] font-medium">已有备份（{items.length}）</h3>
          {dir && <span className="truncate font-mono text-[10.5px] text-faint">{dir}</span>}
        </div>
        {items.length === 0 ? (
          <div className="rounded-md border border-dashed border-line px-3 py-3 text-center text-[11.5px] text-faint">
            暂无备份，点击上方按钮创建第一份
          </div>
        ) : (
          <div className="max-h-48 space-y-1 overflow-y-auto">
            {items.map((it) => (
              <div
                key={it.name}
                className="flex items-center justify-between rounded border border-line bg-canvas px-2.5 py-1.5 text-[11.5px]"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="truncate font-mono">{it.name}</span>
                    {it.kind === "pre_restore" ? (
                      <span
                        className="shrink-0 rounded bg-amber-100 px-1 py-0.5 text-[10px] leading-none text-amber-800"
                        title={it.note || "执行恢复前系统自动做的预备份，不是手动备份"}
                        data-testid={`backup-kind-${it.name}`}
                      >
                        恢复前自动备份
                      </span>
                    ) : (
                      <span className="shrink-0 rounded bg-slate-100 px-1 py-0.5 text-[10px] leading-none text-slate-500">
                        手动备份
                      </span>
                    )}
                  </div>
                  <div className="text-[10.5px] text-faint">
                    {it.created ? formatTimestamp(it.created) || it.created : ""}{it.files ? ` · ${it.files} 文件` : ""}
                    {it.restored_from ? ` · 恢复自 ${it.restored_from}` : ""}
                  </div>
                </div>
                <span className="ml-2 flex shrink-0 items-center gap-1">
                  <Button
                    className="h-7 px-2 text-[11px]"
                    variant="danger"
                    disabled={busy || deleting !== null}
                    onClick={() => { setErr(null); setPending(it); }}
                    testId={`backup-restore-${it.name}`}
                    title="从这份备份恢复用户数据"
                  >
                    <RotateCcw size={11} /> 恢复
                  </Button>
                  <Button
                    className="h-7 px-2 text-[11px] text-red-600 hover:bg-red-50"
                    variant="ghost"
                    disabled={busy || deleting !== null}
                    onClick={() => void doDelete(it)}
                    testId={`backup-delete-${it.name}`}
                    title="删除这份备份（不可恢复）"
                  >
                    {deleting === it.name
                      ? <Loader2 size={11} className="animate-spin" />
                      : <Trash2 size={11} />} 删除
                  </Button>
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 未登记附件（孤儿附件）清理：只删后端扫描返回的、当前仍未登记的附件文件 */}
      <div className="rounded-lg border border-line px-3 py-2.5">
        <div className="mb-1 flex items-center gap-1.5 text-[12px] font-medium">
          <Trash2 size={12} /> 清理未登记附件
        </div>
        <p className="text-[11px] leading-5 text-faint">
          删除记录时附件文件会刻意保留在磁盘上。这里可扫描并清理未被任何记录登记的附件文件
          （只传回扫描结果中的路径，后端会再次校验；已登记附件不受影响）。
        </p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Button
            onClick={() => void scanOrphans()}
            disabled={orphanBusy || busy || deleting !== null}
            testId="orphan-scan"
          >
            {orphanBusy ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />}
            扫描未登记附件
          </Button>
          {orphans && orphans.count > 0 && (
            <Button
              variant="danger"
              onClick={() => void cleanOrphans()}
              disabled={orphanBusy || busy || deleting !== null}
              testId="orphan-cleanup"
              title="确认后删除扫描到的未登记附件"
            >
              {orphanBusy ? <Loader2 size={12} className="animate-spin" /> : <Trash2 size={12} />}
              清理 {orphans.count} 个（{fmtSize(orphans.total_bytes)}）
            </Button>
          )}
        </div>
        {orphans && (
          <div
            className="mt-2 rounded-md border border-line bg-canvas px-2.5 py-2 text-[11px] leading-5 text-muted"
            data-testid="orphan-summary"
          >
            <div>
              扫描结果：<strong className="text-ink">{orphans.count}</strong> 个未登记附件，合计{" "}
              <strong className="text-ink">{fmtSize(orphans.total_bytes)}</strong>
            </div>
            {orphans.items.length > 0 && (
              <ul className="mt-1 max-h-24 space-y-0.5 overflow-y-auto font-mono text-[10.5px] text-faint">
                {orphans.items.slice(0, 50).map((it) => (
                  <li key={it.path} className="truncate" title={it.path}>
                    {it.path.split(/[\\/]/).pop()} · {fmtSize(it.size)}
                  </li>
                ))}
                {orphans.items.length > 50 && (
                  <li>… 其余 {orphans.items.length - 50} 个（清理时会一并处理）</li>
                )}
              </ul>
            )}
          </div>
        )}
        {orphanNote && (
          <div className="mt-1.5 text-[11px] leading-4 text-emerald-700" data-testid="orphan-note">
            {orphanNote}
          </div>
        )}
        {orphanErr && (
          <div className="mt-1.5 text-[11px] leading-4 text-red-600" data-testid="orphan-error">
            扫描/清理失败：{orphanErr}
          </div>
        )}
      </div>

      {pending && (
        <Dialog
          title="确认恢复备份"
          subtitle="这会用所选备份覆盖当前实验库与用户数据"
          width="480px"
          onClose={() => setPending(null)}
          footer={
            <>
              <Button onClick={() => setPending(null)} disabled={busy} testId="backup-restore-cancel">
                取消
              </Button>
              <Button variant="danger" onClick={() => void doRestore()} disabled={busy}
                testId="backup-restore-confirm">
                {busy ? <Loader2 size={12} className="animate-spin" /> : <RotateCcw size={12} />}
                {busy ? "正在恢复…" : "确认恢复"}
              </Button>
            </>
          }
        >
          <div className="space-y-2 text-[12px] leading-5">
            <div>
              目标备份：<code className="font-mono">{pending.name}</code>
            </div>
            <div className="text-faint">
              {pending.created ? formatTimestamp(pending.created) || pending.created : ""}{pending.files ? ` · ${pending.files} 文件` : ""}
            </div>
            <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-amber-900">
              恢复前会<strong>自动先备份当前数据</strong>到独立目录（名称带
              <code className="font-mono"> _prerestore </code>
              后缀，列表中会标为「恢复前自动备份」，不会和手动备份混淆）；恢复完成后当前页面需刷新。
              如这份备份较早，恢复后库结构会自动补齐到当前版本，但备份之后新增的记录将不在其中。
            </div>
          </div>
        </Dialog>
      )}
    </div>
  );
}
