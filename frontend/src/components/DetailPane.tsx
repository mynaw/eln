import type { ReactNode } from "react";
import type { Selection } from "../App";
import { ApiError, api, parseRoles, smilesUrl, structureUrl } from "../api";
import { GHS_SIGNALS, CONTROL_TYPES, ICH_SOLVENT_CLASSES, formatGhsCodes } from "../standards";
import ConsumeDialog from "./ConsumeDialog";
// 【临时隐藏 2026-12-30】标签码功能已注释，入口已删除；恢复时取消此处与本文件其余注释
// // import BarcodeDialog from "./BarcodeDialog";
import SendSampleDialog from "./SendSampleDialog";
import { formatTimestamp } from "../timeutil";
import type { Block, Collection, Component, Drawing, ReactionDetail, SampleDetail } from "../api";
import { Button } from "../ui";
import { BlockDialog, ComponentDialog, EditReactionDialog, EditSampleDialog, KetcherDialog } from "./EditDialogs";
import EffectsDialog from "./EffectsDialog";
import { VersionsDialog } from "./ExtraDialogs";
import PolarityDialog from "./PolarityDialog";
import SignatureDialog, { SignatureBadge, useSignature } from "./SignaturePanel";
import TemplateManagerDialog from "./TemplateManagerDialog";
import { AttachmentsSection } from "./detail/AttachmentsSection";
import { BlocksSection } from "./detail/BlocksSection";
import { Components } from "./detail/ComponentsSection";
import { ExportMenu } from "./detail/ExportMenu";
import { ReactionHead, SampleHead } from "./detail/Headers";
import { Card, Field, FootNote, InlineField, Skeleton } from "./detail/Primitives";
import { ReactionNote } from "./detail/ReactionNote";
import { RouteCard, SameReactionCard } from "./detail/RouteCards";
import { TagsBar } from "./detail/TagsBar";
import { Beaker, Clock, Send, FileCheck2, FlaskConical, GitBranch, Lock, LockOpen, Pencil, Plus, Trash2, Zap } from "lucide-react";
import { useEffect, useRef, useState } from "react";

// 打开这些对话框期间视为「未保存」，关闭/保存成功后恢复「已保存」
const EDIT_DIALOGS = new Set([
  "edit", "component", "block-add", "template-manager", "drawing",
  "sign", "unlock", "ketcher",
]);

/**
 * 解析反应式 SMILES：支持两段 `反应物>>产物` 与三段 `反应物>试剂>产物`
 * （Ketcher 中间试剂槽常带占位 `*`，形如 `A>*>B`）。不是反应式返回 null。
 */
function schemeParts(smiles?: string | null): [string, string] | null {
  const parts = (smiles ?? "").split(">");
  return parts.length === 3 ? [parts[0], parts[2]] : null;
}

type Props = {
  sel: Selection;
  collections: Collection[];
  sampleLibs?: Collection[];
  version: number;
  onChanged: () => void;
  onBack: () => void;
};

