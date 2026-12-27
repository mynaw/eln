import { FlaskConical, KeyRound, Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "./ui";

type User = { id: string; name: string };

const CAS_KEY_RE = /^[A-Za-z0-9._-]{8,256}$/;
const CAS_FORMAT_HINT =
  "正确格式：8–256 位字母、数字、点、下划线或连字符，不含空格/中文" +
  "（CAS Common Chemistry 官方 token 通常为 40 位字母数字）。" +
  "申请或续期：https://commonchemistry.cas.org/api-overview";

export default function Login({
  users,
  canRegister,
  onDone,
}: {
  users: User[];
  canRegister: boolean;
  onDone: () => void;
}) {
  // 只有「一个账户都还没有」时才允许建号：第一个账户就是管理员，
  // 之后的子账号必须由管理员在「设置 → 账户」里创建。
  const [mode, setMode] = useState<"login" | "register">(
    users.length || !canRegister ? "login" : "register",
  );
  const [name, setName] = useState(users[0]?.name ?? "");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [found, setFound] = useState<{ name: string; password: string } | null>(null);
  // CAS API Key（到期后在登录页明文更新，校验通过自动 DPAPI 加密）
  const [casKey, setCasKey] = useState("");
  const [casBusy, setCasBusy] = useState(false);
  const [casErr, setCasErr] = useState<string | null>(null);
  const [casOk, setCasOk] = useState<string | null>(null);
  const [casMasked, setCasMasked] = useState<string>("");

  useEffect(() => {
    fetch("/api/cas-key/status", { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => { if (j?.masked) setCasMasked(j.masked); })
      .catch(() => undefined);
  }, []);

  const casFormatBad = casKey.trim().length > 0 && !CAS_KEY_RE.test(casKey.trim());

  const updateCasKey = async () => {
    const key = casKey.trim();
    if (!key || casFormatBad || casBusy) return;
    setCasBusy(true);
    setCasErr(null);
    setCasOk(null);
    try {
      const res = await fetch("/api/cas-key", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ key }),
      });
      const j = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(j.detail || `更新失败（HTTP ${res.status}）`);
      setCasKey("");
      setCasMasked(j.masked || casMasked);
      setCasOk(j.note || `校验通过，已加密保存（${j.masked || ""}）`);
    } catch (e) {
      setCasErr(e instanceof Error ? e.message : String(e));
    } finally {
      setCasBusy(false);
    }
  };

  const doRecover = async () => {
    setBusy(true);
    setErr(null);
    setFound(null);
    try {
      const res = await fetch("/api/auth/recover", {
        method: "POST",
        headers: { "X-ELN-Recover": "1" },
        credentials: "same-origin",
      });
      const j = await res.json();
      if (!res.ok) throw new Error(j.detail || "找回失败");
      const first = Object.entries(j.accounts as Record<string, string>)[0];
      if (!first) throw new Error("没有可找回的管理员账户");
      setFound({ name: first[0], password: first[1] });
      setName(first[0]);
      setPassword(first[1]);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      const path = mode === "login" ? "/api/auth/login" : "/api/auth/register";
      const res = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ name, password }),
      });
      if (!res.ok) {
        const text = await res.text();
        let msg = text || res.statusText;
        try {
          const j = JSON.parse(text);
          if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
        } catch {
          /* 原文 */
        }
        throw new Error(msg);
      }
      onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const canSubmit =
    name.trim().length >= 2 &&
    // 登录兼容此前创建的旧账户（6 位）；注册/新建账户按后端新策略至少 8 位
    password.length >= (mode === "login" ? 6 : 8) &&
    (mode === "login" || password === confirm);

  return (
    <div className="flex h-full items-center justify-center bg-canvas p-6">
      <div className="w-[380px] rounded-xl border border-line bg-surface p-7 shadow-[0_18px_48px_rgba(16,24,40,0.10)]">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-accent-soft text-accent ring-1 ring-accent-line">
            <FlaskConical size={18} strokeWidth={1.8} />
          </div>
          <div>
            <div className="text-[15px] font-medium tracking-tight">ELN 2.0</div>
            <div className="text-[11px] text-muted">电子实验记录本</div>
          </div>
        </div>

        <div className="mt-6 space-y-3">
          {mode === "login" && users.length > 0 ? (
            <label className="block">
              <span className="mb-1 block text-[11.5px] text-muted">账户</span>
              <select
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="h-9 w-full rounded-md border border-line bg-surface px-2 text-[13px] outline-none focus:border-accent-line"
              >
                {users.map((u) => (
                  <option key={u.id} value={u.name}>
                    {u.name}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <label className="block">
              <span className="mb-1 block text-[11.5px] text-muted">账户名</span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                autoFocus
                placeholder="至少 2 个字符"
                className="h-9 w-full rounded-md border border-line bg-surface px-2.5 text-[13px] outline-none focus:border-accent-line"
              />
            </label>
          )}

          <label className="block">
            <span className="mb-1 block text-[11.5px] text-muted">密码</span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && canSubmit) void submit();
              }}
              placeholder="至少 8 位"
              className="h-9 w-full rounded-md border border-line bg-surface px-2.5 text-[13px] outline-none focus:border-accent-line"
            />
          </label>

          {mode === "register" && (
            <label className="block">
              <span className="mb-1 block text-[11.5px] text-muted">再输一次</span>
              <input
                type="password"
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
                className="h-9 w-full rounded-md border border-line bg-surface px-2.5 text-[13px] outline-none focus:border-accent-line"
              />
            </label>
          )}

          {err && (
            <div className="rounded-md border border-red-200 bg-red-50 px-2.5 py-2 text-[11.5px] leading-5 text-red-700">
              {err}
            </div>
          )}

          <Button variant="primary" onClick={submit} disabled={!canSubmit || busy}>
            {busy && <Loader2 size={13} className="animate-spin" />}
            {mode === "login" ? "登录" : "创建管理员并进入"}
          </Button>

          <div className="border-t border-line pt-3" data-testid="login-cas-key-box">
            <div className="mb-1 flex items-center justify-between text-[11.5px]">
              <span className="flex items-center gap-1 text-muted">
                <KeyRound size={12} /> CAS API Key
              </span>
              {casMasked && (
                <span className="font-mono text-[10.5px] text-faint" title="当前生效的 Key（掩码）">
                  当前：{casMasked}
                </span>
              )}
            </div>
            <div className="flex gap-1.5">
              <input
                type="text"
                value={casKey}
                onChange={(e) => {
                  setCasKey(e.target.value);
                  setCasErr(null);
                  setCasOk(null);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !casFormatBad && !casBusy) void updateCasKey();
                }}
                placeholder="Key 到期后在此明文粘贴新 Key"
                data-testid="login-cas-key"
                className="h-8 min-w-0 flex-1 rounded-md border border-line bg-surface px-2.5 text-[12px] outline-none focus:border-accent-line"
              />
              <Button
                onClick={() => void updateCasKey()}
                disabled={!casKey.trim() || casFormatBad || casBusy}
                testId="login-cas-key-save"
                title="校验通过后自动本机加密保存"
              >
                {casBusy ? <Loader2 size={12} className="animate-spin" /> : <KeyRound size={12} />}
                更新 Key
              </Button>
            </div>
            {casErr ? (
              <div className="mt-1.5 text-[11px] leading-4 text-red-600" data-testid="login-cas-key-error">
                {casErr}
              </div>
            ) : casFormatBad ? (
              <div className="mt-1.5 text-[11px] leading-4 text-red-600" data-testid="login-cas-key-format">
                {CAS_FORMAT_HINT}
              </div>
            ) : casOk ? (
              <div className="mt-1.5 text-[11px] leading-4 text-emerald-700" data-testid="login-cas-key-ok">
                {casOk}
              </div>
            ) : (
              <div className="mt-1.5 text-[10.5px] leading-4 text-faint">
                明文输入，格式及官方校验通过后自动加密保存（仅本机当前用户可解）。
              </div>
            )}
          </div>

          {found && (
            <div className="rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-2 text-[11.5px] leading-5 text-emerald-800">
              已找回管理员「{found.name}」的密码，已填到上方，可直接登录。
            </div>
          )}

          <button
            onClick={() => void doRecover()}
            disabled={busy}
            className="w-full text-center text-[11.5px] text-accent hover:underline disabled:opacity-40"
            title="仅在这台电脑上可解出管理员密码（机器绑定加密）"
          >
            找回管理员密码
          </button>

          <button
            onClick={() => {
              if (!canRegister) return;
              setMode(mode === "login" ? "register" : "login");
              setErr(null);
              setPassword("");
              setConfirm("");
            }}
            className={
              "w-full text-center text-[11.5px] text-muted " +
              (canRegister ? "hover:text-accent" : "cursor-default")
            }
          >
            {!canRegister
              ? "没有账号？让管理员在「设置 → 账户」里添加"
              : mode === "login"
                ? "新建一个账户"
                : "已有账户，去登录"}
          </button>
        </div>

        <p className="mt-6 border-t border-line pt-3 text-[10.5px] leading-4 text-faint">
          登录一次免登录 15 天。每个账户一套独立的库与附件目录，这是使用层面的隔离。
          管理员密码可在「找回管理员密码」里仅本机解出（子账号只能重置）。
        </p>
      </div>
    </div>
  );
}
