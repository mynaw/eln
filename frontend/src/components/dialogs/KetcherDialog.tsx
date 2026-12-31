import { api } from "../../api";
import { Button, Dialog } from "../../ui";
import { Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export function KetcherDialog(props: {
  sid?: number;
  ownerType?: "sample" | "reaction";
  ownerId?: number;
  drawingId?: number;
  initial?: string;
  onClose: () => void;
  onSaved: (msg?: string) => void;
}) {
  const { sid, ownerType, ownerId, drawingId, initial, onClose, onSaved } = props;
  const isDrawing = !sid;
  const frame = useRef<HTMLIFrameElement | null>(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [loadingExisting, setLoadingExisting] = useState(false);
  // saveResult 在 useEffect([]) 里注册，闭包捕获首帧的 loadFailed 恒为 false；
  // 用 ref 镜像最新值，让「载入失败禁止保存」的保护真正生效。
  const loadFailedRef = useRef(false);
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const setLoadFailedBoth = (v: boolean) => { loadFailedRef.current = v; setLoadFailed(v); };
  const pending = useRef<number | null>(null);

  const saveResult = async (smiles: string, mol: string, rxn: string, ket: string, svg: string, png: string) => {
    setBusy(true);
    setErr(null);
    try {
      // 载入失败时禁止保存（原图可能没进画板，保存会覆盖）。
      // 注意：允许主动清空结构后再保存（合法用例），所以不笼统禁止空板。
      if (loadFailedRef.current) throw new Error("原图没能载入画板，已阻止保存以免覆盖");
      if (isDrawing) {
        if (!ownerType || !ownerId) throw new Error("缺少归属记录");
        const kind = rxn.trim() ? "scheme" : "structure";
        const data = rxn || mol;
        const title = kind === "scheme" ? "反应式" : "结构";
        if (drawingId) await api.patchDrawing(drawingId, { kind, data, smiles, ket, svg, png });
        else await api.addDrawing({ owner_type: ownerType, owner_id: ownerId, kind, data, smiles, ket, svg, png, title });
        let note = drawingId ? "绘制已更新" : "已添加绘制";
        // 画反应式保存后，自动在「反应组成」建反应物/产物并填摩尔质量（幂等，不动手动组分）。
        // 失败只提示，不影响绘制已保存的结果。
        if (kind === "scheme" && ownerType === "reaction"
            && smiles.trim().split(">").length === 3) {
          try {
            const r = await api.autoComponentsFromScheme(ownerId, smiles);
            note += r.added ? `，已自动加入 ${r.added} 个组分并填入摩尔质量` : "，反应物/产物已在组成中";
            if (r.removed) note += `，清理了 ${r.removed} 个旧的自动组分`;
            if (r.matched_by_order && r.matched_by_order.length) {
              const pairs = r.matched_by_order.map(
                (m) => `${m.ref_code}↔MW ${m.mw}`).join("、");
              note += `，按序对应手填编号：${pairs}（请核对顺序）`;
            }
            if (r.invalid && r.invalid.length) {
              note += `；有 ${r.invalid.length} 个片段无法解析：${r.invalid.slice(0, 3).join("、")}`;
            }
            if (r.warnings && r.warnings.length) {
              note += `；${r.warnings.join("；")}`;
            }
          } catch (e) {
            note += "，但自动填组分失败（" + (e instanceof Error ? e.message : "可手动添加") + "）";
          }
        }
        onSaved(note);
      } else {
        await api.setStructure(sid as number, mol || smiles);
        onSaved("结构已更新");
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    const onMsg = (ev: MessageEvent) => {
      // 2026-12-18 审查修复：只接受同源且来自本 iframe 的消息
      if (ev.origin !== window.location.origin) return;
      if (frame.current && ev.source !== frame.current.contentWindow) return;
      const d = ev.data;
      if (!d || typeof d !== "object") return;
      if (d.type === "eln:ready") setReady(true);
      if (d.type === "eln:set-result" && d.id === 5) {
        setLoadingExisting(false);
        if (!d.ok) {
          setLoadFailedBoth(true);
          setErr("原图没能载入画板（" + String(d.err || "格式不支持") + "），已禁止保存以免覆盖。请取消后重试。");
        }
      }
      if (d.type === "eln:result" && d.id === 1) {
        pending.current = null;
        void saveResult(String(d.smiles || ""), String(d.mol || ""), String(d.rxn || ""),
          String(d.ket || ""), String(d.svg || ""), String(d.png || ""));
      }
    };
    window.addEventListener("message", onMsg);
    return () => {
      window.removeEventListener("message", onMsg);
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 载入现有结构 / 反应式
  useEffect(() => {
    if (!ready) return;
    let cancelled = false;
    if (isDrawing) {
      if (initial) {
        setLoadFailedBoth(false);
        setErr(null);
        setLoadingExisting(true);
        frame.current?.contentWindow?.postMessage({ type: "eln:set", id: 5, data: initial }, window.location.origin);
      } else {
        setLoadingExisting(false);
      }
      return () => { cancelled = true; };
    }
    setLoadFailedBoth(false);
    setErr(null);
    setLoadingExisting(true);
    fetch(`/api/samples/${sid}/molfile`)
      .then((r) => {
        if (!r.ok) throw new Error(`读取原结构失败（HTTP ${r.status}）`);
        return r.json();
      })
      .then((d: { molfile?: string; smiles?: string }) => {
        if (cancelled) return;
        const data = d.molfile || d.smiles || "";
        if (data) {
          // 与绘制模式共用 id=5 的载入结果回执；否则 Ketcher 失败时父窗口收不到通知
          frame.current?.contentWindow?.postMessage({ type: "eln:set", id: 5, data }, window.location.origin);
        } else {
          setLoadingExisting(false);
        }
      })
      .catch((e) => {
        if (cancelled) return;
        setLoadingExisting(false);
        setLoadFailedBoth(true);
        setErr("原结构读取失败（" + (e instanceof Error ? e.message : "网络错误") + "），已禁止保存以免覆盖。");
      });
    return () => { cancelled = true; };
  }, [ready, sid, initial, isDrawing]);

  const requestSave = () => {
    setBusy(true);
    pending.current = 1;
    frame.current?.contentWindow?.postMessage({ type: "eln:get", id: 1 }, window.location.origin);
    if (timeoutRef.current) clearTimeout(timeoutRef.current);
    timeoutRef.current = setTimeout(() => {
      if (pending.current) {
        pending.current = null;
        setBusy(false);
        setErr("编辑器没有响应，可能还在加载");
      }
    }, 4000);
  };

  return (
    <Dialog
      title={isDrawing ? "Ketcher 绘制" : "Ketcher 结构编辑器"}
      subtitle={
        isDrawing
          ? "可以画单个结构，也可以画带箭头的反应式；保存后进入「绘制」区"
          : "画完点保存，会覆盖该药剂的结构并重算分子式/分子量"
      }
      onClose={onClose}
      busy={busy}
      width="1080px"
      footer={
        <>
          {err && <span className="mr-auto text-[11.5px] text-red-600">{err}</span>}
          <Button onClick={onClose} disabled={busy}>取消</Button>
          <Button variant="primary" onClick={requestSave} disabled={busy || !ready || loadingExisting || loadFailed}>
            {busy && <Loader2 size={13} className="animate-spin" />}
            {ready ? (isDrawing ? "保存绘制" : "保存结构") : "载入编辑器…"}
          </Button>
        </>
      }
    >
      <div className="h-[560px] overflow-hidden rounded-lg border border-line bg-white">
        <iframe
          ref={frame}
          src="/ketcher/index.html"
          title="Ketcher"
          className="h-full w-full"
        />
      </div>
    </Dialog>
  );
}
