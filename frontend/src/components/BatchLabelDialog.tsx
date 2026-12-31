import { ExternalLink, Loader2, Printer } from "lucide-react";
import { useEffect, useState } from "react";
import type { LabelOptions as Opts, LabelPair, LabelPlan } from "../api";
import { api, labelsPlan, labelsUrl, viewTicketUrls } from "../api";
import { Button, Dialog } from "../ui";
import { FieldPicker, SizePicker } from "./LabelOptions";

export type BatchItem = LabelPair & { name: string };

export default function BatchLabelDialog({
  items,
  onClose,
}: {
  items: BatchItem[];
  onClose: () => void;
}) {
  const [opts, setOpts] = useState<Opts | null>(null);
  const [plan, setPlan] = useState<LabelPlan | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [ticket, setTicket] = useState<{ base: string; url: string } | null>(null);

  // 初值取设置里的尺寸/份数/字段，改动只作用于这一次打印（不写回设置）
  useEffect(() => {
    api
      .printSettings()
      .then((s) =>
        setOpts({
          preset: s.preset,
          copies: s.copies,
          fields: s.fields,
          structure: s.include_structure,
          customW: s.custom_w,
          customH: s.custom_h,
        }),
      )
      .catch((e: unknown) => setErr(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  }, []);

  const sig = opts ? JSON.stringify(opts) : "";
  useEffect(() => {
    if (!opts) return;
    let alive = true;
    labelsPlan(items.length, opts)
      .then((p) => {
        if (!alive) return;
        setPlan(p);
        setErr(null);
      })
      .catch((e: unknown) => {
        if (!alive) return;
        setPlan(null);
        setErr(e instanceof Error ? e.message : String(e));
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sig, items.length]);

  const pairs: LabelPair[] = items.map((x) => ({ kind: x.kind, id: x.id }));
  const canGenerate = Boolean(opts && plan && plan.labels > 0 && !plan.over_limit && !err);
  const baseUrl = opts ? labelsUrl(pairs, opts) : "";

  // 桌面壳会在系统浏览器新标签打开标签 PDF，需预取短时票据以带过登录校验
  useEffect(() => {
    if (!baseUrl) return;
    let alive = true;
    const refresh = () => {
      void viewTicketUrls([baseUrl]).then((m) => {
        if (alive) setTicket({ base: baseUrl, url: m[baseUrl] || baseUrl });
      });
    };
    refresh();
    const timer = window.setInterval(refresh, 240_000);
    const onFocus = () => refresh();
    window.addEventListener("focus", onFocus);
    return () => {
      alive = false;
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [baseUrl]);

  const generate = () => {
    if (!opts || !canGenerate) return;
    window.open(ticket?.base === baseUrl ? ticket.url : baseUrl, "_blank", "noopener");
  };

  const toggleField = (key: string) => {
    if (!opts) return;
    const has = opts.fields.includes(key);
    setOpts({
      ...opts,
      fields: has ? opts.fields.filter((x) => x !== key) : [...opts.fields, key],
    });
  };

  return (
    <Dialog
      title="批量打印标签"
      subtitle={`${items.length} 条记录；尺寸与字段默认取自设置，改动只影响这一次`}
      onClose={onClose}
      width="620px"
      footer={
        <>
          {err && <span className="mr-auto text-[11.5px] text-red-600">{err}</span>}
          {!err && plan && (
            <span className="mr-auto text-[11.5px] text-muted">
              共 <b className="tabular-nums text-ink">{plan.labels}</b> 张
              {plan.per_page > 1 ? ` · ${plan.pages} 页（每页 ${plan.per_page} 格）` : ` · ${plan.pages} 页`}
            </span>
          )}
          <Button onClick={onClose}>取消</Button>
          <Button variant="primary" onClick={generate} disabled={!canGenerate}>
            <Printer size={12} />
            生成 PDF
          </Button>
        </>
      }
    >
      {loading || !opts ? (
        <div className="flex items-center gap-2 text-[12px] text-faint">
          <Loader2 size={13} className="animate-spin" /> 载入设置…
        </div>
      ) : (
        <div className="space-y-5">
          <section>
            <h3 className="mb-2 text-[12px] font-medium">记录</h3>
            <div className="max-h-32 overflow-y-auto rounded-lg border border-line bg-canvas/40 px-3 py-2">
              {items.slice(0, 40).map((x) => (
                <div key={`${x.kind}-${x.id}`} className="flex items-baseline gap-2 py-0.5">
                  <span className="shrink-0 rounded bg-surface px-1 text-[10px] text-muted">
                    {x.kind === "sample" ? "药剂" : "反应"}
                  </span>
                  <span className="truncate text-[12px]">{x.name}</span>
                </div>
              ))}
              {items.length > 40 && (
                <div className="pt-1 text-[11px] text-faint">… 另有 {items.length - 40} 条</div>
              )}
            </div>
          </section>

          <section>
            <h3 className="mb-2 text-[12px] font-medium">标签尺寸</h3>
            <SizePicker
              value={opts.preset}
              onChange={(p) => setOpts({ ...opts, preset: p })}
              customW={opts.customW ?? 60}
              customH={opts.customH ?? 30}
              onCustom={(w, h) => setOpts({ ...opts, customW: w, customH: h })}
            />
          </section>

          <section className="grid grid-cols-2 gap-4">
            <label className="block">
              <span className="mb-1 block text-[11.5px] text-muted">每条记录份数</span>
              <input
                type="number"
                min={1}
                max={200}
                value={opts.copies}
                onChange={(e) =>
                  setOpts({ ...opts, copies: Math.max(1, Number(e.target.value) || 1) })
                }
                className="h-8 w-24 rounded-md border border-line px-2 text-[12.5px] outline-none focus:border-accent-line"
              />
            </label>
            <label className="flex items-center gap-2 self-end pb-1 text-[12px]">
              <input
                type="checkbox"
                checked={opts.structure}
                onChange={(e) => setOpts({ ...opts, structure: e.target.checked })}
              />
              印结构式（慢一些）
            </label>
          </section>

          <section>
            <h3 className="mb-2 text-[12px] font-medium">打印字段</h3>
            <FieldPicker value={opts.fields} onToggle={toggleField} />
          </section>

          <p className="flex items-center gap-1 text-[10.5px] leading-4 text-faint">
            <ExternalLink size={11} />
            PDF 会在新标签页打开；没有反应就是被浏览器拦了弹窗，允许后重试。
          </p>
        </div>
      )}
    </Dialog>
  );
}
