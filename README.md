# 23_ELN2 — ELN 2.0

用一套 Web 界面取代 22_ELN「桌面 Tkinter + 网页」两套 UI 的重写版。桌面端与网页端
加载同一份前端产物；化学与导出逻辑直接复用 22_ELN，所以两边算出来的分子式、结构图、
PDF 版式完全一致。

## 能力

| 模块 | 状态 |
|---|---|
| 集合/库（新建 / 重命名 / 删除；子库入口暂时关闭） | ✅ 删除时记录迁到默认库；存量 parent_id 子库兼容上提 |
| 药剂（新建 / 编辑 / 删除 / 结构式） | ✅ SMILES 或 Ketcher 画图，自动算分子式与分子量 |
| 反应（新建 / 编辑 / 删除 / 条件 / 操作 / 产率） | ✅ |
| 反应组成（角色 / 当量 / 用量 / 实测） | ✅ 行内悬停编辑，支持关联药剂或自由填写 |
| 实验笔记块（文本 / 步骤 / 结构 / 表格 / 计算） | ✅ |
| 附件 | ✅ 上传、打开、移除登记；落盘仍是「集合/反应/文件」三级目录 |
| 定稿锁 | ✅ 定稿后前后端都拒绝写入，定稿时留快照 |
| 导出 | ✅ 单条记录 PDF / DOCX / Markdown；整个集合 Markdown 包（zip） |
| 结构编辑器 | ✅ 自建 Ketcher（iframe + postMessage），保存即回写 molfile |
| 账户模式 | ✅ `ELN_AUTH=1` 时登录、每账户独立库目录 |
| 桌面壳 | ✅ pywebview(WebView2)，`--browser` 用 Edge 应用窗口兜底 |
| 便携版 | ✅ `tools/build_portable.py` → `dist/ELN2/ELN2.exe` |
| 检索 | ✅ 文本（样品/反应/笔记）+ 子结构 + 相似度 |
| 操作模板 | ✅ 列表 / 新建 / 删除，一键插入到「操作」 |
| 版本历史 | ✅ 每次保存改前留快照、定稿留快照，可一键恢复 |
| 库导入 | ✅ SDF/MOL、SMILES(.smi/.txt)、CSV/TSV、Excel(.xlsx)、JSON、SQLite（.db/.sqlite）；`POST /api/import/library` |
| SDF | ✅ 导入（自动建样品）/ 按集合导出 |
| 投料量重算 | ✅ 以某组分为基准，按当量/用量重算其他行（stoich.recalc） |
| 绘制 | ✅ 新增/编辑/删除；Ketcher 画带箭头的反应式（rxn 落库，kind=scheme） |
| 整库备份 | ✅ 侧栏「备份」下载 eln.db + attachments 的 zip（SQLite 在线备份） |
| 打印 / 标签 | ✅ 设置里选标签尺寸（25×12 / 38×19 / 50×25 mm、A4 3×8）、份数、打印字段；
  记录页「导出 → 打印页（A4）/ 标签 PDF」，标签用 reportlab 现场生成 |
| 电子效应 | ✅ 诱导（Gasteiger 着色）/ 共轭（芳环与共轭键高亮）/ 叠加；取代基 σm、σp、-I/-M、定位规则取自 22_ELN effects 引擎，点基团可在图上圈出 |
| 稳定性 | ✅ 滚动日志 + 单实例锁 + 服务看门狗 + 窗口崩溃自动重开 |
| 端到端测试 | ✅ Playwright：主流程 10 + 进阶 5 + 绘制 4 + 电子效应 3 + 打印 4 + 账户 6 |

## 架构

```
React + TypeScript (frontend/dist)          ← 唯一一套界面
        │  HTTP /api
        ▼
FastAPI ── store.py / chem.py / stoich.py / recexport.py / packexport.py（来自 22_ELN）
        │
        ├── SQLite eln.db（FTS5；读写）
        └── attachments/<集合>/<反应|样品>/<文件>
```

- 桌面壳与浏览器只差「谁加载 dist」：壳在本机起 `127.0.0.1:随机端口`，浏览器连服务器。
- 所有写操作走 `store.Store`，与 22_ELN 桌面端语义一致（定稿锁、附件目录、块排序）。
- 结构图不自己写 RDKit 参数，调 22_ELN 的 `chem.render_svg`，骨架式/杂原子氢/R/S 标注不变。

