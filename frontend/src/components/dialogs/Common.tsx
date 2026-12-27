import type { Collection } from "../../api";
import { useState } from "react";

export const num = (v: string): number | null => {
  const t = v.trim();
  if (t === "") return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
};

export function useSubmit(onDone: () => void) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setErr(null);
    try {
      await fn();
      onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return { busy, err, run };
}

export function ErrorLine({ err }: { err: string | null }) {
  if (!err) return null;
  return (
    <div className="col-span-2 rounded-md border border-red-200 bg-red-50 px-2.5 py-2 text-[11.5px] leading-5 text-red-700">
      {err}
    </div>
  );
}

export const collOptions = (collections: Collection[], selected?: number | null) => {
  const opts = [
    { value: "", label: "（默认集合）" },
    ...collections.map((c) => ({ value: String(c.id), label: c.name })),
  ];
  if (selected && !collections.some((c) => c.id === selected)) {
    opts.push({ value: String(selected), label: `集合 #${selected}` });
  }
  return opts;
};

// ---------------------------------------------------------------- 药剂

