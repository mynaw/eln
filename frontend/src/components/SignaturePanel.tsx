import { FileCheck2, KeyRound, Loader2, Lock } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api } from "../api";
import { Button, Dialog } from "../ui";

type Status = {
  ok: boolean;
  signed: boolean;
  pw_set: boolean;
  signer?: string;
  signed_at?: string;
  content_hash?: string;
  status?: string;
  unlocked_by?: string;
  unlocked_at?: string;
  reason?: string;
  meaning?: string;
  signature_mode?: string;
  tsa_gen_time?: string | null;
  tsa_url?: string | null;
};

/** 签名状态徽章——供详情头等处复用。 */
export function SignatureBadge({
  status,
  onClick,
}: {
  status: Status | null;
  onClick?: () => void;
}) {
  if (!status?.signed) {
    return status?.status === "unlocked" ? (
      <span className="rounded border border-line px-1.5 py-0.5 text-[10.5px] text-faint">
        曾签名 · 已解锁
      </span>
    ) : null;
  }
  return (
    <button
      onClick={onClick}
      className="flex items-center gap-1 rounded border border-accent-line bg-accent-soft px-1.5 py-0.5 text-[10.5px] text-accent"
      title={`${status.meaning || "作者"}签名：${status.signer} 于 ${status.signed_at} · ${
        status.signature_mode === "rfc3161" ? "RFC3161 可信时间戳" : "本地时间戳"
      } · 哈希 ${status.content_hash?.slice(0, 8)}`}
    >
      <FileCheck2 size={11} />
      已签名 · 只读
    </button>
  );
}

/**
 * 签名 / 解锁对话框。独立组件，供后续功能扩展：
 *   extraActions —— 额外按钮插槽（如「签名后导出归档 PDF」），签名/解锁状态变化时自动刷新。
 */