## 运行

桌面只有一个入口：**双击桌面上的 `ELN2` 快捷方式**（或项目根的 `ELN2.lnk`）。
它会转到项目根的 `ELN2.cmd`，开一个 WebView2 窗口——界面是本地网页，
用起来就是普通桌面程序。启动日志在 `data/app.log`（界面不显示日志/审计信息；
排查与追踪请用本机只读工具 `python tools\eln_diag.py`，见「日志、审计与排障」）。

> `ELN2.lnk` 是 `ELN2.cmd` 的快捷方式；`ELN2.cmd` 才是唯一的启动逻辑，
> 放在项目根、用 `%~dp0` 找项目根。两者都由 `python tools\make_shortcut.py` 生成，
> 换目录/换电脑后重跑一次即可（桌面的 .lnk 写的是绝对路径）。

> pythonw 没有控制台，`sys.stdout` 是 `None`：uvicorn 默认日志配置会崩在
> `sys.stdout.isatty()`，表现为双击后什么都不出现。`shell.py` 已把 stdout 接到
> `os.devnull` 并关闭 uvicorn 日志配置；异常会写日志 + 弹 messagebox。

### 打开方式

| 方式 | 入口 | 说明 |
|---|---|---|
| 桌面窗口（默认） | 桌面 **`ELN2`** / `ELN2.lnk`（直接调 pythonw + `shell.py`，无黑窗） | WebView2 窗口，无地址栏，像普通桌面程序 |
| 网页模式（按需） | **设置 → 网页**（推荐），或 `web.bat` / `python backend\web.py` | 起服务并用默认浏览器打开，有地址栏、可多开标签页 |

> 设置 → 网页：点「开启网页」即在当前程序里起服务、显示地址（可复制）；
> 可选「仅本机」或「允许局域网」（局域网需先开启账户模式）。再点一次即关闭。
> 项目根的 `ELN2.cmd` 是等价的命令行入口，主动双击它才会看到控制台（黑窗是 cmd 固有行为）。

```bat
web.bat                            :: 一键，缺产物先构建，然后开浏览器
web.bat --port 9000                :: 指定端口（被占用会自动往后找）
web.bat --no-browser               :: 只起服务，地址自己贴到浏览器
web.bat --auth                     :: 账户模式：先注册/登录，每个账户一个库
web.bat --host 0.0.0.0             :: 需先设 ELN_ALLOW_LAN=1（明文 HTTP，仅可信内网）

:: 等价写法
python backend\web.py
python backend\run_dev.py         :: 只起后端，不自动开浏览器
```

> 局域网访问：`--host 0.0.0.0` 后用 `http://<本机IP>:8765`。**开启前先想清楚**——
> 不加 `--auth` 时同网段任何人都能改你的实验记录；Windows 防火墙还需要放行该端口。
>
> **安全提示（2026-12-19）**：局域网模式仍是**明文 HTTP**，密码与登录 Cookie 在网络上
> 不加密。默认禁止监听非本机地址，确实需要时先设环境变量 `ELN_ALLOW_LAN=1`；只建议在
> 可信内网使用。跨网络访问请改为在本机启动后通过 HTTPS 反向代理暴露，不要直接开放端口。
> `Host` 头默认只接受 `localhost` 与 IP 地址；用域名反代时需设置 `ELN_ALLOWED_HOSTS=你的域名`。
>
> **2026-12-26 安全加固**：单用户模式（未开账户）只允许「socket peer 与 Host 头都是回环
> 地址」的本机请求；同机反向代理转发域名 / 公网 Host 的请求会被拒绝。**反代暴露到局域网
> 前必须先开启账户模式**（`--auth` / `ELN_AUTH=1`），首个管理员只能在本机浏览器创建；
> 登录页的 CAS API Key 只能在本机更新（或管理员登录后更新）。登录失败限流为原子占位，
> 并发请求也无法突破 5 次/60 秒。
>
> **2026-12-27 审查修复**：uvicorn 的 `proxy_headers` 已在命令行、桌面壳和设置内网页服务
> 中统一关闭；`net_guard` 会把带 `Forwarded` / `X-Forwarded-*` / `X-Real-IP` 头的请求视为
> 非本机，`/api/auth/recover` 也显式拒绝转发头。使用 HTTPS 反向代理时请让反代保留真实
> `Host`（域名访问时设置 `ELN_ALLOWED_HOSTS`），不要把上游 Host 重写成回环地址或把客户端
> 自带转发头直接透传；反代对外仍必须先开启账户模式。

