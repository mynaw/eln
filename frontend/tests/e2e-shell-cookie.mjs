// 桌面壳启动稳定性静态检查：cookie 持久化 + 不在子线程做 WinForms.Invoke 操作
// （win.show()/on_top 从子线程同步等 GUI 线程 → 白屏未响应）
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../../backend/shell.py", import.meta.url), "utf8");
const ok = [];
const fail = [];
const check = (name, cond) => (cond ? ok : fail).push(name);

check("webview.start 关闭 private_mode", /webview\.start\([^)]*private_mode\s*=\s*False/s.test(src));
check("webview.start 指定固定 storage_path", /webview\.start\([^)]*storage_path\s*=/s.test(src));
check("profile 落在 data 目录", /profile\s*=\s*BASE\s*\/\s*"data"\s*\/\s*"webview-profile"/.test(src));
const codeOnly = src.split("\n").filter((l) => !l.trimStart().startsWith("#")).join("\n");
check("置前不用 win.show() 的 Invoke 同步调用", !/win\.show\(\)/.test(codeOnly));
check("置前不用线程不安全的 on_top", !/win\.on_top\s*=/.test(src));
check("置前用纯 Win32 ShowWindow", /u\.ShowWindow\(hwnd,\s*9\)/.test(src));
check("有 shown/loaded 事件诊断日志", /events\.shown\s*\+=/ .test(src) && /events\.loaded\s*\+=/.test(src));

console.log(`${ok.length}/${ok.length + fail.length} 通过`);
for (const n of ok) console.log("PASS ", n);
for (const n of fail) console.log("FAIL ", n);
process.exit(fail.length ? 1 : 0);
