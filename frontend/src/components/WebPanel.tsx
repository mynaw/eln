import { Copy, ExternalLink, Globe2, Loader2, Square, Wifi } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import type { WebStatus } from "../api";
import { api } from "../api";
import { Button } from "../ui";

/** 设置 → 网页：在当前程序里起一个 HTTP 服务，用浏览器 / 手机访问。 */
export default function WebPanel() {
  const [st, setSt] = useState<WebStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [lan, setLan] = useState(false);

  const refresh = useCallback(() => {
    api.webStatus().then(setSt).catch((e: unknown) =>
      setErr(e instanceof Error ? e.message : String(e)));
  }, []);

  useEffect(() => {
    refresh();
    const t = window.setInterval(refresh, 5000);   // 别处关掉服务时也能同步
    return () => window.clearInterval(t);
  }, [refresh]);

  const start = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api.webStart(lan);
      refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const stop = async () => {
    setBusy(true);
    setErr(null);
    try {
      await api.webStop();
      refresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    if (!st?.url) return;
    try {
      await navigator.clipboard.writeText(st.url);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setErr("复制失败，请手动选中地址复制");
    }
  };

  const running = !!st?.running;

  return (
    <div className="space-y-4 text-[12.5px]">
      <p className="text-faint">
        在当前程序里另起一个网页服务，用浏览器打开——有地址栏、可以多开标签页。
        关掉这里的开关即停止服务，不影响桌面窗口。
      </p>

      <div className="rounded-lg border border-line bg-panel px-4 py-3">
        <div className="flex items-center gap-2 font-medium">
          {running ? <Wifi size={15} className="text-emerald-600" /> : <Globe2 size={15} />}
          {running ? "网页服务运行中" : "网页服务未开启"}
        </div>
        {running && st?.url ? (
          <div className="mt-3 flex items-center gap-2">
            <a href={st.url} target="_blank" rel="noreferrer"
               className="min-w-0 flex-1 truncate rounded border border-line bg-subtle px-2.5 py-1.5 text-accent underline-offset-2 hover:underline">
              {st.url}
            </a>
            <Button title="复制地址" onClick={copy}><Copy size={13} /></Button>
            <a href={st.url} target="_blank" rel="noreferrer" title="在浏览器打开">
              <Button><ExternalLink size={13} /></Button>
            </a>
          </div>
        ) : null}
        {running && st?.host === "0.0.0.0" && (
          <p className="mt-2 text-[11.5px] text-faint">
            已开放局域网：上面就是本机 IP 地址，同一 WiFi 下的手机可直接打开（不要用 127.0.0.1），需用自己的账户登录。
          </p>
        )}
        {running && st?.host === "0.0.0.0" && (
          <p className="mt-2 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-2 text-[11.5px] leading-5 text-amber-800">
            {st.warning || "局域网模式是明文 HTTP：登录密码与 Cookie 在网络上不加密，只建议在可信内网使用；跨网络访问请用 HTTPS 反向代理。"}
          </p>
        )}
        <p className="mt-2 text-[11.5px] text-faint">
          账户模式：{st?.account_mode ? "已开启（访问需登录）" : "未开启（拿到地址的人可直接读写）"}
        </p>
      </div>

      {!running && (
        <div className="space-y-2">
          <label className="flex items-start gap-2.5 rounded-lg border border-line px-3 py-2.5">
            <input type="radio" name="web-scope" checked={!lan} onChange={() => setLan(false)}
                   className="mt-0.5" />
            <span>
              <span className="font-medium">仅本机访问</span>
              <span className="ml-2 text-[11.5px] text-faint">最安全，只有这台电脑能打开</span>
            </span>
          </label>
          <label className="flex items-start gap-2.5 rounded-lg border border-line px-3 py-2.5">
            <input type="radio" name="web-scope" checked={lan} onChange={() => setLan(true)}
                   className="mt-0.5" />
            <span>
              <span className="font-medium">允许局域网访问</span>
              <span className="ml-2 text-[11.5px] text-faint">手机 / 其他电脑可访问，需账户登录</span>
            </span>
          </label>
          {lan && (
            <p className="rounded-md border border-amber-200 bg-amber-50 px-2.5 py-2 text-[11.5px] leading-5 text-amber-800">
              注意：局域网模式走明文 HTTP，密码与登录 Cookie 在网络上不加密，只建议在可信内网使用；
              跨网络访问请在本机启动后用 HTTPS 反向代理暴露，不要在公网直接开放此端口。
            </p>
          )}
        </div>
      )}

      {err && <p className="text-[11.5px] text-red-600">{err}</p>}
      {copied && <p className="text-[11.5px] text-emerald-600">地址已复制</p>}

      <div className="flex gap-2">
        {running ? (
          <Button variant="primary" onClick={stop} disabled={busy}>
            {busy ? <Loader2 size={12} className="animate-spin" /> : <Square size={12} />}
            关闭网页服务
          </Button>
        ) : (
          <Button variant="primary" onClick={start} disabled={busy || !st}>
            {busy ? <Loader2 size={12} className="animate-spin" /> : <Globe2 size={12} />}
            开启网页
          </Button>
        )}
      </div>
    </div>
  );
}