```bat
:: 开发（前端热更新）
cd frontend && npm run dev        :: http://127.0.0.1:5173，/api 代理到 8765
python backend\run_dev.py         :: 后端 8765
```

数据库：默认读写本项目自有的 `data\eln.db`（2026-11-25 从 `22_ELN\eln.db` 复制而来，
附件在同目录 `data\attachments\`）；换库用 `set ELN_DB=...` 或 `--db`。
账户模式：`set ELN_AUTH=1`，首个管理员沿用 `data\eln.db`，子账号落在
`data/users/<id>/`，账户表 `data/accounts.json`。

## 打包

```bat
python tools\build_portable.py
```

产物 `dist\ELN2\` **默认不含任何业务数据**，首启自动建空库；确实需要随包带数据时加
`--with-data`（只拷 `eln.db`/备份/`attachments/`/`exports/`，绝不含 `accounts.json`、
`sessions.json`、`recovery/`、`users/`、`webview-profile`）。构建结束会自动扫描发布目录，
默认发布包若出现 `data/` 或账户敏感文件会直接失败。

源码包同理：`python tools\make_source_pack.py` 默认只打源码，加 `--with-data` 才带业务数据；
输出到 `_release\` 且默认**不复制桌面**。确实要桌面副本时显式加 `--copy-desktop`
（默认桌面 `doc\`，可用 `ELN_DESKTOP_DIR` 覆盖）或 `--desktop-dir <目录>`。

若构建中途因文件占用失败，`_build\ELN2.spec` 已生成，直接重跑更快：

```bat
python -m PyInstaller --noconfirm _build\ELN2.spec
```

### 发布前冒烟清单

源码/打包版发布前至少过一遍：

1. 全新空库启动，创建一条带安全字段的药剂（`npm run test:smoke` 覆盖单用户模式）。
2. 便携版：从空目录启动 `dist\ELN2\ELN2.exe`，确认健康检查、新建样品、上传附件、PDF/DOCX 导出、签名/解锁、CAS 查询失败降级、桌面下载对话框。
3. 桌面壳 `shell.py`：窗口打开、重复启动置前、关闭后无残留进程。
4. 如果启用局域网，确认账户模式下访问需要登录，并走 HTTPS 反代。

说明：数据库默认启用 WAL（`journal_mode=WAL`），备份仍使用 SQLite backup API；
迁移/复制数据库时请连同 `eln.db-wal` / `eln.db-shm` 一起处理，或先调用备份功能导出。

## 测试

```bat
:: 单用户（需先在 _test 放一份库副本，别指向真实库）
set ELN_DB=%CD%\_test\eln.db
python backend\run_dev.py --port 8766
cd frontend && node tests\e2e.mjs

:: 后端安全/并发/事务回归测试（临时目录隔离，不碰生产库）
python -m unittest discover -s backend\tests -v

:: 账户模式
set ELN_AUTH=1
set ELN_DATA=%CD%\_test\data
python backend\run_dev.py --port 8767
cd frontend && node tests\e2e-auth.mjs
```

测试覆盖：新建/编辑/定稿/解锁/上传附件/笔记块/Ketcher 回写/导出链接/删除，
以及账户隔离（A 的记录 B 看不到）。**不要指向真实库跑写测试**。

## API 摘要

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` `/api/collections` | 库状态、集合树 |
| GET | `/api/samples?collection=&q=` `/api/reactions?...` | 列表 |
| GET | `/api/samples/{id}` `/api/reactions/{id}` | 详情（含附件、绘制、笔记块及只读创建时间、组成） |
| POST/PATCH/DELETE | `/api/samples` `/api/samples/{id}` | 药剂增改删 |
| POST/PATCH/DELETE | `/api/reactions` `/api/reactions/{id}` | 反应增改删 |
| POST/PATCH/DELETE | `/api/reactions/{rid}/components` `/api/components/{cid}` | 组成 |
| POST | `/api/attachments/stream` | 流式 multipart 上传（>64MB 需 `auth_token`，边读边写） |
| POST/DELETE | `/api/attachments` `/api/attachments/{id}` | base64 上传（兼容）/ 删登记 |
| POST | `/api/attachments/authorize` | >64MB 附件申请一次性上传授权（仅本次有效，可重复申请） |
| POST/PATCH/DELETE | `/api/blocks` `/api/blocks/{id}` | 笔记块 |
| POST | `/api/lock` | 定稿 / 解锁（定稿时存快照） |
| GET | `/api/export/record/{kind}/{id}?fmt=pdf\|docx\|md` | 单条导出 |
| GET | `/api/export/collection/{cid}?fmt=zip` | 集合 Markdown 包 |
| POST | `/api/batchpdf` | 批量 PDF 报告（`ids` 可指定所选反应，最多 50 条） |
| GET | `/api/export/eln?ids=1,2` | 只导出所选反应及关联药剂的 `.eln` 包 |
| GET | `/api/structure/sample/{id}.svg` `/api/structure/smiles.svg?q=` | 结构图（ETag） |
| GET | `/api/attachment/{id}` | 按登记路径取文件 |
| POST | `/api/auth/login` `/register` `/logout`，GET `/status` | 账户模式 |

