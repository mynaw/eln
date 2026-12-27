# ELN 2.0 — 电子实验记录本

跨平台的本地优先电子实验记录本（Electronic Lab Notebook），面向化学与药物合成实验：
管理药剂与反应、绘制化学结构、记录实验步骤与笔记、追踪附件与版本、导出报告与标准交换包。

## 开发说明

本程序由**开发者提出想法与需求**，由 **DeepSeek 4.1f** 与 **Hy 4.1f** 协作完成开发。

## 主要功能

- **药剂全局库**：按「首数字 → 字母 → 中文拼音首字母」自然序排列，支持 SMILES 自动推导分子式/分子量、CAS 查询、安全与合规字段、角色标签。
- **反应记录**：组分与当量/摩尔量计算、产物固定排列表尾、反应式与结构图、操作步骤与笔记块、版本快照与恢复、定稿锁定与数字签名。
- **化学结构编辑**：内置 Ketcher 离线结构编辑器，支持 MOL V2000/V3000、SMILES、SDF 导入导出。
- **附件与检索**：三级目录附件管理、全文/子结构/相似度检索、按月日历、标签筛选与颜色。
- **备份与恢复**：用户自主选择备份文件恢复，恢复前自动生成预备份；支持多账户数据隔离与配额。
- **导出**：DOCX / PDF 报告、批量 PDF、RO-Crate 1.1 `.eln.zip` 标准交换包、Markdown、SDF、打印标签。
- **访问方式**：桌面壳（WebView2）与局域网网页端共用同一套前后端；默认离线运行。
- **电子签名（可选）**：反应导出右下角可附「实验人：手写签名 / 实验日期」，签名素材由使用者自行提供，本公开仓库**不包含任何签名图片**。

## 运行方式

### 便携版
解压发行包，直接运行 `ELN2.exe`。首次启动会在同目录创建空的 `data/` 存放记录，不修改系统其它位置。

### 源码版
```bash
# 后端依赖
pip install -r backend/requirements.txt
# 前端构建
cd frontend && npm install && npm run build
# Ketcher 构建（已随仓库附带 dist 时可跳过）
cd ../ketcher && npm install && npm run build
# 启动
python backend/run_dev.py
```
开发模式前端热更新：`cd frontend && npm run dev`，`/api` 自动代理到后端。

## 目录结构

| 路径 | 说明 |
|---|---|
| `backend/app/` | FastAPI 后端：API、账户与权限、导出、备份恢复、CAS、检索 |
| `backend/vendor/elncore/` | 化学与数据核心模块（结构、计量、导出、存储） |
| `backend/tests/` | 后端回归测试 |
| `frontend/src/` | React + TypeScript + Tailwind 前端 |
| `frontend/tests/` | Playwright 端到端测试（需本机 Edge） |
| `ketcher/` | Ketcher 结构编辑器工程与构建产物 |
| `assets/` | 应用图标等静态资源 |
| `tools/` | 构建与运维脚本 |

## 开源格式

本软件采用以下开放标准与格式，便于长期存档与跨工具交换：

| 格式 | 用途 |
|---|---|
| SQLite 3（Public Domain） | 本地实验记录数据库 |
| JSON（RFC 8259）、Markdown（CommonMark） | 结构化字段、笔记与元数据 |
| SMILES、MOL V2000/V3000、SDF | 化学结构与反应式 |
| RO-Crate 1.1（Apache-2.0 规范） | `.eln.zip` 跨 ELN 交换包 |
| SVG（W3C）、PDF（ISO 32000）、DOCX（ECMA-376） | 结构图与报告导出 |
| CSV（RFC 4180） | 数据表导入导出 |

## 隐私与数据

本公开仓库**仅含程序源码与静态资源**，不包含任何真实实验数据、生产数据库、用户附件、
账户凭据、CAS API 密钥、手写签名图片或个人路径信息。首次运行请自行初始化空数据库。

## 许可证

本项目采用 [MIT License](LICENSE)。第三方开源组件的许可与归属见
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。

## 免责声明

本软件按「现状」提供，不附带任何明示或默示担保。实验数据、合规判断与文书归档请由使用者
自行核对；涉及危险化学品、易制毒易制爆试剂的管理请遵循所在地区法律法规。
