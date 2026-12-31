import { api } from "../../api";
import type { AuthStatus, Collection } from "../../api";
import { Button, Dialog } from "../../ui";
import { Loader2 } from "lucide-react";
import { useState } from "react";

/** 删除任意库前要求输入当前账户登录密码二次确认（单用户模式无登录密码则免填）。 */
export function CollectionDeleteDialog({
  collection,
  auth,
  onClose,
  onDone,
}: {
  collection: Collection;
  auth: AuthStatus;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const label = collection.kind === "sample" ? "药剂" : "反应";

  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api.deleteCollection(collection.id, password);
      onDone(`已删除${collection.kind === "sample" ? "药剂库" : "反应库"}「${collection.name}」，库内${label}已归入默认库`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      title={`删除${collection.kind === "sample" ? "药剂库" : "反应库"}「${collection.name}」`}
      subtitle="需要登录密码确认"
      onClose={busy ? () => undefined : onClose}
      busy={busy}
      width="420px"
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>取消</Button>
          <Button variant="danger" testId="collection-delete-confirm"
                  onClick={() => void submit()} disabled={busy || (auth.enabled && !password)}>
            {busy && <Loader2 size={13} className="animate-spin" />}
            确认删除
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-[12px] leading-5 text-muted">
        <p>
          库内的{label}会移到对应默认库，<strong className="font-medium text-ink">不会被删除</strong>；
          默认库本身不可删除。库内若有已定稿或已签名记录，需先解锁。
        </p>
        {auth.enabled ? (
          <label className="block">
            <span className="mb-1 block text-[11.5px] text-muted">当前账户登录密码 *</span>
            <input
              type="password"
              data-testid="collection-delete-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && password) void submit();
              }}
              placeholder="输入登录密码以确认删除"
              autoFocus
              className="h-8 w-full rounded-md border border-line bg-surface px-2.5 text-[12.5px] outline-none focus:border-accent-line"
            />
          </label>
        ) : (
          <p className="text-[11.5px]">当前未开启账户模式，无登录密码，可直接确认删除。</p>
        )}
        {err && <div className="rounded-md border border-red-200 bg-red-50 px-2.5 py-2 text-[11.5px] text-red-700">{err}</div>}
      </div>
    </Dialog>
  );
}