## 目录

```
backend/app/   config db api write_api export_api auth auth_api service chemview main
backend/       run_dev.py  shell.py  requirements.txt
frontend/src/  App Login ui api  components/{Sidebar,ListPane,DetailPane,EditDialogs}
ketcher/       自建 Ketcher 桥接（复用 22_ELN/vendor 的 node_modules 目录联接）
tools/         build_portable.py  make_source_pack.py  eln_diag.py
```

## 导入药剂库

列表右上角 `⋯` → **导入药剂库**（`POST /api/import/library`，单文件 ≤ 20MB、一次 ≤ 5000 条，
流式解析、达到上限即停止；账户模式下把本次文件大小计入配额；损坏文件返回 400）。支持格式：

| 格式 | 解析方式 |
|---|---|
| `.sdf` / `.sd` / `.mol` | RDKit（复用 `chem.read_sdf`） |
| `.smi` / `.smiles` / `.txt` | 每行 `SMILES [名称]`，`#` 注释；无效 SMILES 跳过 |
| `.csv` / `.tsv` | 自动识别 UTF-8 / GB18030、逗号/分号/Tab；支持中英文列名 |
| `.xlsx` / `.xlsm` | 第一个工作表（可传 `sheet` 指定） |
| `.json` | 对象数组，或 `{items/data/samples/records/rows/library: [...]}` |
| `.db` / `.sqlite` / `.sqlite3` | 只读打开；自动挑含 SMILES/名称 列的表（可传 `table` 指定） |

列名别名（不区分大小写/空格）：`名称|name`、`CAS|cas号`、`SMILES`、`分子式|formula`、
`分子量|mw`、`规格`（可拆成 `amount`+`unit`）、`位置|location`、`备注|note`、`批号|batch`、
`供应商|supplier`、`有效期|expiry_date`、`储存条件|storage_cond`、`危险说明|hazard`、
`双人双锁|dual_lock` 等；未识别的列以「列名：值」并入 `note`。
有 SMILES 时由 RDKit 补算 `molfile/formula/mw`；结构解析失败的行仍会导入（保留原
SMILES/名称，计入 `structure_failed`）。旧接口 `POST /api/import/sdf` 保留兼容（5MB/1000 条）。

## 打印与标签

右上角齿轮 → 设置：标签尺寸、份数、要打印的字段、是否带结构式。设置存在数据库
`meta` 表（桌面端与网页端共用）。

- 标签 PDF：`/api/print/label/{kind}/{id}.pdf`，按设置出图；中文用 reportlab 内置
  `STSong-Light`，不依赖系统字体。
- A4 打印页：`/print/{kind}/{id}`，带结构式、字段表、组成/操作/笔记，页内「打印」按钮。

## 并发与锁（写操作）

所有写库都经过 `backend/app/service.py` 的 `open_store()`，规则只有三条：

1. **同线程嵌套复用同一连接**：内层不再抢锁、也不关闭。`threading.Lock` 不可重入，
   在 `with open_store()` 里再开一次，旧版本会把自己永久锁死（打印接口踩过一次）。
