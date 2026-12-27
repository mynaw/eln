const BASE = 'http://127.0.0.1:8768';
const api = async (path, method = 'GET', body) => {
  const r = await fetch(BASE + path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const d = await r.json();
  if (!r.ok) throw new Error(`${method} ${path} -> ${r.status}: ${JSON.stringify(d)}`);
  return d;
};
const detail = async (id) => (await api(`/api/reactions/${id}`));

(async () => {
  console.log('=== 1. 首次分支 7-56 → 7-56-2 ===');
  const b1 = await api('/api/reactions/16/branch', 'POST');
  console.log('  ', JSON.stringify(b1));
  if (b1.code !== '7-56-2') throw new Error('编号应为 7-56-2，实际 ' + b1.code);

  console.log('=== 2. 内容复制核对 ===');
  const src = await detail(16), dst = await detail(b1.id);
  console.log('   源:', { comps: src.comps.length, drawings: src.drawings.length, blocks: src.blocks.length, att: src.attachments.length });
  console.log('   新:', { comps: dst.comps.length, drawings: dst.drawings.length, blocks: dst.blocks.length, att: dst.attachments.length });
  const okComp = dst.comps.length === src.comps.length &&
    dst.comps.every((c, i) => c.role === src.comps[i].role &&
      c.equivalents === src.comps[i].equivalents && c.label === src.comps[i].label);
  const okDraw = dst.drawings.length === src.drawings.length;
  const okBlock = dst.blocks.length === src.blocks.length;
  const okAtt = dst.attachments.length === src.attachments.length;
  console.log('   组分/图/笔记/附件:', okComp, okDraw, okBlock, okAtt);
  // 附件物理文件是否存在
  const attPath = dst.attachments[0]?.path;
  const fs = await import('fs');
  const okFile = attPath ? fs.existsSync(attPath) : false;
  console.log('   附件文件已复制:', okFile, attPath?.split('\\').pop());

  console.log('=== 3. 再点一次 → 7-56-3 ===');
  const b2 = await api('/api/reactions/16/branch', 'POST');
  console.log('  ', b2.code);
  if (b2.code !== '7-56-3') throw new Error('编号应为 7-56-3，实际 ' + b2.code);

  console.log('=== 4. 删除 7-56-3 后复用最小编号 ===');
  await api(`/api/reactions/${b2.id}`, 'DELETE');
  const b3 = await api('/api/reactions/16/branch', 'POST');
  console.log('  ', b3.code);
  if (b3.code !== '7-56-3') throw new Error('删除后应复用 7-56-3，实际 ' + b3.code);

  console.log('=== 5. 在当前编号后追加：7-52-2 → 7-52-2-2 ===');
  // 反应18 是 7-52-2，分支应在其后追加 -2，不回退主干
  const b4 = await api('/api/reactions/18/branch', 'POST');
  console.log('  ', b4.code);
  if (b4.code !== '7-52-2-2') throw new Error('应为 7-52-2-2，实际 ' + b4.code);

  console.log('=== 6. 再深层 7-52-2-2 → 7-52-2-2-2 ===');
  const b5 = await api(`/api/reactions/${b4.id}/branch`, 'POST');
  console.log('  ', b5.code);
  if (b5.code !== '7-52-2-2-2') throw new Error('应为 7-52-2-2-2，实际 ' + b5.code);

  console.log('=== 全部通过 ===');
  process.exit(okComp && okDraw && okBlock && okAtt && okFile ? 0 : 1);
})().catch(e => { console.error('FAIL', e.message); process.exit(1); });
