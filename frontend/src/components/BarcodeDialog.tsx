import { useEffect, useState } from "react";
import { Check, Copy, Download } from "lucide-react";
import { barcodeText } from "../api";
import { Dialog } from "../ui";

export default function BarcodeDialog({
  kind,
  id,
  title,
  onClose,
}: {
  kind: "sample" | "reaction";
  id: number;
  title: string;
  onClose: () => void;
}) {
  const url = `/api/barcode/${kind}/${id}?size=430`;
  const [text, setText] = useState<string>("");
  const [copied, setCopied] = useState(false);
  const [hasStruct, setHasStruct] = useState(true);

  useEffect(() => {
    void barcodeText(kind, id).then((r) => setText(r.text)).catch(() => {});
  }, [kind, id]);

  const copy = async () => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch { /* 忽略剪贴板权限错误 */ }
  };

  return (
    <Dialog title="标签码 / 二维码" subtitle={title} onClose={onClose} width="470px" compact
      footer={<>
        <button type="button" disabled={!text} onClick={() => void copy()}
          className="inline-flex items-center gap-1 rounded border border-line px-2.5 py-1.5 text-[12px] hover:bg-canvas disabled:opacity-40">
          {copied ? <Check size={12} className="text-emerald-600" /> : <Copy size={12} />}
          {copied ? "已复制" : "复制文本"}
        </button>
        <a href={url} download={`eln2-${kind}-${id}.svg`}
          className="inline-flex items-center gap-1 rounded border border-line px-2.5 py-1.5 text-[12px] hover:bg-canvas">
          <Download size={12} /> 下载 SVG
        </a>
        <button type="button" onClick={onClose}
          className="rounded bg-accent px-3 py-1.5 text-[12px] text-white">完成</button>
      </>}>
      <div className="flex flex-col items-center gap-2">
        <img data-testid="barcode-qr" src={url} alt="二维码"
          title={text || `扫码定位此${kind === "reaction" ? "反应" : "药剂"}`}
          className="aspect-square h-auto w-[420px] max-w-full rounded-md border border-line bg-white p-1" />
        <div className="flex w-full items-stretch gap-2">
          {hasStruct && (
            <img data-testid="barcode-structure"
              src={`/api/barcode/structure/${kind}/${id}.svg`}
              alt="2D 结构" onError={() => setHasStruct(false)}
              className="h-[108px] w-[170px] shrink-0 rounded-md border border-line bg-white object-contain p-1" />
          )}
          <div data-testid="barcode-text"
            className="flex-1 whitespace-pre-line break-words rounded-md bg-canvas px-2.5 py-1.5 text-[10.5px] leading-[17px] text-ink">
            {text || "载入中…"}
          </div>
        </div>
        <p className="text-center text-[10.5px] text-faint">
          扫码可读出以上文本与结构标识；在「扫码定位」粘贴含 ELN2-S-… / ELN2-R-… 的内容可直达记录。
        </p>
      </div>
    </Dialog>
  );
}