2. **等待上限 45 秒**：拿不到锁返回 503 并写 `app.log`，不会让请求一直转圈。
3. **连接按线程缓存**：`Store.__init__` 每次都要执行整份 DDL（实测 ~575 ms），
   以前每个请求新建一次，十几路并发就能把请求排到 7 秒开外。现在按
   (线程, 库路径) 缓存，请求间隔内的常规读写在 5–15 ms。

配套的两件事：

- **重型工作不占锁**：PDF 排版（3–4 s）、zip 打包、附件压缩都在 `with` 之外做，
  锁内只留读库；整库备份是例外——附件必须在锁内复制到临时目录再打包，避免与并发
  删除产生竞态。
- **占用超过 3 秒会写告警**（`写锁被占用 x.x 秒`），方便以后发现回退。

排查口径：`data/app.log` 里出现 `open_store() 嵌套调用` 说明又有代码在锁里开库
（功能不会坏，但该改成传 `st`）；出现 `数据库正忙` 说明确实撞上了 503。

## 日志、审计与排障

**程序界面不提供日志/审计入口**：设置里没有“日志”“审计追踪”标签，也没有读取它们的
HTTP 接口（`/api/logs`、`/api/audit*` 已移除）。日志与审计仍照常保留，由管理员/运维
在本机用只读 CLI 查看、打包、校验与导出。

| 文件 | 内容 | 保留 |
|---|---|---|
| `data/app.log` | 启动、服务、慢请求、后端异常、前端 JS 错误 | 滚动：默认 1MB × 3 份历史（约 4MB） |
| `data/ui.log` | 前端每次挂载打点（判断窗口是否真的渲染了） | 同样滚动 |
| `data/fatal.log` | faulthandler：解释器级崩溃（段错误等） | 启动时按同样大小轮转 |
| `data/shell.log` | 旧版启动日志，仅历史参考 | 不自动清理 |

- 文本日志落盘/显示前会脱敏：URL 中的 `ticket`/`token`/`password` 等参数、裸
  `password=`、Cookie/Set-Cookie、Authorization/X-API-Key、Bearer 令牌（实现见
  `backend/app/log_redact.py`）；uvicorn 访问日志也挂同一过滤器。
- 轮转参数可用 `ELN_LOG_MAX_BYTES`（默认 `1000000`）与 `ELN_LOG_BACKUPS`（默认 `3`）
  调整；`fatal.log` 是原生内存转储，无法保证脱敏，可能含内存中的敏感数据，仅在本机
  保存/传递。
- 旧版本已落盘的日志可能仍含旧 `ticket=`；升级后可先手工清理/归档旧日志。审计导出
  保留原文，不经过脱敏，请按内部数据管理要求保管。

### 本机只读诊断 CLI

`tools\eln_diag.py` 不启动网页、不依赖第三方包、不修改库或日志；审计库以 SQLite
`mode=ro` 打开。默认数据目录为 `ELN_DATA` 或项目 `data/`；`--data-dir`、`--db`、
`--uid` 可定位其它数据（全局选项可写在子命令前或后）：

```bat
python tools\eln_diag.py logs tail app --lines 200
python tools\eln_diag.py logs tail ui --lines 100
python tools\eln_diag.py logs bundle --output D:\support\logs.zip
python tools\eln_diag.py audit tail --limit 200 --action create --kind sample
python tools\eln_diag.py audit verify
python tools\eln_diag.py audit export --since 2026-12-01 --until 2026-12-31 --format csv --output D:\audit\2026-12.csv
python tools\eln_diag.py --data-dir D:\ELN\data --uid u_12345678 audit verify
python tools\eln_diag.py bundle --output D:\support\diag.zip
```

- `logs tail` 自动合并轮转备份；`logs bundle` 打包 app/ui/fatal 日志及轮转备份，并附
  `manifest.json`（文件大小、脱敏后的 SHA-256）。两者输出/包内日志均会脱敏。
- `audit tail` 默认 TSV，`--json` 便于脚本；`audit verify` 逐条重算 SHA-256 链并核对
  `meta.audit_anchor`，通过退出码 0、失败非 0；`audit export` 的 JSON 附 `verify`
  结果，CSV 为原始列（`--since`/`--until` 含端点，接受 `YYYY-MM-DD` 或 ISO 8601；
  不带时区的日期/时间按 UTC 解释，与审计 `ts` 的 UTC 口径一致）。
