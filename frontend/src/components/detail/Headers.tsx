import type { ReactionDetail, SampleDetail } from "../../api";
import { Badges, Meta } from "./Primitives";

/** 标题旁的保存状态点：红色=未保存（编辑/保存中），绿色=已保存 */
function SaveDot({ dirty }: { dirty: boolean }) {
  return (
    <span
      data-testid="save-status-dot"
      data-saved={dirty ? "0" : "1"}
      title={dirty ? "未保存（正在编辑或保存中）" : "已保存"}
      className={
        "inline-block h-3.5 w-3.5 shrink-0 rounded-full ring-[3px] " +
        (dirty ? "bg-red-500 ring-red-100" : "bg-emerald-500 ring-emerald-100")
      }
    />
  );
}

export function SampleHead({ d, dirty = false }: { d: SampleDetail; dirty?: boolean }) {
  const r = d.record;
  return (
    <div className="min-w-0">
      <Badges chip="药剂" code={r.code} locked={!!r.locked} />
      <div className="mt-1.5 flex items-center gap-2.5">
        <h1 className="break-words text-[20px] font-medium leading-7 tracking-tight">
          {r.name}
        </h1>
        <SaveDot dirty={dirty} />
      </div>
      {/* 药剂库与反应库同级独立：样本头显示所属药剂库路径 + 更新时间 */}
      <Meta path={r.collection_path} updated={r.updated} />
    </div>
  );
}

export function ReactionHead({ d, dirty = false }: { d: ReactionDetail; dirty?: boolean }) {
  const r = d.record;
  return (
    <div className="min-w-0">
      <Badges chip="反应" code={r.code} locked={!!r.locked} />
      <div className="mt-1.5 flex items-center gap-2.5">
        <h1 className="break-words text-[20px] font-medium leading-7 tracking-tight">
          {r.title}
        </h1>
        <SaveDot dirty={dirty} />
      </div>
      <Meta path={r.collection_path} updated={r.updated} />
    </div>
  );
}
