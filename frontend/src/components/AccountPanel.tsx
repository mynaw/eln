import { Loader2, Plus, ShieldCheck, Trash2, UserRound } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import type { AdminOverview, AuthUser } from "../api";
import { api } from "../api";
import { formatTimestamp } from "../timeutil";
import { Button } from "../ui";

const mb = (n: number) => (n >= 1024 ? `${(n / 1024).toFixed(2)} GB` : `${n.toFixed(1)} MB`);

export default function AccountPanel({
  me,
  envLocked,
  onReload,
}: {
  me: AuthUser | null;
  envLocked: boolean;
  onReload: () => void;
}) {
  if (!me) return <EnableAuth envLocked={envLocked} onReload={onReload} />;
  return (
    <div className="space-y-5">
      <MyAccount me={me} onReload={onReload} />
      {me.role === "admin" ? (
        <AdminUsers me={me} onReload={onReload} />
      ) : (
        <p className="rounded-lg border border-line bg-canvas/50 px-3 py-2 text-[11.5px] leading-5 text-muted">
          子账号的密码只能由管理员重置。需要加人、调空间或建新库，找管理员（
          {me.name} 之外的第一个账户）。
        </p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- 未开启

function EnableAuth({ envLocked, onReload }: { envLocked: boolean; onReload: () => void }) {
  const [name, setName] = useState("admin");
  const [pwd, setPwd] = useState("");
  const [pwd2, setPwd2] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const ok = name.trim().length >= 2 && pwd.length >= 8 && pwd === pwd2;

  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api.setAuthMode({ enabled: true, name: name.trim(), password: pwd });
      onReload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-line bg-canvas/50 px-3 py-2.5 text-[11.5px] leading-5 text-muted">
        现在是<strong className="text-ink">单用户模式</strong>：直接读写{" "}
        <code className="rounded bg-surface px-1">data\eln.db</code>，不登录、不做隔离。
        开启账户模式后，每人一套独立的库与附件目录，互不可见。
      </div>

      {envLocked ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11.5px] leading-5 text-amber-800">
          账户模式已被环境变量 <code>ELN_AUTH</code> 固定，这里的开关不生效。
          去掉环境变量（或设成 <code>ELN_AUTH=0</code>）后才能从界面切换。
        </div>
      ) : (
        <>
          <section>
            <h3 className="mb-2 text-[12px] font-medium">创建管理员</h3>
            <div className="grid grid-cols-3 gap-2">
              <Field label="管理员名称" value={name} onChange={setName} placeholder="admin" />
              <Field label="密码" value={pwd} onChange={setPwd} type="password" placeholder="至少 8 位" />
              <Field label="再输一次" value={pwd2} onChange={setPwd2} type="password" />
            </div>
            <p className="mt-2 text-[10.5px] leading-4 text-faint">
              第一个账户就是管理员，可以建子账号、重置密码、分配硬盘空间。
              密码只存不可逆哈希，丢了找不回来。
            </p>
          </section>

          {err && <div className="text-[11.5px] text-red-600">{err}</div>}

          <div className="flex items-center gap-2">
            <Button variant="primary" onClick={submit} disabled={!ok || busy}>
              {busy && <Loader2 size={12} className="animate-spin" />}
              <ShieldCheck size={12} />
              开启账户模式
            </Button>
            <span className="text-[10.5px] text-faint">开启后页面会刷新，用刚建的账号登录</span>
          </div>
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- 我的账户

function MyAccount({ me, onReload }: { me: AuthUser; onReload: () => void }) {
  const [open, setOpen] = useState(false);
  const [oldPwd, setOldPwd] = useState("");
  const [pwd, setPwd] = useState("");
  const [pwd2, setPwd2] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api.changePassword(oldPwd, pwd);
      await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
      onReload();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="rounded-lg border border-line px-3 py-2.5">
      <div className="flex items-center gap-2">
        <UserRound size={14} className="text-accent" />
        <span className="text-[12.5px] font-medium">{me.name}</span>
        <span
          className={
            "rounded px-1.5 py-0.5 text-[10px] " +
            (me.role === "admin" ? "bg-accent-soft text-accent" : "bg-canvas text-muted")
          }
        >
          {me.role === "admin" ? "管理员" : "子账号"}
        </span>
        <button
          onClick={() => setOpen((v) => !v)}
          className="ml-auto text-[11.5px] text-accent hover:underline"
        >
          {open ? "收起" : "改密码"}
        </button>
      </div>

      {open && (
        <div className="mt-3 space-y-2">
          <div className="grid grid-cols-3 gap-2">
            <Field label="原密码" value={oldPwd} onChange={setOldPwd} type="password" />
            <Field label="新密码" value={pwd} onChange={setPwd} type="password" placeholder="至少 8 位" />
            <Field label="再输一次" value={pwd2} onChange={setPwd2} type="password" />
          </div>
          {err && <div className="text-[11.5px] text-red-600">{err}</div>}
          <div className="flex items-center gap-2">
            <Button
              variant="primary"
              onClick={submit}
              disabled={busy || !oldPwd || pwd.length < 8 || pwd !== pwd2}
            >
              {busy && <Loader2 size={12} className="animate-spin" />}
              保存并重新登录
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- 管理员

function AdminUsers({ me, onReload }: { me: AuthUser; onReload: () => void }) {
  const [ov, setOv] = useState<AdminOverview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [pwdFor, setPwdFor] = useState<{ user: AuthUser; value: string } | null>(null);
  const [quotaFor, setQuotaFor] = useState<{ user: AuthUser; value: string } | null>(null);
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => {
    try {
      setOv(await api.adminOverview());
      setErr(null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const flash = (msg: string) => {
    setNote(msg);
    setTimeout(() => setNote(null), 2200);
  };

  const run = async (fn: () => Promise<unknown>, msg: string) => {
    try {
      await fn();
      await load();
      flash(msg);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const resetPwd = async () => {
    if (!pwdFor) return;
    if (pwdFor.value.length < 8) {
      setErr("密码至少 8 位");
      return;
    }
    setErr(null);
    try {
      const r = await api.adminPatchUser(pwdFor.user.id, { password: pwdFor.value });
      const target = pwdFor;
      setPwdFor(null);
      // 重置自己的密码后后端已撤销旧会话（relogin=true），必须回登录页；
      // 继续调用 load() 只会 401，并留下「已登录」的假象。
      if (r.relogin) {
        window.alert(`「${target.user.name}」的密码已重置，请用新密码重新登录。`);
        onReload();
        return;
      }
      await load();
      flash(`已重置「${target.user.name}」的密码`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  };

  const saveQuota = async () => {
    if (!quotaFor) return;
    const raw = quotaFor.value.trim();
    if (!raw) {
      setErr("配额要填 0 或正整数（MB）");
      return;
    }
    const n = Number(raw);
    if (!Number.isFinite(n) || n < 0) {
      setErr("配额要填 0 或正整数（MB）");
      return;
    }
    await run(() => api.adminPatchUser(quotaFor.user.id, { quota_mb: Math.round(n) }),
      `「${quotaFor.user.name}」的配额已更新`);
    setQuotaFor(null);
  };

  const remove = async (u: AuthUser) => {
    if (!window.confirm(`删除账户「${u.name}」？\n\n账号会被删除，但 data\\users\\${u.id} 里的实验数据会保留。`)) {
      return;
    }
    await run(() => api.adminDeleteUser(u.id), `已删除「${u.name}」`);
  };

  const disableAuth = async () => {
    if (!window.confirm(
      "关闭账户模式？\n\n关闭后不再要求登录，界面会切回单用户模式，直接读写 22_ELN 的库。\n" +
      "各账户的数据目录会原地保留，随时可以再打开。",
    )) return;
    await run(() => api.setAuthMode({ enabled: false }), "已关闭账户模式");
    onReload();
  };

  return (
    <section className="space-y-3">
      <div className="flex items-center gap-2">
        <h3 className="text-[12px] font-medium">账户</h3>
        {note && <span className="text-[11px] text-emerald-600">{note}</span>}
        <button onClick={() => void load()} className="ml-auto text-[11.5px] text-accent hover:underline">
          刷新
        </button>
        <button onClick={disableAuth} className="text-[11.5px] text-muted hover:text-red-600">
          关闭账户模式
        </button>
      </div>

      {pwdFor && (
        <div className="flex items-center gap-2 rounded-lg border border-accent-line bg-accent-soft/50 px-2.5 py-2">
          <span className="text-[11.5px] text-accent">为「{pwdFor.user.name}」设新密码</span>
          <input
            type="password"
            autoFocus
            value={pwdFor.value}
            onChange={(e) => setPwdFor({ ...pwdFor, value: e.target.value })}
            className="h-7 w-40 rounded border border-line bg-surface px-2 text-[12px] outline-none focus:border-accent-line"
          />
          <Button onClick={resetPwd} variant="primary">确定</Button>
          <Button onClick={() => setPwdFor(null)}>取消</Button>
        </div>
      )}

      {quotaFor && (
        <div className="flex items-center gap-2 rounded-lg border border-accent-line bg-accent-soft/50 px-2.5 py-2">
          <span className="text-[11.5px] text-accent">
            给「{quotaFor.user.name}」分配空间（MB，0 = 不限）
          </span>
          <input
            type="number"
            min={0}
            autoFocus
            value={quotaFor.value}
            onChange={(e) => setQuotaFor({ ...quotaFor, value: e.target.value })}
            className="h-7 w-24 rounded border border-line bg-surface px-2 text-[12px] tabular-nums outline-none focus:border-accent-line"
          />
          <Button onClick={saveQuota} variant="primary">确定</Button>
          <Button onClick={() => setQuotaFor(null)}>取消</Button>
        </div>
      )}

      <div className="overflow-hidden rounded-lg border border-line">
        <table className="w-full text-[11.5px]">
          <thead className="bg-canvas/70 text-faint">
            <tr>
              <th className="px-2.5 py-1.5 text-left font-normal">账户</th>
              <th className="px-2 py-1.5 text-left font-normal">创建</th>
              <th className="px-2 py-1.5 text-right font-normal">已用</th>
              <th className="px-2 py-1.5 text-right font-normal">配额 (MB)</th>
              <th className="px-2.5 py-1.5 text-right font-normal">操作</th>
            </tr>
          </thead>
          <tbody>
            {(ov?.users ?? []).map((u) => (
              <tr key={u.id} className="border-t border-line/70">
                <td className="px-2.5 py-1.5">
                  <span className="text-[12px] text-ink">{u.name}</span>
                  {u.role === "admin" && (
                    <span className="ml-1.5 rounded bg-accent-soft px-1 py-0.5 text-[9.5px] text-accent">
                      管理员
                    </span>
                  )}
                  {u.id === me.id && <span className="ml-1 text-[10px] text-faint">（我）</span>}
                </td>
                <td className="px-2 py-1.5 text-muted">{formatTimestamp(u.created) || "—"}</td>
                <td className="px-2 py-1.5 text-right tabular-nums text-muted">{mb(u.used_mb)}</td>
                <td className="px-2 py-1.5 text-right tabular-nums text-muted">
                  {u.quota_mb ? u.quota_mb : "不限"}
                </td>
                <td className="px-2.5 py-1.5">
                  <div className="flex justify-end gap-1">
                    <button
                      onClick={() => setPwdFor({ user: u, value: "" })}
                      className="rounded px-1.5 py-0.5 text-[11px] text-accent hover:bg-canvas"
                    >
                      重置密码
                    </button>
                    <button
                      onClick={() => setQuotaFor({ user: u, value: String(u.quota_mb || 0) })}
                      className="rounded px-1.5 py-0.5 text-[11px] text-muted hover:bg-canvas hover:text-ink"
                    >
                      空间
                    </button>
                    {u.id !== me.id && (
                      <button
                        onClick={() => void remove(u)}
                        className="rounded p-1 text-faint hover:bg-red-50 hover:text-red-600"
                        title="删除账户"
                      >
                        <Trash2 size={11} />
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {!ov && <tr><td colSpan={5} className="px-2.5 py-3 text-faint">载入…</td></tr>}
          </tbody>
        </table>
      </div>

      {adding ? (
        <NewUser
          onDone={() => {
            setAdding(false);
            void load();
            flash("已创建子账号");
          }}
          onCancel={() => setAdding(false)}
        />
      ) : (
        <button
          onClick={() => setAdding(true)}
          className="flex items-center gap-1 text-[11.5px] text-accent hover:underline"
        >
          <Plus size={12} />
          新建子账号
        </button>
      )}

      {err && <div className="text-[11.5px] text-red-600">{err}</div>}
      {ov && (
        <p className="text-[10.5px] leading-4 text-faint">
          数据目录：{ov.data_dir}　·　删账号不删数据，每个账户一套 eln.db + attachments。
        </p>
      )}
    </section>
  );
}

function NewUser({
  onDone,
  onCancel,
}: {
  onDone: () => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [pwd, setPwd] = useState("");
  const [quota, setQuota] = useState("0");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api.adminCreateUser({
        name: name.trim(),
        password: pwd,
        quota_mb: Math.max(0, Number(quota) || 0),
      });
      onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-lg border border-accent-line bg-accent-soft/40 px-3 py-2.5">
      <div className="grid grid-cols-3 gap-2">
        <Field label="子账号名" value={name} onChange={setName} />
        <Field label="密码" value={pwd} onChange={setPwd} type="password" placeholder="至少 8 位" />
        <Field label="空间 MB（0=不限）" value={quota} onChange={setQuota} type="number" />
      </div>
      <div className="mt-2 flex items-center gap-2">
        <Button
          variant="primary"
          onClick={submit}
          disabled={busy || name.trim().length < 2 || pwd.length < 8}
        >
          {busy && <Loader2 size={12} className="animate-spin" />}
          创建
        </Button>
        <Button onClick={onCancel}>取消</Button>
        {err && <span className="text-[11.5px] text-red-600">{err}</span>}
      </div>
    </div>
  );
}

function Field({
  label,
  value,
  onChange,
  type = "text",
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  type?: "text" | "password" | "number";
  placeholder?: string;
}) {
  return (
    <label className="block">
      <span className="mb-1 block text-[11px] text-muted">{label}</span>
      <input
        type={type}
        value={value}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)}
        className="h-7 w-full rounded-md border border-line bg-surface px-2 text-[12px] outline-none focus:border-accent-line"
      />
    </label>
  );
}
