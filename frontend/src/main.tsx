import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./index.css";

/** 前端异常回流到后端 data/app.log，白屏时至少知道原因。 */
function report(message: string, stack?: string) {
  try {
    const body = JSON.stringify({ message, stack, url: window.location.href });
    if (navigator.sendBeacon) {
      navigator.sendBeacon("/api/client-log", new Blob([body], { type: "application/json" }));
    } else {
      void fetch("/api/client-log", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
      });
    }
  } catch {
    /* 上报失败就算了，别把界面拖死 */
  }
}

window.addEventListener("error", (e) => {
  report(`${e.message} @ ${e.filename}:${e.lineno}`, e.error instanceof Error ? e.error.stack : "");
});
window.addEventListener("unhandledrejection", (e) => {
  const reason = e.reason;
  report(
    `unhandledrejection: ${reason instanceof Error ? reason.message : String(reason)}`,
    reason instanceof Error ? reason.stack : "",
  );
});

class Boundary extends React.Component<{ children: React.ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    report(`React 渲染崩溃: ${error.message}`, `${error.stack || ""}\n${info.componentStack || ""}`);
  }

  render() {
    if (this.state.error) {
      return (
        <div style={{ padding: 24, fontFamily: "Microsoft YaHei, system-ui, sans-serif" }}>
          <h2 style={{ fontSize: 16, margin: "0 0 8px" }}>界面出错了</h2>
          <p style={{ fontSize: 13, color: "#69707d", margin: "0 0 12px" }}>
            错误已记录到 <code>data/app.log</code>。刷新页面通常能继续用。
          </p>
          <pre style={{ fontSize: 12, background: "#f5f6f8", padding: 12, borderRadius: 8, overflow: "auto" }}>
            {this.state.error.message}
          </pre>
          <button
            onClick={() => window.location.reload()}
            style={{ marginTop: 12, padding: "6px 14px", borderRadius: 6, border: "1px solid #e6e8ec", background: "#fff", cursor: "pointer" }}
          >
            重新载入
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <Boundary>
      <App />
    </Boundary>
  </React.StrictMode>,
);
