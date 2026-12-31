# -*- coding: utf-8 -*-
"""生成公开版 14_ELN_public 的 README / 第三方声明 / LICENSE / .gitignore。"""
from __future__ import annotations

from pathlib import Path

README = """# ELN 2.0 — 电子实验记录本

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
"""

NOTICES = """# 第三方开源组件声明

本项目依赖以下开源软件与库，版权归各自作者所有，按其各自许可证分发。

## 后端（Python）

| 组件 | 许可证 |
|---|---|
| FastAPI | MIT |
| Uvicorn | BSD-3-Clause |
| python-multipart | Apache-2.0 |
| pywebview | BSD-3-Clause |
| RDKit | BSD-3-Clause |
| ReportLab | BSD-3-Clause |
| python-docx | MIT |
| Pillow | HPND |
| cryptography | Apache-2.0 / BSD-3-Clause |
| pypdf | BSD-3-Clause |
| lxml | BSD-3-Clause |
| fpdf2 | LGPL-3.0-or-later |
| pywin32 | PSF-2.0 |
| numpy | BSD-3-Clause |
| pandas | BSD-3-Clause |
| openpyxl | MIT |
| pypinyin（可选，缺失时降级系统排序） | MIT |
| PyInstaller（仅构建期） | GPL-2.0-or-later with bootloader exception |

## 前端（Node.js）

| 组件 | 许可证 |
|---|---|
| React / React DOM | MIT |
| lucide-react | ISC |
| Vite | MIT |
| Tailwind CSS | MIT |
| TypeScript | Apache-2.0 |
| @vitejs/plugin-react | MIT |
| Playwright（仅测试） | Apache-2.0 |

## 内置前端组件

| 组件 | 许可证 |
|---|---|
| Ketcher（结构式编辑器，随包分发构建产物） | Apache-2.0 |

## 字体

PDF 导出使用操作系统自带字体（宋体 / 微软雅黑 / Times New Roman），字体文件不随本软件分发，
其许可由各自权利人规定。
"""

LICENSE = """MIT License

Copyright (c) 2026 ELN 2.0 contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

GITIGNORE = """# 运行期数据（绝不入库）
data/
user_backups/
*.lnk
*.log

# 私密与构建产物
密码找回/
_release/
_build/
dist/
__pycache__/
*.py[cod]
.venv/
venv/
node_modules/
.pytest_cache/
"""

DOC_FILES = {
    "README.md": README,
    "THIRD-PARTY-NOTICES.md": NOTICES,
    "LICENSE": LICENSE,
    ".gitignore": GITIGNORE,
}


def write_docs(dst: Path) -> None:
    for name, text in DOC_FILES.items():
        (dst / name).write_text(text, "utf-8")