export default function DetailPane({ sel, collections, sampleLibs = [], version, onChanged, onBack }: Props) {
  const [sendOpen, setSendOpen] = useState(false);
  // const [barcodeOpen, setBarcodeOpen] = useState(false);
  const [detail, setDetail] = useState<SampleDetail | ReactionDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [dialog, setDialog] = useState<
    | "edit"
    | "ketcher"
    | "component"
    | "block-add"
    | "versions"
    | "drawing"
    | "effects"
    | "polarity"
    | "sign"
    | "unlock"
    | "template-manager"
    | null
  >(null);
  const [drawingEdit, setDrawingEdit] = useState<{ id?: number; data: string } | null>(null);
  const [editBlock, setEditBlock] = useState<Block | null>(null);
  const [editComp, setEditComp] = useState<Component | null>(null);
  const [inlineDirty, setInlineDirty] = useState(false);
  const fileInput = useRef<HTMLInputElement | null>(null);

  const kind = sel?.kind;
  const id = sel?.id;
  // 签名状态（独立 hook，后续功能可直接复用）
  const sig = useSignature(kind === "reaction" ? "reaction" : "sample", id ?? 0, version);
  const signed = !!sig.status?.signed;

  useEffect(() => {
    if (!sel || !kind || !id) {
      setDetail(null);
      setError(null);
      setErrorStatus(null);
      setInlineDirty(false);
      return;
    }
    setInlineDirty(false);
    // 切换记录（尤其是跨类型但 id 相同，如药剂 #1 → 反应 #1）时立即丢弃旧详情，
    // 不能在加载新请求期间继续显示上一条记录及其操作按钮。
    setDetail((prev) =>
      prev && (prev.kind !== kind || prev.record.id !== id) ? null : prev,
    );
    const ac = new AbortController();
    setError(null);
    setErrorStatus(null);
    api
      .detail(kind, id, ac.signal)
      .then((d) => {
        setDetail(d);
        setError(null);
        setErrorStatus(null);
      })
      .catch((e: unknown) => {
        if (e instanceof DOMException && e.name === "AbortError") return;
        setErrorStatus(e instanceof ApiError ? e.status : null);
        setError(e instanceof Error ? e.message : String(e));
      });
    return () => ac.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, id, version]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 2400);
    return () => clearTimeout(t);
  }, [toast]);

  const after = (msg?: string) => {
    if (msg) setToast(msg);
    setDialog(null);
    setEditBlock(null);
    setEditComp(null);
    setDrawingEdit(null);
    onChanged();
  };

  if (!sel) {
    return (
      <main className="flex flex-1 items-center justify-center text-[12.5px] text-faint">
        从左侧选择一条记录
      </main>
    );
  }

  if (error) {
    const missing = errorStatus === 404;
    return (
      <main className="flex flex-1 items-center justify-center p-6">
        <div className="w-full max-w-md rounded-xl border border-amber-200 bg-amber-50 p-5 text-center text-[12.5px] text-amber-800">
          <div className="text-[13px] font-medium">
            {missing ? "记录不存在" : "读取失败"}
          </div>
          <p className="mt-1.5 leading-5">
            {missing ? "这条记录可能已被删除，或链接中的编号有误。" : error}
          </p>
          <div className="mt-4 flex items-center justify-center gap-2">
            <Button onClick={onBack}>返回列表</Button>
            {!missing && <Button onClick={onChanged}>重试</Button>}
          </div>
        </div>
      </main>
    );
  }

  if (!detail || detail.kind !== sel.kind || detail.record.id !== sel.id) {
    return (
      <main className="flex-1 overflow-hidden p-6">
        <Skeleton />
      </main>
    );
  }

  const locked = !!detail.record.locked;
  // 库级锁定（含存量 parent_id 祖先链）：库锁定时单条解锁/分支必须先在侧栏解锁本库。
  const recordLibLocked = (() => {
    const libs = detail.kind === "sample" ? sampleLibs : collections;
    let cid = detail.record.collection_id ?? null;
    const seen = new Set<number>();
    while (cid != null && !seen.has(cid)) {
      seen.add(cid);
      const c = libs.find((x) => x.id === cid);
      if (!c) return false;
      if (c.locked) return true;
      cid = c.parent_id;
    }
    return false;
  })();

  const onDelete = async () => {
    const name = detail.kind === "sample" ? detail.record.name : detail.record.title;
    if (
      !window.confirm(
        `彻底删除「${name}」？附件与笔记的登记会一起删除，磁盘上的文件保留；此操作不可恢复。`,
      )
    )
      return;
    try {
      if (detail.kind === "sample") await api.deleteSample(detail.record.id);
      else await api.deleteReaction(detail.record.id);
      after("已删除");
      // 当前记录已不存在：清掉选中态，让列表自动落到下一条；空库则直接回空态，
      // 而不是继续显示已删记录的 #/sample/{id} 和「记录不存在」。
      onBack();
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  };

  const onBranch = async () => {
    if (detail.kind !== "reaction") return;
    if (recordLibLocked) {
      setToast("该库已锁定，请先在侧栏解锁本库再分支");
      return;
    }
    const src = detail.record.code || detail.record.title;
    if (!window.confirm(
      `以当前反应「${src}」为新实验分支？\n` +
      `会自动复制组分、结构图、笔记和附件，并生成新编号（如 7-56-2）。`
    )) return;
    try {
      const r = await api.branchReaction(detail.record.id);
      // 跳到新分支详情
      window.location.hash = `#/reaction/${r.id}`;
      setToast(`已创建分支 ${r.code}（${r.components} 组分 / ${r.drawings} 图 / ${r.blocks} 笔记）`);
      onChanged();
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  };

  const onToggleLock = async () => {
    if (recordLibLocked) {
      setToast("该库已锁定，请先在侧栏解锁本库");
      return;
    }
    // 已签名：解锁必须走归档密码，弹专用对话框
    if (signed) { setDialog("unlock"); return; }
    try {
      const r = await api.setLock(detail.kind, detail.record.id, !locked);
      after(r.locked ? "已定稿，记录锁定" : "已解锁");
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  };

  const ATTACH_LIMIT_BYTES = 64 * 1024 * 1024;

  const onUpload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    let uploaded = 0;
    let cancelled = 0;
    try {
      for (const f of Array.from(files)) {
        let authToken: string | undefined;
        if (f.size > ATTACH_LIMIT_BYTES) {
          const mb = (f.size / 1048576).toFixed(1);
          const ok = window.confirm(
            `文件「${f.name}」大小 ${mb} MB，超过 64 MB 上限。\n\n` +
              "是否授权本次上传？授权仅本次有效，下次上传仍需重新确认（可重复授权）。"
          );
          if (!ok) {
            cancelled += 1;
            continue;
          }
          const auth = await api.authorizeAttachment({
            owner_type: detail.kind,
            owner_id: detail.record.id,
            name: f.name,
            size: f.size,
          });
          authToken = auth.token;
        }
        // 大文件走流式 multipart（不整体读成 base64）；小文件也统一走流式。
        await api.uploadAttachmentStream({
          owner_type: detail.kind,
          owner_id: detail.record.id,
          name: f.name,
          file: f,
          ...(authToken ? { auth_token: authToken } : {}),
        });
        uploaded += 1;
      }
      if (uploaded > 0) {
        after(`已上传 ${uploaded} 个附件${cancelled ? `（取消 ${cancelled} 个）` : ""}`);
      } else if (cancelled > 0) {
        setToast("已取消上传超过 64 MB 的文件");
      }
    } catch (e) {
      if (uploaded > 0) after(`已上传 ${uploaded} 个附件`);
      setToast(e instanceof Error ? e.message : String(e));
    }
    if (fileInput.current) fileInput.current.value = "";
  };

  const removeAttachment = async (aid: number, title: string) => {
    if (!window.confirm(`移除附件「${title}」？只删登记，磁盘上的文件保留。`)) return;
    try {
      await api.deleteAttachment(aid);
      after("已移除登记");
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  };

  const recalc = async (cid: number) => {
    if (detail.kind !== "reaction") return;
    try {
      const r = await api.recalc(detail.record.id, cid, "amount");
      setToast(r.note || (r.changed ? `已重算 ${r.changed} 行用量` : "没有需要更新的行"));
      onChanged();
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  };

  // 按当量重算单行用量（改摩尔质量后调用：基准摩尔量 × 该行当量）
  const recalcEquiv = async (cid: number) => {
    if (detail.kind !== "reaction") return;
    try {
      const r = await api.recalc(detail.record.id, cid, "equiv");
      setToast(r.note || (r.changed ? "已按新摩尔质量重算用量" : "用量无需更新"));
      onChanged();
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  };

  const insertTemplate = async (content: string) => {
    if (detail.kind !== "reaction") return;
    if (locked) {                       // 定稿/归档锁定：明确提示而不是静默无反应
      setToast("该反应已定稿，不能插入操作模板");
      return;
    }
    // 「操作记录」是笔记块区，模板内容作为文本块追加到末尾；
    // procedure 字段现在叫「操作摘要」，只读展示在反应正文顶部。
    try {
      await api.addBlock({
        owner_type: "reaction",
        owner_id: detail.record.id,
        kind: "text",
        content: { md: content },
      });
      after("模板已插入");
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  };

  const removeComponent = async (cid: number) => {
    if (!window.confirm("删除这个组分？")) return;
    try {
      await api.deleteComponent(cid);
      after("已删除组分");
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  };

  const openDrawing = async (d: Drawing) => {
    try {
      const full = await api.getDrawing(d.id);
      // 老绘制（从 22_ELN 迁移）的 data 是自有 JSON，Ketcher 不认；
      // 改用 smiles 载入（反应式 SMILES 含 >>，桥接会走 setReaction）。
      // 文字标注（时间/温度等）只保存在 KET 中，molfile/rxn 会丢，
      // 所以回载优先用 ket；老绘制没有 ket 时仍退回 data/smiles。
      let data = full.ket || full.data || "";
      if (!data || (data.trimStart().startsWith("{") && !data.includes('"ket_version"'))) {
        data = full.smiles || "";
      }
      setDrawingEdit({ id: d.id, data });
      setDialog("drawing");
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  };

  const removeDrawing = async (did: number) => {
    if (!window.confirm("删除这张绘制？")) return;
    try {
      await api.deleteDrawing(did);
      after("已删除绘制");
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  };

  const removeBlock = async (bid: number) => {
    if (!window.confirm("删除这个笔记块？")) return;
    try {
      await api.deleteBlock(bid);
      after("已删除笔记块");
    } catch (e) {
      setToast(e instanceof Error ? e.message : String(e));
    }
  };

  // editBlock 是「编辑已有笔记块」时单独持有的状态（不经过 dialog），也必须计入未保存红点
  const dirty = inlineDirty || !!editBlock || (!!dialog && EDIT_DIALOGS.has(dialog));

  return (
    <main className="@container relative min-w-0 flex-1 overflow-y-auto">
      <div className="mx-auto max-w-[900px] px-6 pb-20 pt-5">
        <div className="flex flex-col gap-2 @[860px]:flex-row @[860px]:items-start">
          <div className="min-w-0 flex-1">
            {detail.kind === "sample"
              ? <SampleHead d={detail} dirty={dirty} />
              : <ReactionHead d={detail} dirty={dirty} />}
            <TagsBar
              kind={detail.kind}
              id={detail.record.id}
              raw={detail.record.tags}
              locked={locked || signed}
              onChanged={() => after("标签已更新")}
            />
            {/* 【2026-12-30】药剂详情隐藏签名徽章，仅反应保留 */}
            {detail.kind === "reaction" && sig.status && (
              <div className="mt-1">
                <SignatureBadge status={sig.status} onClick={() => signed && setDialog("unlock")} />
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5 @[860px]:justify-end">
            <Button onClick={() => setDialog("edit")} disabled={locked}>
              <Pencil size={12} />
              编辑
            </Button>
            {detail.kind === "sample" && sampleLibs.length > 1 && (
              <Button onClick={() => setSendOpen(true)} disabled={locked}
                title="复制该药剂到其它药剂库，原库保留">
                <Send size={12} />
                发送到库
              </Button>
            )}
            {detail.kind === "sample" && (
              <Button onClick={() => setDialog("ketcher")} disabled={locked}>
                <Beaker size={12} />
                画结构
              </Button>
            )}
            {detail.kind === "sample" && (
              <Button onClick={() => setDialog("effects")}>
                <Zap size={12} />
                电子效应
              </Button>
            )}
            {/* 旧版可能给药剂定稿/签名；日常入口隐藏，但遗留锁定记录必须能解锁，
                否则编辑/删除/发送全被禁用，记录在 UI 里锁死（2026-12-30 审查）。 */}
            {detail.kind === "sample" && (locked || signed) && (
              <Button onClick={onToggleLock} variant="default"
                disabled={recordLibLocked}
                title={recordLibLocked ? "该库已锁定，请先在侧栏解锁本库"
                  : signed ? "旧版签名药剂：输入归档密码解锁" : "旧版定稿药剂：解锁后可编辑或删除"}>
                <LockOpen size={12} />
                {signed ? "签名解锁" : "解锁"}
              </Button>
            )}
            {detail.kind === "reaction" && (
              <Button onClick={() => setDialog("polarity")}>
                <Zap size={12} />
                极性变化
              </Button>
            )}
            {detail.kind === "reaction" && (
              <Button onClick={() => void onBranch()} disabled={recordLibLocked}
                title={recordLibLocked ? "该库已锁定，请先解锁本库" : "复制为新实验分支，自动编号（7-56 → 7-56-2）"}>
                <GitBranch size={12} />
                分支
              </Button>
            )}
            {detail.kind === "reaction" && (
              <Button onClick={() => setDialog("template-manager")}
                title="管理、保存、查看或插入模板（操作模板 / 反应模板）"
                testId="tpl-manager-btn">
                <FlaskConical size={12} />
                模板
              </Button>
            )}
{/* 【临时隐藏 2026-12-30】标签码入口已删除
            <Button onClick={() => setBarcodeOpen(true)} title="显示二维码与短码，用于扫码定位或打印标签">
              <QrCode size={12} />
              标签码
            </Button>
*/}

            {/* 【2026-12-30】药剂详情注释掉历史 / 签名 / 定稿三项，仅反应保留
            <Button onClick={() => setDialog("versions")}>
              <Clock size={12} />
              历史
            </Button>
            {!signed && (
              <Button onClick={() => setDialog("sign")} disabled={locked} title="签名后只读归档，输入归档密码可解锁">
                <FileCheck2 size={12} />
                签名
              </Button>
            )}
            <Button onClick={onToggleLock} variant={locked ? "default" : "ghost"}
              title={signed ? "输入归档密码解锁重新编辑" : undefined}>
              {locked ? <LockOpen size={12} /> : <Lock size={12} />}
              {signed ? "签名解锁" : locked ? "解锁" : "定稿"}
            </Button>
            */}
            {detail.kind === "reaction" && (
              <>
                <Button onClick={() => setDialog("versions")}>
                  <Clock size={12} />
                  历史
                </Button>
                {!signed && (
                  <Button onClick={() => setDialog("sign")} disabled={locked} title="签名后只读归档，输入归档密码可解锁">
                    <FileCheck2 size={12} />
                    签名
                  </Button>
                )}
                <Button onClick={onToggleLock} variant={locked ? "default" : "ghost"}
                  disabled={recordLibLocked}
                  title={recordLibLocked ? "该库已锁定，请先在侧栏解锁本库"
                    : signed ? "输入归档密码解锁重新编辑" : undefined}>
                  {locked ? <LockOpen size={12} /> : <Lock size={12} />}
                  {signed ? "签名解锁" : locked ? "解锁" : "定稿"}
                </Button>
              </>
            )}
            <ExportMenu kind={detail.kind} id={detail.record.id} />
            <Button variant="danger" onClick={onDelete} disabled={locked} title="删除记录">
              <Trash2 size={12} />
            </Button>
          </div>
        </div>

        {detail.kind === "sample" ? (
          <SampleBody d={detail} locked={locked} onSaved={onChanged}
            onEditingChange={setInlineDirty} />
        ) : (
          <ReactionBody
            d={detail}
            locked={locked}
            onSaved={() => after("已保存")}
            onEditingChange={setInlineDirty}
            onDeleteDrawing={(id) => void removeDrawing(id)}
            onDrawing={openDrawing}
            onAddDrawing={() => {
              setDrawingEdit({ data: "" });
              setDialog("drawing");
            }}
            onRecalc={(cid) => void recalc(cid)}
            onRecalcEquiv={(cid) => void recalcEquiv(cid)}
            onYieldSaved={() => onChanged()}
            onAddComp={() => {
              setEditComp(null);
              setDialog("component");
            }}
            onEditComp={(c) => {
              setEditComp(c);
              setDialog("component");
            }}
            onDeleteComp={removeComponent}
          />
        )}

        <BlocksSection
          items={detail.blocks}
          locked={locked}
          title={detail.kind === "reaction" ? "操作记录" : "备注"}
          onAdd={() => {
            setEditBlock(null);
            setDialog("block-add");
          }}
          onEdit={(b) => setEditBlock(b)}
          onDelete={removeBlock}
        />

        {/* 药剂详情不显示「附件」（按用户要求隐藏，数据仍在；反应详情保留） */}
        {detail.kind === "reaction" && (
          <>
            <AttachmentsSection
              items={detail.attachments}
              locked={locked}
              onPick={() => fileInput.current?.click()}
              onRemove={removeAttachment}
            />
            <input
              ref={fileInput}
              type="file"
              multiple
              hidden
              onChange={(e) => void onUpload(e.target.files)}
            />
            <RouteCard rid={detail.record.id} />
            <SameReactionCard rid={detail.record.id} />
          </>
        )}

        <FootNote text={`记录时间 ${formatTimestamp(detail.record.created) || "—"}`} />
      </div>

      {toast && (
        <div className="pointer-events-none fixed bottom-5 left-1/2 z-50 -translate-x-1/2 rounded-lg bg-ink px-3.5 py-2 text-[12px] text-white shadow-lg">
          {toast}
        </div>
      )}

      {dialog === "edit" && detail.kind === "sample" && (
        <EditSampleDialog
          record={detail.record}
          collections={sampleLibs}
          onClose={() => setDialog(null)}
          onSaved={() => after("已保存")}
        />
      )}
      {dialog === "edit" && detail.kind === "reaction" && (
        <EditReactionDialog
          record={detail.record}
          collections={collections}
          onClose={() => setDialog(null)}
          onSaved={() => after("已保存")}
        />
      )}
      {dialog === "ketcher" && detail.kind === "sample" && (
        <KetcherDialog
          sid={detail.record.id}
          onClose={() => setDialog(null)}
          onSaved={() => after("结构已更新")}
        />
      )}
      {dialog === "component" && detail.kind === "reaction" && (
        <ComponentDialog
          rid={detail.record.id}
          comp={editComp ?? undefined}
          onClose={() => setDialog(null)}
          onSaved={() => after(editComp ? "组分已更新" : "已添加组分")}
        />
      )}
      {dialog === "effects" && detail.kind === "sample" && (
        <EffectsDialog
          sid={detail.record.id}
          name={detail.record.name}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "polarity" && detail.kind === "reaction" && (() => {
        const sp = detail.drawings.map((x) => schemeParts(x.smiles)).find(Boolean);
        return (
          <PolarityDialog
            initialBefore={sp?.[0] ?? ""}
            initialAfter={sp?.[1] ?? ""}
            onClose={() => setDialog(null)}
          />
        );
      })()}
      {(dialog === "sign" || dialog === "unlock") && (
        <SignatureDialog
          kind={detail.kind === "reaction" ? "reaction" : "sample"}
          id={detail.record.id}
          mode={dialog === "sign" ? "sign" : "unlock"}
          status={sig.status}
          onClose={() => setDialog(null)}
          onChanged={() => {
            sig.refresh();
            after(dialog === "sign" ? "已签名归档，记录只读" : "已解锁，可以重新编辑");
          }}
        />
      )}
      {dialog === "drawing" && (
        <KetcherDialog
          ownerType={detail.kind}
          ownerId={detail.record.id}
          drawingId={drawingEdit?.id}
          initial={drawingEdit?.data}
          onClose={() => {
            setDialog(null);
            setDrawingEdit(null);
          }}
          onSaved={(msg) => after(msg || "已保存绘制")}
        />
      )}
      {dialog === "template-manager" && detail.kind === "reaction" && (
        <TemplateManagerDialog
          current={detail}
          onClose={() => setDialog(null)}
          onPick={(content) => void insertTemplate(content)}
          onApplied={() => { setDialog(null); onChanged(); }}
        />
      )}
      {dialog === "versions" && (
        <VersionsDialog
          kind={detail.kind}
          id={detail.record.id}
          title={detail.kind === "sample" ? detail.record.name : detail.record.title}
          onClose={() => setDialog(null)}
          onRestored={() => after("已恢复到快照状态")}
        />
      )}
      {(dialog === "block-add" || editBlock) && (
        <BlockDialog
          ownerType={detail.kind}
          ownerId={detail.record.id}
          block={editBlock ?? undefined}
          onClose={() => {
            setDialog(null);
            setEditBlock(null);
          }}
          onSaved={() => after(editBlock ? "笔记块已更新" : "已添加笔记块")}
        />
      )}
{/* 【临时隐藏 2026-12-30】标签码弹窗已注释
      {barcodeOpen && detail && (
        <BarcodeDialog kind={detail.kind} id={detail.record.id}
          title={detail.kind === "sample" ? detail.record.name : detail.record.title}
          onClose={() => setBarcodeOpen(false)} />
      )}
*/}

      {sendOpen && detail && detail.kind === "sample" && (
        <SendSampleDialog
          sampleId={detail.record.id}
          sampleName={detail.record.name}
          currentCollectionId={detail.record.collection_id}
          libraries={sampleLibs}
          onClose={() => setSendOpen(false)}
          onSent={(_newId, targetName) => { setSendOpen(false); after(`已复制到药剂库「${targetName}」`); }}
        />
      )}
    </main>
  );
}

function SampleBody({ d, locked, onSaved, onEditingChange }: {
  d: SampleDetail; locked: boolean; onSaved: () => void;
  onEditingChange?: (editing: boolean) => void;
}) {
  const r = d.record;
  const [consumeOpen, setConsumeOpen] = useState(false);
  const inline = (label: string, field: string, extra: Record<string, unknown> = {}) => (
    <InlineField
      label={label} value={(r as unknown as Record<string, string | number | null>)[field]}
      sid={r.id} field={field} locked={locked} onSaved={onSaved}
      onEditingChange={onEditingChange} {...extra}
    />
  );
  // 2026-12-30 信息布局梳理：字段按「标签 + 值」成组，双列紧凑排布。
  // dt/dd 由 div 分组包裹（HTML5 <dl> 允许 div 分组），字段文案与内联编辑不变。
  const cell = (full: boolean, content: ReactNode) => (
    <div className={
      "grid min-w-0 grid-cols-[58px_minmax(0,1fr)] items-baseline gap-x-1.5 " +
      (full ? "col-span-2 " : "")
    }>
      {content}
    </div>
  );
  return (
    <>
      <div className="mt-4 grid grid-cols-1 gap-4 @[600px]:grid-cols-[320px_minmax(0,1fr)]">
        <Card
          title="结构式"
          extra="RDKit 2D"
          className="flex h-full flex-col"
          bodyClassName="flex flex-1 items-center justify-center p-4"
        >
          {/* 结构显示区固定为 288×248，卡片与右侧关键信息等高对齐，SVG 画布同步缩小使分子更饱满 */}
          <div className="flex h-[264px] w-full items-center justify-center rounded-lg bg-white">
            <img
              src={structureUrl(r.id, 320, 260)}
              alt="结构式"
              className="h-[248px] w-[288px] object-contain"
            />
          </div>
        </Card>
        <Card
          title="关键信息"
          className="flex h-full flex-col"
          bodyClassName="flex min-h-0 flex-1 flex-col p-4"
        >
          <dl className="grid grid-cols-1 gap-x-4 gap-y-2.5 text-[12.5px] @[480px]:grid-cols-2">
            {cell(false, <Field label="英文名" value={r.name_en} />)}
            {cell(false, <Field label="分子式" value={r.formula} mono />)}
            {cell(false, <Field label="分子量" value={r.mw != null ? r.mw.toFixed(2) : null} />)}
            {cell(false, inline("端基构型", "anomer", {
              kind: "select",
              options: ["α", "β"],
              mono: false,
            }))}
            {cell(false, <Field label="分类 / 功能" value={parseRoles(r.roles).join(" / ") || null} />)}
            {cell(false, inline("分类编码", "category_code", { mono: true }))}
            {cell(true, <Field label="InChIKey" value={r.inchikey} mono />)}
            {cell(false, <Field label="CAS" value={r.cas} mono />)}
            {cell(false, <Field label="纯度" value={r.purity} />)}
            {cell(false, <Field label="状态" value={r.state} />)}
            {cell(false, <Field label="存放" value={r.location} />)}
            {cell(false, <Field label="层级库位" value={r.location_path} />)}
            {cell(false, <Field label="存量" value={r.amount != null ? `${r.amount} ${r.unit ?? "g"}` : null} />)}
          </dl>
          <div className="mt-auto flex items-center gap-2 border-t border-line/60 pt-2">
            <span className="text-[11.5px] text-faint">库存操作</span>
            <button type="button" data-testid="consume-open"
              disabled={locked}
              onClick={() => setConsumeOpen(true)}
              className="rounded border border-accent-line bg-accent-soft px-2 py-0.5 text-[11px] text-accent hover:opacity-80 disabled:opacity-40">
              记消耗 / 扣减
            </button>
          </div>
        </Card>
      </div>

      {/* 库存与安全 / 法规合规（2026-12-13 新增，置于备注栏上方） */}
      <div className="mt-4 grid grid-cols-1 gap-4 @[600px]:grid-cols-2">
        <Card title="库存与安全">
          <dl className="grid grid-cols-[76px_minmax(0,1fr)] gap-y-1.5 text-[12.5px]">
            {inline("供应商", "supplier")}
            {inline("批号", "batch", { mono: true })}
            {inline("有效期至", "expiry_date")}
            {inline("开封日期", "opened_date")}
            {inline("储存条件", "storage_cond")}
            {inline("库存下限", "stock_min")}
            {inline("GHS危险性", "hazard")}
            {inline("GHS 信号词", "ghs_signal", { kind: "select", options: [...GHS_SIGNALS] })}
            {inline("H 语句", "ghs_codes", { mono: true })}
            {inline("SDS", "sds_url")}
          </dl>
          {r.ghs_codes && (
            <p className="mt-2.5 text-[11px] leading-5 text-faint">{formatGhsCodes(r.ghs_codes)}</p>
          )}
        </Card>
        <Card title="法规合规">
          <dl className="grid grid-cols-[76px_minmax(0,1fr)] gap-y-1.5 text-[12.5px]">
            {inline("危化品类别", "hazard_class")}
            {inline("管制类别", "control_type", {
              kind: "select",
              options: [...CONTROL_TYPES],
            })}
            {inline("危化品目录序号", "hazard_list_no", { mono: true })}
            {inline("备案编号", "filing_no", { mono: true })}
            {inline("双人双锁", "dual_lock", { kind: "check" })}
            {inline("ICH Q3C 溶剂分级", "ich_solvent_class", {
              kind: "select", options: [...ICH_SOLVENT_CLASSES],
            })}
            {inline("ICH Q7 GMP 起点", "gmp_starting_material", { kind: "check" })}
          </dl>
          <p className="mt-3 text-[11px] leading-5 text-faint">
            依据：GB 30000 系列《化学品分类和标签规范》（中国 GHS）、《危险化学品目录（2015 版）》及
            《危险化学品安全管理条例》第23–25条（流向记录、出入库登记、双人收发保管）与易制毒/易制爆化学品管理条例。
            管制类化学品须单独台账、双人双锁、备案留存，台账保存不少于3年。
          </p>
        </Card>
      </div>

      {/* 药剂详情不显示「绘制」（按用户要求隐藏；反应详情仍保留） */}
      {r.note && (
        <Card title="备注" className="mt-4">
          <p className="whitespace-pre-wrap text-[12.5px] leading-6 text-ink/90">{r.note}</p>
        </Card>
      )}
      {consumeOpen && (
        <ConsumeDialog
          sample={{ id: r.id, name: r.name, amount: r.amount, unit: r.unit }}
          onClose={() => setConsumeOpen(false)}
          onChanged={() => { setConsumeOpen(false); onSaved(); }}
        />
      )}
    </>
  );
}

/** 合成路线：当前反应的上一步 / 下一步（Phoenix Synthetic Connections 思路） */
function ReactionBody({
  d,
  locked,
  onSaved,
  onEditingChange,
  onRecalc,
  onRecalcEquiv,
  onYieldSaved,
  onDeleteDrawing,
  onDrawing,
  onAddDrawing,
  onAddComp,
  onEditComp,
  onDeleteComp,
}: {
  d: ReactionDetail;
  locked: boolean;
  onSaved: () => void;
  onEditingChange?: (editing: boolean) => void;
  onRecalc: (cid: number) => void;
  onRecalcEquiv: (cid: number) => void;
  onYieldSaved: () => void;
  onDeleteDrawing: (id: number) => void;
  onDrawing: (d: Drawing) => void;
  onAddDrawing: () => void;
  onAddComp: () => void;
  onEditComp: (c: Component) => void;
  onDeleteComp: (cid: number) => void;
}) {
  const r = d.record;
  const product = d.comps.find((c) => c.role === "产物" && c.sample_id && c.has_mol);
  const scheme = d.drawings.find((x) => schemeParts(x.smiles));
  const [schemeLeft, schemeRight] = scheme ? schemeParts(scheme.smiles)! : ["", ""];
  // Ketcher 的 SVG 快照含画板文字（时间/温度等），优先用它显示反应式
  const schemeSvgSrc = scheme?.svg
    ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(scheme.svg)}`
    : "";

  return (
    <>
      <div className="mt-4 grid grid-cols-1 gap-4 @[600px]:grid-cols-[minmax(0,1fr)_280px]">
        <Card
          title={scheme ? "反应式" : product ? "产物结构" : "反应式"}
          extra={scheme ? scheme.title ?? "取自最新绘制" : product?.s_name ?? "待绘制"}
          actions={
            locked ? null : (
              <span className="ml-1 flex items-center gap-0.5">
                <button
                  onClick={onAddDrawing}
                  className="flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] text-accent hover:bg-accent-soft"
                  title="新增绘制"
                >
                  <Plus size={12} /> 新增
                </button>
                <button
                  onClick={() => scheme && onDrawing(scheme)}
                  disabled={!scheme}
                  className="rounded p-1 text-faint hover:text-ink disabled:opacity-30"
                  title={scheme ? "编辑反应式" : "还没有绘制"}
                >
                  <Pencil size={12} />
                </button>
                <button
                  onClick={() => scheme && onDeleteDrawing(scheme.id)}
                  disabled={!scheme}
                  className="rounded p-1 text-faint hover:text-red-600 disabled:opacity-30"
                  title={scheme ? "删除反应式" : "还没有绘制"}
                >
                  <Trash2 size={12} />
                </button>
              </span>
            )
          }
        >
          <div
            className={
              "flex h-[248px] items-center justify-center gap-2 rounded-lg bg-white " +
              (scheme && !locked ? "cursor-pointer hover:bg-canvas/60" : "")
            }
            onClick={() => { if (scheme && !locked) onDrawing(scheme); }}
            title={scheme && !locked ? "点击在 Ketcher 中编辑" : undefined}
          >
            {scheme ? (
              schemeSvgSrc ? (
                <img src={schemeSvgSrc} alt="反应式" className="max-h-[240px] w-full object-contain" />
              ) : (
                <>
                  <img
                    src={smilesUrl(schemeLeft, 420, 300)}
                    alt="反应物"
                    className="h-full min-w-0 flex-1 object-contain"
                  />
                  <span className="shrink-0 text-[15px] text-faint">→</span>
                  <img
                    src={smilesUrl(schemeRight, 420, 300)}
                    alt="产物"
                    className="h-full min-w-0 flex-1 object-contain"
                  />
                </>
              )
            ) : product?.sample_id ? (
              <img
                src={structureUrl(product.sample_id, 560, 400)}
                alt="产物结构"
                className="max-h-[240px] w-full object-contain"
              />
            ) : (
              <span className="text-[12px] text-faint">这条记录还没有结构或反应式</span>
            )}
          </div>
        </Card>
        <Card
          title="关键信息"
          className="flex h-full flex-col"
          bodyClassName="flex min-h-0 flex-1 flex-col p-4"
        >
          <dl className="grid grid-cols-[52px_minmax(0,1fr)] gap-y-2.5 text-[12.5px]">
            <Field
              label="产率"
              value={r.yield_pct != null ? `${r.yield_pct.toFixed(1)} %` : null}
              strong
            />
            <Field label="组分" value={`${d.comps.length} 个`} />
            <Field label="条件" value={r.conditions} />
            <Field label="定稿" value={r.locked ? "已定稿" : "未定稿"} />
          </dl>
          <ReactionNote
            rid={r.id}
            value={r.note ?? ""}
            locked={locked}
            onSaved={onSaved}
            onEditingChange={onEditingChange}
          />
        </Card>
      </div>

      {/* 旧 procedure 字段统一为「操作摘要」：只读展示在反应正文顶部；详细步骤见下方「操作记录」 */}
      {r.procedure?.trim() && (
        <Card title="操作摘要" className="mt-4">
          <p className="whitespace-pre-wrap break-words text-[12.5px] leading-6 text-ink/90">
            {r.procedure}
          </p>
        </Card>
      )}

      {/* RXNO 反应分类 + ORD 结构化分区：独立卡片，避免挤压「关键信息」底部备注区 */}
      {(r.reaction_type_class || r.reaction_type || r.setup || r.workups || r.outcomes) && (
        <Card title="分类与 ORD 分区" className="mt-4">
          <dl className="grid grid-cols-[92px_minmax(0,1fr)] gap-y-2 text-[12.5px]">
            <Field label="RXNO 大类" value={r.reaction_type_class} />
            <Field label="反应类型" value={r.reaction_type} />
            <Field label="装置/气氛" value={r.setup} />
            <Field label="后处理" value={r.workups} />
            <Field label="结果指标" value={r.outcomes} />
          </dl>
        </Card>
      )}

      <Components
        rid={d.record.id}
        items={d.comps}
        locked={locked}
        onAdd={onAddComp}
        onRecalcEquiv={onRecalcEquiv}
        onYieldSaved={onYieldSaved}
        onEdit={onEditComp}
        onDelete={onDeleteComp}
        onRecalc={onRecalc}
      />

    </>
  );
}
