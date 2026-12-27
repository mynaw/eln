import { Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import type { AuthUser, LabelPreset, PrintSettings } from "../api";
import { api } from "../api";
import { Button, Dialog } from "../ui";
import AccountPanel from "./AccountPanel";
import BackupPanel from "./BackupPanel";
import ExportPanel from "./ExportPanel";
import LogPanel from "./LogPanel";
import WebPanel from "./WebPanel";
import TimeZonePanel from "./TimeZonePanel";
import { FieldPicker, SizePicker } from "./LabelOptions";
import type { Collection } from "../api";
import type { Selection } from "../App";

type Tab = "print" | "display" | "account" | "export" | "backup" | "log" | "web";

export default function SettingsDialog({
  onClose,
  me,
  envLocked,
  onReload,
  sel,
  collections,
}: {
  onClose: () => void;
  me: AuthUser | null;
  envLocked: boolean;
  onReload: () => void;
  sel: Selection;
  collections: Collection[];
}) {
  const [tab, setTab] = useState<Tab>("print");
  const [s, setS] = useState<PrintSettings | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    api
      .printSettings()
      .then((v) => setS(v))
      .catch((e: unknown) => setErr(e instanceof Error ? e.message : String(e)));
  }, []);

  const toggleField = (key: string) => {
    if (!s) return;
    const has = s.fields.includes(key);
    setS({ ...s, fields: has ? s.fields.filter((x) => x !== key) : [...s.fields, key] });
  };

  const save = async () => {
    if (!s) return;
    setBusy(true);
    setErr(null);
    try {
      const next = await api.savePrintSettings(s);
      setS(next);
      setSaved(true);
      setTimeout(() => setSaved(false), 1800);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      title="设置"
      subtitle="打印与标签、显示时区、账户与管理员、导出与备份、网页访问；桌面端和网页端共用同一份数据"
      onClose={onClose}
      width={tab === "account" || tab === "log" ? "760px" : "620px"}
      footer={
        <>
          {tab === "print" && saved && (
            <span className="mr-auto text-[11.5px] text-emerald-600">已保存</span>
          )}
          <Button onClick={onClose}>关闭</Button>
          {tab === "print" && (
            <Button variant="primary" onClick={save} disabled={busy || !s}>
              {busy && <Loader2 size={12} className="animate-spin" />}
              保存设置
            </Button>
          )}
        </>
      }
    >
      <div className="mb-4 flex gap-1 border-b border-line">
        <TabButton active={tab === "print"} onClick={() => setTab("print")}>
          打印与标签
        </TabButton>
        <TabButton active={tab === "display"} onClick={() => setTab("display")}>
          显示
        </TabButton>
        <TabButton active={tab === "account"} onClick={() => setTab("account")}>
          账户
        </TabButton>
        <TabButton active={tab === "export"} onClick={() => setTab("export")}>
          导出
        </TabButton>
        <TabButton active={tab === "backup"} onClick={() => setTab("backup")}>
          备份
        </TabButton>
        {/* 【临时隐藏 2026-12-08】日志仍写入 data/app.log，排查时取消这两处注释即可恢复入口
        <TabButton active={tab === "log"} onClick={() => setTab("log")}>
          日志
        </TabButton>
        */}
        <TabButton active={tab === "web"} onClick={() => setTab("web")}>
          网页
        </TabButton>
      </div>

      {tab === "display" ? (
        <TimeZonePanel />
      ) : tab === "export" ? (
        <ExportPanel sel={sel} collections={collections} />
      ) : tab === "backup" ? (
        <BackupPanel />
      ) : /* 【临时隐藏 2026-12-08】取消注释恢复日志面板 */ false && tab === "log" ? (
        <LogPanel />
      ) : tab === "web" ? (
        <WebPanel />
      ) : tab === "account" ? (
        <AccountPanel me={me} envLocked={envLocked} onReload={onReload} />
      ) : !s ? (
        <div className="flex items-center gap-2 text-[12px] text-faint">
          <Loader2 size={13} className="animate-spin" /> 载入设置…
        </div>
      ) : (
        <div className="space-y-5">
          <section>
            <h3 className="mb-2 text-[12px] font-medium">标签尺寸</h3>
            <SizePicker
              value={s.preset}
              onChange={(p: LabelPreset) => setS({ ...s, preset: p })}
              customW={s.custom_w}
              customH={s.custom_h}
              onCustom={(w, h) => setS({ ...s, custom_w: w, custom_h: h })}
            />
          </section>

          <section className="grid grid-cols-2 gap-4">
            <label className="block">
              <span className="mb-1 block text-[11.5px] text-muted">每次打印份数</span>
              <input
                type="number"
                min={1}
                max={200}
                value={s.copies}
                onChange={(e) => setS({ ...s, copies: Math.max(1, Number(e.target.value) || 1) })}
                className="h-8 w-24 rounded-md border border-line px-2 text-[12.5px] outline-none focus:border-accent-line"
              />
            </label>
            <label className="flex items-center gap-2 self-end pb-1 text-[12px]">
              <input
                type="checkbox"
                checked={s.include_structure}
                onChange={(e) => setS({ ...s, include_structure: e.target.checked })}
              />
              标签上印结构式
            </label>
            <label className="col-span-2 flex items-center gap-2 text-[12px]">
              <input
                type="checkbox"
                checked={s.a4_structure}
                onChange={(e) => setS({ ...s, a4_structure: e.target.checked })}
              />
              A4 打印页带结构式
            </label>
          </section>

          <section>
            <h3 className="mb-2 text-[12px] font-medium">标签上打印的字段</h3>
            <FieldPicker value={s.fields} onToggle={toggleField} />
            <p className="mt-2 text-[10.5px] leading-4 text-faint">
              名称总是打印；字段太多会在小标签上被截断，建议 3–4 个。
            </p>
          </section>

          {err && <div className="text-[11.5px] text-red-600">{err}</div>}
        </div>
      )}
    </Dialog>
  );
}

function TabButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      className={
        "-mb-px border-b-2 px-3 py-1.5 text-[12.5px] transition-colors " +
        (active
          ? "border-accent font-medium text-accent"
          : "border-transparent text-muted hover:text-ink")
      }
    >
      {children}
    </button>
  );
}
