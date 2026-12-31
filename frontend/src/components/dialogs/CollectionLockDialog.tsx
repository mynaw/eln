import { lockCollection } from "../../api";
import type { Collection, CollectionLockResult } from "../../api";
import { Button, Dialog, TextField } from "../../ui";
import { Loader2 } from "lucide-react";
import { useState } from "react";

const TITLES = { lock: "锁定库", unlock: "解锁库", sign: "批量签名归档" } as const;

export function CollectionLockDialog({
  collection,
  mode,
  onClose,
  onDone,
}: {
  collection: Collection;
  mode: "lock" | "unlock" | "sign";
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [result, setResult] = useState<CollectionLockResult | null>(null);
  const [archivePw, setArchivePw] = useState("");
  const [meaning, setMeaning] = useState("作者");
  const [note, setNote] = useState("");

  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      const r = await lockCollection(collection.id, {
        locked: mode !== "unlock",
        sign: mode === "sign",
        archive_pw: archivePw,
        meaning,
        note: note.trim() || undefined,
      });
      setResult(r);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  // [子库功能已注释 2026-12-30] 原 lock 文案：已锁定「${collection.name}」（含子库 ${result.collections} 个），定稿 ${result.records} 条
  // [子库功能已注释 2026-12-30] 原 sign 文案：已签名归档 ${result.records} 条（含子库 ${result.collections} 个）
  const summary = result
    ? mode === "lock"
      ? `已锁定「${collection.name}」，定稿 ${result.records} 条`
        + (result.skipped ? `，跳过 ${result.skipped} 条` : "")
      : mode === "sign"
        ? `已签名归档 ${result.records} 条`
          + (result.skipped ? `，跳过 ${result.skipped} 条已签名记录` : "")
          + (result.pw_set ? "；归档密码已设置" : "")
        : `已解锁「${collection.name}」，恢复 ${result.records} 条`
          + (result.skipped_signed
            ? `；${result.skipped_signed} 条已签名记录仍只读，需用归档密码逐条解锁`
            : "")
    : "";
  // 操作一旦成功（result 出现），Esc / × / 点遮罩与「完成」必须等价：都要
  // 通知父组件刷新列表/详情并展示结果，不能留下后端已锁、界面未更新的假状态。
  const finishOrClose = () => {
    if (result) onDone(summary);
    else onClose();
  };

  return (
    <Dialog
      title={`${TITLES[mode]}「${collection.name}」`}
      subtitle="范围覆盖本库全部记录"
      onClose={busy ? () => undefined : finishOrClose}
      busy={busy}
      width="440px"
      footer={
        result ? (
          <Button variant="primary" onClick={() => onDone(summary)}>完成</Button>
        ) : (
          <>
            <Button onClick={onClose} disabled={busy}>取消</Button>
            <Button variant="primary" testId="collection-lock-confirm"
                    onClick={() => void submit()} disabled={busy}>
              {busy && <Loader2 size={13} className="animate-spin" />}
              {mode === "unlock" ? "确认解锁" : mode === "sign" ? "开始签名" : "确认锁定"}
            </Button>
          </>
        )
      }
    >
      {result ? (
        <div data-testid="collection-lock-result" className="rounded-md border border-line bg-canvas px-3 py-2.5 text-[12px] leading-5">
          {summary}
        </div>
      ) : (
        <div className="space-y-3 text-[12px] leading-5 text-muted">
          {mode === "lock" && (
            <p>
              将把本库内所有记录设为<strong className="font-medium text-ink">定稿只读</strong>
              （逐条保留定稿快照），之后可一键解锁继续编辑；无需密码，防误改但不防篡改。
              已经正式签名的记录不受影响。
            </p>
          )}
          {mode === "sign" && (
            <>
              <p>
                将逐条写入内容 SHA-256 <strong className="font-medium text-ink">正式签名</strong>
                ，签名后单条修改需用归档密码解锁，篡改可被校验检出。
              </p>
              <label className="block">
                <span className="mb-1 block text-[11.5px] text-muted">归档密码（首次设置；已设置可留空）</span>
                <input
                  type="password"
                  value={archivePw}
                  onChange={(e) => setArchivePw(e.target.value)}
                  placeholder="至少 8 位；解锁已签名记录时需要"
                  className="h-8 w-full rounded-md border border-line bg-surface px-2.5 text-[12.5px] outline-none focus:border-accent-line"
                />
              </label>
              <div>
                <div className="mb-1 text-[11.5px] text-muted">签名含义</div>
                <select
                  data-testid="collection-sign-meaning"
                  value={meaning}
                  onChange={(e) => setMeaning(e.target.value)}
                  className="h-8 w-full rounded-md border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
                >
                  <option value="作者">作者</option>
                  <option value="复核">复核</option>
                  <option value="批准">批准</option>
                </select>
              </div>
              <TextField label="签名备注（可选）" value={note} onChange={setNote} />
            </>
          )}
          {mode === "unlock" && (
            <p>
              将解除本库的库级锁定并恢复库内定稿记录的可编辑状态，已解锁记录会写入审计日志。
              <strong className="font-medium text-ink">已正式签名的记录仍保持只读</strong>，
              需在详情页输入归档密码逐条解锁。
            </p>
          )}
          {err && <div className="rounded-md border border-red-200 bg-red-50 px-2.5 py-2 text-[11.5px] text-red-700">{err}</div>}
        </div>
      )}
    </Dialog>
  );
}
