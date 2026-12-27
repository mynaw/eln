import type { ReactNode } from "react";

export function MarkdownLite({ text }: { text: string }) {
  const lines = text.split(/\r?\n/);
  const nodes: ReactNode[] = [];
  let list: string[] = [];
  const flush = () => {
    if (list.length) {
      nodes.push(
        <ul key={`ul-${nodes.length}`} className="my-1 space-y-0.5 pl-4">
          {list.map((li, i) => (
            <li key={i} className="list-disc text-[12.5px] leading-6 text-ink/90">
              {inline(li)}
            </li>
          ))}
        </ul>,
      );
      list = [];
    }
  };
  lines.forEach((raw, i) => {
    const line = raw.trimEnd();
    if (line.startsWith("## ")) {
      flush();
      nodes.push(
        <h3 key={i} className="mt-2 text-[13px] font-medium text-ink">
          {line.slice(3)}
        </h3>,
      );
    } else if (line.startsWith("# ")) {
      flush();
      nodes.push(
        <h3 key={i} className="mt-2 text-[13.5px] font-medium text-ink">
          {line.slice(2)}
        </h3>,
      );
    } else if (/^[-*] /.test(line)) {
      list.push(line.slice(2));
    } else if (line === "") {
      flush();
    } else {
      flush();
      nodes.push(
        <p key={i} className="text-[12.5px] leading-6 text-ink/90">
          {inline(line)}
        </p>,
      );
    }
  });
  flush();
  return <div className="space-y-0.5">{nodes}</div>;
}

export function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i} className="font-medium text-ink">
        {part.slice(2, -2)}
      </strong>
    ) : (
      <span key={i}>{part}</span>
    ),
  );
}