export default function SignatureDialog({
  kind,
  id,
  mode,
  status,
  onClose,
  onChanged,
  extraActions,
}: {
  kind: "sample" | "reaction";
  id: number;
  mode: "sign" | "unlock";
  status: Status | null;
  onClose: () => void;
  onChanged: () => void;
  extraActions?: ReactNode;
}) {
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [oldPw, setOldPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [newPw2, setNewPw2] = useState("");
  const [pwMode, setPwMode] = useState(false);
  const [note, setNote] = useState("");
  const [meaning, setMeaning] = useState("作者");
  const [tsaUrl, setTsaUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const changing = mode === "sign" && pwMode;
  const firstSign = mode === "sign" && !status?.pw_set && !changing;
  const submit = async () => {
    if (changing) {
      if (!oldPw.trim()) { setErr("请输入原归档密码"); return; }
      if (newPw.trim().length < 8) { setErr("归档密码至少 8 位"); return; }
      if (newPw !== newPw2) { setErr("两次输入不一致"); return; }
      setBusy(true); setErr(null);
      try {
        await api.changeSignPassword({ old: oldPw, new: newPw });
        onChanged();
        onClose();
      } catch (e) {
        setErr(e instanceof Error ? e.message : String(e));
      } finally {
        setBusy(false);
      }
      return;
    }
    if (!pw.trim()) { setErr("请输入密码"); return; }
    if (firstSign && pw !== pw2) { setErr("两次输入不一致"); return; }
    if (firstSign && pw.trim().length < 8) { setErr("归档密码至少 8 位"); return; }
    setBusy(true); setErr(null);
    try {
      if (mode === "sign") {
        await api.signRecord({ kind, id, archive_pw: pw, note: note.trim() || undefined,
                               meaning, tsa_url: tsaUrl.trim() || undefined });
      } else {
        await api.unlockRecord({ kind, id, password: pw, reason: note.trim() || undefined });
      }
      onChanged();
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      title={changing ? "修改归档密码" : mode === "sign" ? "签名并归档" : "解锁重新编辑"}
      subtitle={changing
        ? "验证原密码后设置新的归档密码（至少 8 位），只影响之后的签名与解锁"
        : mode === "sign"
        ? (firstSign ? "首次签名将设置归档密码（至少 8 位），解锁时要用" : "签名后记录变为只读")
        : "输入归档密码后可重新编辑，原签名标记为已失效"}
      onClose={onClose}
      width="440px"
      footer={
        <span className="flex items-center gap-2">
          {extraActions}
          <Button variant="ghost" onClick={onClose}>取消</Button>
          <Button onClick={() => void submit()} disabled={busy}>
            {busy ? <Loader2 size={12} className="animate-spin" /> :
              mode === "sign" ? <Lock size={12} /> : <KeyRound size={12} />}
            {changing ? "确认修改" : mode === "sign" ? "确认签名" : "确认解锁"}
          </Button>
        </span>
      }
    >
      <div className="space-y-3 text-[12.5px]">
        {changing ? (
          <>
            <label className="block">
              <span className="mb-1 block text-[11px] text-muted">原归档密码</span>
              <input
                type="password"
                autoFocus
                value={oldPw}
                onChange={(e) => setOldPw(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") void submit(); }}
                className="h-9 w-full rounded border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[11px] text-muted">新归档密码</span>
              <input
                type="password"
                value={newPw}
                onChange={(e) => setNewPw(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") void submit(); }}
                className="h-9 w-full rounded border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-[11px] text-muted">再输一次新密码</span>
              <input
                type="password"
                value={newPw2}
                onChange={(e) => setNewPw2(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") void submit(); }}
                className="h-9 w-full rounded border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
              />
            </label>
            <button
              type="button"
              onClick={() => { setPwMode(false); setErr(null); }}
              className="text-[11px] text-muted hover:text-accent"
            >
              返回签名
            </button>
          </>
        ) : (
          <>
        <label className="block">
          <span className="mb-1 block text-[11px] text-muted">
            {mode === "sign" && firstSign ? "设置归档密码" : "归档密码"}
          </span>
          <input
            type="password"
            autoFocus
            value={pw}
            onChange={(e) => setPw(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") void submit(); }}
            className="h-9 w-full rounded border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
          />
        </label>
        {mode === "sign" && status?.pw_set && (
          <button
            type="button"
            onClick={() => { setPwMode(true); setErr(null); setPw(""); }}
            className="text-[11px] text-accent hover:underline"
          >
            修改归档密码
          </button>
        )}
        {mode === "sign" && !changing && (
          <>
            <label className="block">
              <span className="mb-1 block text-[11px] text-muted">签名含义（21 CFR Part 11）</span>
              <select
                data-testid="sign-meaning"
                value={meaning}
                onChange={(e) => setMeaning(e.target.value)}
                className="h-9 w-full rounded border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
              >
                <option value="作者">作者（记录实验人）</option>
                <option value="复核">复核（审核数据完整性）</option>
                <option value="批准">批准（放行 / 定稿）</option>
              </select>
            </label>
            <label className="block">
              <span className="mb-1 block text-[11px] text-muted">RFC 3161 可信时间戳服务（可选）</span>
              <input
                data-testid="sign-tsa-url"
                value={tsaUrl}
                onChange={(e) => setTsaUrl(e.target.value)}
                placeholder="留空则使用本地时间戳"
                className="h-9 w-full rounded border border-line bg-surface px-2 text-[12px] outline-none focus:border-accent-line"
              />
              <span className="mt-1 block text-[10.5px] text-faint">
                填写 TSA URL 后会请求第三方时间戳并校验 CMS 签名与受信任证书链
                （信任根可用 ELN_TSA_CA_FILE 配置）；也可设环境变量 ELN_TSA_URL。
              </span>
            </label>
          </>
        )}
        {firstSign && (
          <label className="block">
            <span className="mb-1 block text-[11px] text-muted">再输一次</span>
            <input
              type="password"
              value={pw2}
              onChange={(e) => setPw2(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") void submit(); }}
              className="h-9 w-full rounded border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
            />
          </label>
        )}
        <label className="block">
          <span className="mb-1 block text-[11px] text-muted">
            {mode === "sign" ? "备注（可选）" : "解锁原因（可选，会留审计轨迹）"}
          </span>
          <input
            value={note}
            onChange={(e) => setNote(e.target.value)}
            className="h-9 w-full rounded border border-line bg-surface px-2 text-[12.5px] outline-none focus:border-accent-line"
          />
        </label>
          </>
        )}
        {err && <p className="text-[11.5px] text-red-600">{err}</p>}
        {mode === "unlock" && status?.signer && (
          <p className="text-[11px] text-faint">
            原签名人：{status.signer} · {status.signed_at}
          </p>
        )}
      </div>
    </Dialog>
  );
}

/** 签名状态 hook——独立导出，后续功能可直接读取签名状态。 */
export function useSignature(kind: "sample" | "reaction", id: number, externalVersion = 0) {
  const [status, setStatus] = useState<Status | null>(null);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    if (!id) { setStatus(null); return; }
    let cancelled = false;
    api.signStatus(kind, id)
      .then((s) => { if (!cancelled) setStatus(s); })
      .catch(() => { if (!cancelled) setStatus(null); });
    return () => { cancelled = true; };
  }, [kind, id, version, externalVersion]);
  return { status, refresh: () => setVersion((v) => v + 1) };
}