- `bundle` 把日志、`audit/audit.json`、`audit/audit.csv`、链校验结果与清单打成一个
  zip；日志或审计某一部分不可用时会在包内写明错误，只要还有另一部分数据仍会生成。
- 账户模式审计库：首个管理员默认 `data/eln.db`，子账户 `data/users/<uid>/eln.db`；
  用 `--uid` 按 `accounts.json` 定位（或 `--db` 直接指定）。日志是全局的，位于数据目录。
- 输出文件已存在时默认拒绝覆盖，确认覆盖请加 `--force`。
- `audit`/`bundle` 以 SQLite `mode=ro` 打开审计库：不写业务表、不改 `eln.db`；但 WAL
  模式下 SQLite 为读取实时 `-wal` 内容，可能创建/更新 `eln.db-wal`、`eln.db-shm`
  协调文件。这是 SQLite 的正常只读机制，不代表业务库被修改。
- **外部留痕**：审计链与锚点仍在同一个 `eln.db` 中，只能发现局部改写/尾部删除，有库
  写权限的人可同时改链；备份恢复也会把审计回退到备份时点。需要更强追踪时，应定期用
  `audit export`/`bundle` 导出带校验结果的文件，复制到独立只读归档、Windows 事件日志、
  企业日志平台或 WORM/只追加存储。

重复双击不会开第二个窗口，只会把已有窗口抬到前面；窗口若异常退出（存活 <8 秒）
会自动重开一次并记录原因。

## 浏览器缓存占用（data 为什么大）

`data/` 里真正的业务数据只有几 MB（`eln.db`、`attachments/`、`exports/`、配置），
其余大头是 WebView2 的 `data/webview-profile/`（HTTP Cache、V8 Code Cache、Crashpad）。
长期运行/多次重新构建前端后会涨到几百 MB，但都是可再生缓存，删掉不影响登录态
（Cookie 在 `Network/Cookies`，Local Storage/IndexedDB 保留）。

处理（`backend/app/profile_cache.py` 统一常量）：

- **每次启动前**：`shell.py` 自动清掉 `Cache` / `Code Cache` / `GPUCache` / `Crashpad` /
  `Subresource Filter` 等纯缓存目录（保留登录态）；
- **缓存上限**：WebView2 启动参数加 `--disk-cache-size=67108864`（64MB）+
  `--media-cache-size=16777216`（16MB），避免再次膨胀；
- **手动清理**：`python tools\clean_profile_cache.py`（`--dry-run` 只看大小；
  `--purge-all` 整目录删除会掉登录态，慎用）；
- 打包（`build_portable.py` / `make_source_pack.py`）本就排除 `*profile*` 目录。

## TLC Rf 预测（rfpred，可选）

`backend/vendor/rfpred/` 是离线模型脚本（构建便携版时会带进包），但它依赖
lightgbm + rdkit，只测到 Python 3.11，所以不装进主环境，而是通过外部独立的
conda 环境以子进程调用：`conda create -n rfpred python=3.10` 并装 lightgbm/rdkit，
或设置环境变量 `ELN_RFPRED_PY` 指向该环境的 `python.exe`。没有可用环境时
`/api/rf/predict` 返回 503，界面会显示提示，不影响其它功能。

## 本机找回管理员密码

登录页的「找回管理员密码」只在回环地址 + 本机 Host + 自定义校验头下可用，
不会额外弹出系统确认框；找回副本用当前 Windows 用户级 DPAPI 加密
（换机器/换系统用户解不开）。注意：同一 Windows 用户下的任意本地进程仍可能
调用该接口，不需要找回时请删除 `data/recovery/` 下的找回副本。也可以不走 HTTP，
直接在本机终端运行 `python 密码找回\recover_admin.py [管理员名]`
（说明与账户密码清单见 `密码找回/README.md`、`密码找回/accounts.csv`）。

## P0 完善项（2026-12-29 起）

- **存量与库存联动**：药剂详情/编辑框的「用量」改称「存量」；新增层级库位
  `location_path`（如 `冷藏冰箱A/2层/盒03/A1`）。添加/修改/清空/删除带 `actual`（g）
  的关联组分时，按 `deduct_key=component:<id>:sample:<sid>` 自动扣减或冲销存量：
  同一样品改实际量按差额调整，清空/删除/换样品会回补；超库存只记实际扣到的量。
  锁定或已签名样品拒绝库存改动（423）。手动登记在详情「记消耗 / 扣减」，
  流水表 `stock_consumption`；`GET /api/inventory/alerts?days=30` 返回
  `expired` / `expiring` / `low_stock` / `empty` 四类预警；「设置 → 库存」可看流水。
