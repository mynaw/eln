import React, { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Editor } from "ketcher-react";
import { StandaloneStructServiceProvider } from "ketcher-standalone";
import "ketcher-react/dist/index.css";

// 与 ELN 主界面同一 origin，靠 postMessage 通信：
//   父 → 子  {type:"eln:set",  data: molfile/smiles}
//   父 → 子  {type:"eln:get",  id}
//   子 → 父  {type:"eln:ready"} / {type:"eln:result", id, smiles, mol, rxn}
const provider = new StandaloneStructServiceProvider();

function App() {
  const ketcher = useRef(null);
  const [ready, setReady] = useState(false);

  const onInit = useCallback((k) => {
    ketcher.current = k;
    window.ketcher = k;                     // 同源时也可直接调用，调试方便
    setReady(true);
    window.parent?.postMessage({ type: "eln:ready" }, window.location.origin);
  }, []);

  useEffect(() => {
    const onMessage = async (ev) => {
      // 2026-12-18 审查修复：只接受同源消息
      if (ev.origin !== window.location.origin) return;
      const msg = ev.data;
      if (!msg || typeof msg !== "object") return;
      const k = ketcher.current;
      if (msg.type === "eln:set" && k) {
        // 不能对 molfile 做 trim：RDKit 生成的 molfile 第一行标题常是空行，
        // 去掉前导换行会让 Ketcher/Indigo 解析失败（"格式不支持"）。
        const text = typeof msg.data === "string" ? msg.data : "";
        if (!text.trim()) return;
        // Ketcher 3.18 没有 setReaction；setMolecule 自己能识别反应式 SMILES
        // 和 MOL/RXN 文本（实测 containsReaction=true、getRxn 有内容）。
        let ok = false;
        let err = "";
        try {
          await k.setMolecule(text);
          const smiles = await k.getSmiles();
          // 纯文字绘制没有 SMILES，但 root.nodes 里仍有 text 节点，也算载入成功，
          // 否则重新打开时会被误判为「空画板」而禁用保存。
          if (!smiles) {
            try {
              const parsed = JSON.parse(await k.getKet());
              ok = Boolean(parsed?.root?.nodes?.length);
            } catch (_) {
              ok = false;
            }
          } else {
            ok = true;
          }
        } catch (e) {
          err = String(e).slice(0, 160);
        }
        (ev.source || window.parent)?.postMessage(
          { type: "eln:set-result", id: msg.id, ok, err }, window.location.origin);
      } else if (msg.type === "eln:set-result-check" && k) {
        // 父界面可随时确认画板是否为空
        const smiles = await k.getSmiles().catch(() => "");
        (ev.source || window.parent)?.postMessage(
          { type: "eln:set-result-check", id: msg.id, empty: !smiles }, window.location.origin);
      } else if (msg.type === "eln:get" && k) {
        // Ketcher 的文字标注（时间/温度等）只存在于原生 KET 里，
        // molfile 和 rxn 都会丢掉，所以必须一并取回。
        const ket = await Promise.race([
          k.getKet().catch(() => ""),
          new Promise((r) => setTimeout(() => r(""), 4000)),
        ]);
        let svg = "";
        if (ket) {
          // SVG 快照让 ELN 详情/报告也能看到画板上的文字（渲染成矢量路径）。
          svg = await Promise.race([
            k.generateImage(ket, { outputFormat: "svg" })
              .then((b) => b.text())
              .catch(() => ""),
            new Promise((r) => setTimeout(() => r(""), 4000)),
          ]);
        }
        // PNG 快照作为 DOCX 位图兜底：老版本 Word 不认 svgBlip 时，
        // 位图里也要能看到画板上的文字。
        let png = "";
        if (ket) {
          png = await Promise.race([
            k.generateImage(ket, { outputFormat: "png" })
              .then((b) => new Promise((resolve, reject) => {
                const fr = new FileReader();
                fr.onload = () => resolve(String(fr.result || ""));
                fr.onerror = reject;
                fr.readAsDataURL(b);
              }))
              .catch(() => ""),
            new Promise((r) => setTimeout(() => r(""), 4000)),
          ]);
        }
        const rxn = await Promise.race([
          k.getRxn().catch(() => ""),
          new Promise((r) => setTimeout(() => r(""), 4000)),
        ]);
        const out = {
          type: "eln:result",
          id: msg.id,
          smiles: await k.getSmiles().catch(() => ""),
          mol: await k.getMolfile().catch(() => ""),
          rxn,
          ket,
          svg,
          png,
        };
        (ev.source || window.parent)?.postMessage(out, window.location.origin);
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);

  return (
    <div style={{ height: "100%" }} data-ready={ready ? "1" : "0"}>
      <Editor
        staticResourcesUrl="./"
        structServiceProvider={provider}
        onInit={onInit}
      />
    </div>
  );
}

createRoot(document.getElementById("root")).render(<App />);
