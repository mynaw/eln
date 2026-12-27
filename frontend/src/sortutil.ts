// 药剂统一排序：首数字 → 字母 → 中文拼音首字母，同类内自然序（2 < 10）。
// 与后端 backend/app/sample_sort.py 规则一致；用于所有药剂列表与下拉。

const cjk = new Intl.Collator("zh-CN-u-co-pinyin", { numeric: true, sensitivity: "base" });
const plain = new Intl.Collator("en", { numeric: true, sensitivity: "base" });

function category(s: string): number {
  const c = s.charAt(0);
  if (/[0-9]/.test(c)) return 0;
  if (/[A-Za-z]/.test(c)) return 1;
  if (/[\u4e00-\u9fff]/.test(c)) return 2;
  return 3;
}

export function compareSampleName(a?: string | null, b?: string | null): number {
  const x = (a ?? "").trim();
  const y = (b ?? "").trim();
  const ca = category(x), cb = category(y);
  if (ca !== cb) return ca - cb;
  return ca === 2 ? cjk.compare(x, y) : plain.compare(x, y);
}

export function sortByName<T>(items: T[], key: (x: T) => string): T[] {
  return [...items].sort((a, b) => compareSampleName(key(a), key(b)));
}