- **结构检索**：`GET /api/search/structure?q=&mode=substructure|similarity|exact|inchikey`
  （RDKit 本地）覆盖药剂与反应式各片段；列表右上角「更多」→「结构检索」。
- **审计追踪**：`audit_log` 追加式记录并通过 SHA-256 链 + `meta.audit_anchor` 链尾
  锚点校验；界面与 HTTP 不再提供审计读取入口，改用本机只读 CLI
  `python tools\eln_diag.py audit tail|verify|export`（见「日志、审计与排障」）；
  覆盖药剂/反应/组分/笔记块/绘制/附件/集合/模板/导入/版本恢复/分支/定稿/签名/解锁/
  库存消耗等写操作。锚点是同库锚点，可防尾部删除/清空等局部改库；不记录查询与设置变更。
- **电子签名**：签名可选含义（作者/复核/批准）；可选 RFC 3161 TSA URL（或
  `ELN_TSA_URL`）。时间戳请求在写锁外进行，落库前复核哈希未变；TSA 令牌必须通过
  CMS 签名、messageImprint、timeStamping 用途、有效期与**受信任证书链**校验。
  信任根默认取系统/certifi，也可用 `ELN_TSA_CA_FILE` 指向 PEM/DER 根证书；
  TSA URL 只允许 http/https 且解析结果须为公网地址（本地测试可设
  `ELN_ALLOW_PRIVATE_TSA=1`）。未配置 TSA 时明确记为本地时间戳，不伪造 RFC 3161。
- **条码 / 二维码**：详情「标签码」显示二维码与短码，列表「扫码定位」支持
  `ELN2:S:<id>` / `ELN2:R:<id>` / `ELN2-S-<id>` / `ELN2-R-<id>` 或纯数字；
  打印设置字段新增 `qr`（二维码）与 `barcode`（Code128），可直接打印到标签。

## 双库与迁移（2026-12-30）

- **药剂库 / 反应库同级**：每类各有一个默认库（禁删整库、禁改名、不可挂到其它库下，
  也不可锁定或签名归档；默认库不显示行操作按钮）；
  药剂只能归 `kind='sample'` 的库，反应只能归 `kind='reaction'` 的库，跨类归属由接口拒绝。
  删除普通库时条目迁到同类默认库。子库入口暂时关闭；旧库/旧备份若仍带 `parent_id`，
  锁定/解锁按子树兼容处理，删除父库时直属子库上提到默认库，不级联误删。
- **库级锁定 / 批量签名**：非默认库可一键定稿锁定、解锁或批量签名归档；锁定时记录只读，
  且禁止在该库新增/移入/分支/改名/删库；已签名记录仍需归档密码逐条解锁，库解锁不会
  绕过正式签名。删除库在账户模式下需输入当前账户登录密码二次确认。
- **整库备份**：侧栏「备份」直接落盘到项目 `Downloads/`（账户模式按用户子目录存放并计入
  账户配额）；「设置 → 备份」仍提供管理员整库用户数据备份/恢复。
- **一次性迁移**：旧库首次打开会补建两个默认库，并把 `collection_id IS NULL` 或仍挂在
  反应集合下的药剂统一归入药剂库（旧「全局药剂」沿用「尿嘧啶核苷库」名），完成后写入
  `meta.dual_libraries_migrated`。之后重命名/删除该库不会在重启时被重新建出来。
- **发送到库**：复制一条药剂（含结构、绘图、笔记块、附件）到另一个药剂库，原记录不变；
  副本重新生成 `created/updated`，不带锁定与签名状态。
- **按库导出**：药剂库的 `.eln` / Markdown 包只含该库药剂；反应库导出本库反应 +
  被这些反应组分实际关联的药剂（跨所有药剂库）；整库导出仍包含全部药剂与反应。
- **旧版 v2 药剂签名**：双库改造新增 `samples.name_en` 之前签下的样品签名缺少该键，
  验签时按 `legacy-v2` 兼容；当前 `name_en` 非空时不再走兼容分支，修改该字段仍会验签失败。
