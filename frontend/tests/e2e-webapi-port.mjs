// 网页服务端口检测不能用 SO_REUSEADDR（Windows 上会误判已占用端口为可用）
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../../backend/app/webapi.py", import.meta.url), "utf8");
const ok = [];
const fail = [];
const check = (name, cond) => (cond ? ok : fail).push(name);

const fn = src.slice(src.indexOf("def _free_port"), src.indexOf("def _url"));
check("_free_port 不调用 setsockopt(SO_REUSEADDR)", !/setsockopt\s*\(/.test(fn));
check("_free_port 用普通 bind 实测", /s\.bind\(\(host, port\)\)/.test(fn));
check("端口范围有提示", /端口都被占用/.test(src));

console.log(`${ok.length}/${ok.length + fail.length} 通过`);
for (const n of ok) console.log("PASS ", n);
for (const n of fail) console.log("FAIL ", n);
process.exit(fail.length ? 1 : 0);