- **前端**：编辑已有药剂可改所属药剂库；切换库类型会清空跨类标签筛选；普通库行悬停提供
  锁定、批量签名、重命名、删除；默认库无行操作；旧版被定稿/签名锁住的药剂会显示「解锁」
  入口（所属库锁定时需先在侧栏解锁本库）。外部浏览器打开附件/打印/标签使用 5 分钟票据，
  前端在页面停留期间会自动续期。

## 反应标签与多选导出（2026-12-31）

- **标签随导出保留**：反应和药剂的彩色标签（如「成功」「失败」「反应不完全」）按名称
  写入单条/批量 PDF、DOCX、Markdown（frontmatter + 字段表）、`.eln`（`record.json`、
  `record.md`、RO-Crate `keywords`）、A4 打印页，以及 ISA-Tab / AnIML 元数据；
  无标签的记录不显示空标签内容。
- **反应列表多选导出**：反应页签列表右上角点 `⋯` → 「多选导出反应（PDF / .eln）」，
  勾选若干反应后：
  - 点「合并 PDF」→ 生成目录 + 所选反应的合并 PDF 报告（最多 50 条，未勾选的不导出）；
  - 点「.eln」→ 只打包所选反应，以及这些反应组分实际关联的药剂，方便只交换部分实验；
  - 导出后显示文件名/落盘路径，可直接打开 `exports/` 文件夹；导出内容含标签。
- 接口对应：`POST /api/batchpdf` 用 `ids` 指定反应；`GET /api/export/eln?ids=1,2`
  或 `POST /api/export/save {"fmt":"eln","ids":[1,2]}` 导出所选反应。`ids` 与 `collection`/
  `oid` 互斥；未勾选的记录及其专属关联药剂不会进入 `.eln` 包。

## 已知边界

- 账户配额按「库文件 + attachments 目录实际占用 + exports」计算（attachments 包含已删除登记但尚未清理的孤儿文件）；删除附件登记不会释放配额，需在备份页「清理未登记附件」后才释放。
- 用户数据备份/恢复的附件按「根附件 + 每个账户 `users/<uid>/attachments`」布局保存与回写；旧版子管理员备份的顶层附件不会覆盖根附件。
- 账户模式是「使用层面隔离」，不是加密库；会话持久化在 `data/sessions.json`
  （当前 Windows 用户级 DPAPI 加密，15 天有效）。
- 附件上传走**流式 multipart**（`POST /api/attachments/stream`，不整体进内存）：
  单个附件 **≤64MB** 直接上传；**>64MB 采用授权制**——前端先确认本次上传
  （`POST /api/attachments/authorize` 签发一次性 token，绑定 用户/归属/文件名/字节数，
  120 秒有效、用一次作废；每次超限上传都要重新确认，可重复请求）；硬上限 512MB，
  按 Content-Length + 实际写入字节数双重限制，边读边写临时文件。旧 base64 接口
  `/api/attachments` 保留兼容。附件是业务数据（`data/attachments/`），不是缓存。
- 反应式可用 Ketcher 绘制（带箭头的 rxn 会落库，kind=scheme），详见上表「绘制」。
- `22_ELN` 一行未改；`store.delete_collection` 在「删默认集合」时的 Row 绑定 bug
  在本项目里绕开了，未回改上游。
- 结构输入边界（2026-12-28 暴力测试后）：SMILES 上限 **500 字符**（上限内会解析，
  不再写死写锁；真实库当前最长 73 字符）；molfile/V2000/V3000 文本上限 500,000 字符。
  超限返回 400；不再允许超长 SMILES 拖住全部写请求。
- 请求数值：记录 ID / 整数字段超过 SQLite 64 位范围或计算溢出返回 **422**；不存在的
  集合或父集合外键返回 **400**（不再 500）。
- 附件文件名：Windows 保留设备名（CON/NUL/AUX/COM1…/LPT1…）与控制字符/非法字符
  （`< > : " | ? *`）在写临时文件前拒绝（400）；`../` 等路径仍只保留 basename，
  不会逃出附件目录。
- 笔记块 `content` 允许历史自由结构；打印/PDF/DOCX/Markdown/打包遇到坏类型时安全
  降级为文本，不再 500；详情接口对旧坏块返回前端可渲染的安全类型。
