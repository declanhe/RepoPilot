# CodeAtlas

[![CI](https://github.com/declanhe/CodeAtlas/actions/workflows/ci.yml/badge.svg)](https://github.com/declanhe/CodeAtlas/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](pyproject.toml)

> **CodeAtlas — AI-powered Codebase Intelligence**：输入一个 GitHub 仓库，系统自动理解整体结构，回答代码问题、定位实现位置、追踪代码出处、分析模块关系，帮助开发者读懂和修改陌生项目。

CodeAtlas 面向刚入行的开发者和需要接手陌生代码库的人。导入一个 Python 仓库后，它会自动完成四项核心能力：

| 核心能力 | 你能做什么 |
| --- | --- |
| **仓库解析** | 导入 GitHub 项目或本地目录，自动识别文件、解析 AST，为函数 / 类 / 方法建立符号级索引 |
| **智能问答** | 用自然语言询问项目结构、函数作用、业务流程，支持多轮追问 |
| **代码溯源** | 每个回答下方自动给出：实现位置（文件 + 行号）、核心函数、调用链、内部调用 / 被谁调用、为什么相关，以及带行号的代码片段 |
| **架构分析** | 自动识别技术栈（Web 框架、数据库、测试框架等）与目录结构，用交互图展示模块依赖和调用关系 |

此外还提供两个辅助工具：**学习路径**（沿调用图给出从入口到目标实现的阅读顺序）和 **影响分析**（改代码前评估会波及哪些调用方、模块、测试和入口）。

全部在本机运行：代码和问题不会上传，索引保存在本地。

| 项目概览（含新手快捷任务） | 30 秒上手指南（首次打开自动弹出） |
| --- | --- |
| ![项目概览](docs/screenshots/overview.png) | ![新手指南](docs/screenshots/help.png) |
| **智能问答（带代码溯源）** | **架构分析（技术栈 + 模块依赖图）** |
| ![智能问答](docs/screenshots/ask.png) | ![架构分析](docs/screenshots/graph.png) |
| **学习路径（调用图 + LLM 解读）** | **影响分析（风险评级与检查清单）** |
| ![学习路径](docs/screenshots/path.png) | ![影响分析](docs/screenshots/impact.png) |

---

## 写给第一次用的人：5 分钟上手

**它到底能干什么？** 把这三件事记住就够了：

1. **找功能**：问「Session 是如何把 Request 组装成 PreparedRequest 的？」→ 回答会给出文件、函数、调用链和「为什么相关」，点任意位置就能看源码。
2. **读流程**：输入「requests.get 是如何发出请求的？」→ 它给你排一条从入口到目标函数的阅读顺序。
3. **看架构 / 查影响**：在「架构分析」里看项目用了什么技术栈、模块怎么依赖；改代码前做「影响分析」，看看会波及哪些调用方和测试。

**三步跑起来：**

1. 双击 `setup.bat`（只有第一次需要，会自动装依赖和下载模型）→ 双击 `start.bat`，浏览器打开 `http://127.0.0.1:8765`。
2. 在欢迎页点 **「加载示例项目 requests」**，等 1–2 分钟。
3. 进入「项目概览」，点 **「第一次用？从这三个任务开始」** 里的任意卡片——示例问题和目标都帮你填好了，点一下就能看到结果。

> 页面上还有任何疑问，随时点击左侧 **「使用帮助」** 打开 30 秒指南。

**几个名词，用大白话解释：**

| 名词 | 意思 |
| --- | --- |
| 符号 | 代码里的函数、类、方法或模块（不再是一整段文本） |
| 入口点 | 程序开始执行的地方，例如 `get()`、CLI 命令、`if __name__ == "__main__"` |
| 调用边 / 调用图 | 「A 调用了 B」这样一条关系，连起来就是调用图；箭头表示调用方向 |
| 代码溯源 | 回答下方的那块信息：它位于哪个文件第几行、是哪个函数、调用链是什么、为什么认为它和问题有关 |
| 证据 / 引用 `[1]` | 回答依据的源码片段；点 `[1]` 或右侧卡片可以直接跳到那一行 |
| 检索摘要 | 没有配置 LLM 时的回答：只列出找到的代码位置，不做自然语言总结 |
| 技术栈 | 项目用到的第三方库与框架，例如 `requests`、`pytest`、`fastapi` |
| 影响分析 | 改动某个函数/类/模块后，可能被波及的调用方、模块、测试和入口 |

**常见问题（FAQ）：**

- **一定要配置大模型 Key 吗？** 不用。不配置也能检索、看架构分析、看代码溯源、做影响分析，问答会返回「检索摘要」；配置任意 OpenAI 兼容 Key 后解锁自然语言回答与学习路径解读（见「配置 LLM」）。
- **代码溯源会让模型编造吗？** 不会。溯源卡片里的文件路径、行号、核心函数、调用链和代码片段全部来自代码解析与调用图，由程序生成，不经过 LLM。
- **第一次为什么有点慢？** 首次需要下载约 470MB 的嵌入模型并计算向量；之后启动只需几秒，第一次提问还要加载模型约 15–20 秒。
- **支持什么语言的项目？** 目前主要解析 Python 仓库；Markdown / RST 文档作为问答和学习路径的背景材料。
- **怎么用自己的仓库？** 左侧「导入新项目」，填本地文件夹路径或 Git 地址；改完代码对同一目录重新导入即可更新索引。
- **数据会上传吗？** 不会。索引、向量和配置都在本机；只有调用 LLM 时会把检索到的代码片段发给你的模型服务商（也可以选择不配 LLM）。

更完整的使用与原理说明见下文。

---

## 功能特性

- **小白友好**：首次使用引导页、30 秒上手指南（自动弹出一次）、概览页三个「一键体验」快捷任务、每个页面都有说明文字与示例问题；未配置 LLM 时有明确的「检索模式」提示。
- **项目概览**：入口点、核心模块、高频被调用符号（自动排除测试辅助函数）、循环依赖、调用环与索引健康度。
- **智能问答 + 代码溯源**：多轮提问 + LLM 查询扩展；回答带 `[n]` 引用，回答下方渲染「代码溯源」卡片：主位置、核心函数签名与说明、调用链、内部调用/被谁调用、为什么相关、带行号的高亮代码片段；右侧检索证据显示得分拆解与命中理由。
- **架构分析**：自动识别技术栈与目录结构（语言、布局、源码/测试/文档模块数、顶层目录），配合 Canvas 力导向图展示模块依赖与调用关系；支持缩放、平移、拖拽节点、点击查看详情、双击聚焦，并可跳转影响分析 / 学习路径。
- **学习路径**：自动定位目标符号（避开入口、优先选调用链可达节点），用调用图最短路径 + 前置依赖生成阅读步骤，LLM 为每步补充「阅读要点」与「自检问题」。
- **影响分析**：反向调用闭包 + 模块依赖反向闭包，输出风险评级与理由、直接 / 间接调用方、受影响模块与上游模块、测试文件、入口点与检查清单；内置常用符号示例。
- **静态分析加强**：`@overload` 去重；调用解析覆盖同模块、import 绑定、`self/cls`、局部变量类型、返回类型推断与**多态派发**（如 `BaseAdapter.send → HTTPAdapter.send`）。
- **可解释重排（GraphRerank）**：无需外部 Cross-Encoder，融合 RRF、BM25、向量、符号名匹配、调用图邻近与意图特征。
- **开箱即用**：首次引导、一键加载示例项目、自动下载嵌入模型、未配置 LLM 也能以纯检索模式运行。

---

## 快速开始

### 方式一：Windows 一键（推荐）

前置：Python 3.10+（推荐 3.12）或 [uv](https://docs.astral.sh/uv/)；`git` 可选（用于克隆示例仓库，没有时会自动改用 zip 下载）。

1. 获取项目：
   ```powershell
   git clone https://github.com/declanhe/CodeAtlas.git
   cd CodeAtlas
   ```
   （也可以直接在 GitHub 页面 Download ZIP 解压）
2. 双击 **`setup.bat`**：创建 `.venv`、安装依赖、下载约 470MB 的多语言嵌入模型（来自 ModelScope 镜像，已存在会跳过）。
3. 双击 **`start.bat`**：启动并自动打开 <http://127.0.0.1:8765>。
4. 首次打开会出现引导页：
   - 点 **「加载示例项目 requests」** 一键克隆 `psf/requests` 并建立索引，体验全部功能；
   - 或点 **「导入本地仓库 / Git URL」** 索引自己的项目。

> `start.bat` 检测到缺少 `.venv` 时会自动调用 `setup.bat`。

### 方式二：命令行（Windows / macOS / Linux）

```bash
git clone https://github.com/declanhe/CodeAtlas.git
cd CodeAtlas

python -m venv .venv
# Windows:        .venv\Scripts\activate
# macOS / Linux:  source .venv/bin/activate
pip install -r requirements.txt

python -m codeatlas fetch-model     # 下载嵌入模型（约 470MB；已存在则跳过）
python -m codeatlas serve --port 8765
```

macOS / Linux 也可以直接运行 `./start.sh`：缺少虚拟环境时会自动创建。

### 方式三：从源码安装为命令（可选）

```bash
pip install -e .
codeatlas serve --port 8765
```

> 首次加载嵌入模型需要约 15–20 秒，服务启动后会在后台预热。  
> **安全提示**：服务默认只监听 `127.0.0.1` 且没有鉴权，适合本机使用；不要直接暴露到公网。如需多人使用，请在前方加反向代理与认证。

---

## 配置 LLM（可选）

不配置也能用：问答会返回检索证据摘要与代码溯源，检索、架构分析、影响分析、学习路径模板均不受影响。想要完整的问答与 LLM 解读，复制配置并填入任意 OpenAI 兼容接口即可：

```bash
cp .env.example .env      # Windows: copy .env.example .env
```

`.env.example` 里有 DeepSeek / OpenAI / 本地 Ollama 三种示例。核心配置：

| 环境变量 | 说明 | 默认 |
| --- | --- | --- |
| `CODEATLAS_LLM_BASE_URL` | OpenAI 兼容接口地址（`/v1`） | 未设置 |
| `CODEATLAS_LLM_API_KEY` | API Key | 未设置 |
| `CODEATLAS_LLM_MODEL` | 模型名 | 未设置 |
| `CODEATLAS_LLM` | 设为 `off` 可彻底关闭 LLM | `on` |
| `CODEATLAS_EMBED_MODEL` | 嵌入模型（sentence-transformers 名称或本地路径） | `models/multilingual-e5-small` |
| `CODEATLAS_DATA_DIR` | 索引存储目录 | `data/projects` |
| `CODEATLAS_MODEL_DIR` | 模型目录 | `models/multilingual-e5-small` |

兼容旧变量名 `REPOPILOT_*`、`LOCAL_LLM_*`、`OPENAI_*`、`DEEPSEEK_API_KEY`（便于复用已有环境）。

---

## 使用说明

### 网页端

在左侧选择项目后：

| 页面 | 用途 | 示例 |
| --- | --- | --- |
| 项目概览 | 看结构、入口点、核心模块、循环依赖 | 点击入口 / 核心模块可跳转源码或架构分析 |
| 智能问答 | 功能定位、调用流程、多轮追问；回答下方附「代码溯源」 | “Session 是如何把 Request 组装成 PreparedRequest 的？” |
| 架构分析 | 技术栈识别、目录结构、模块依赖 / 调用关系图 | 切换「调用关系」，聚焦 `Session.send`，点击节点看调用方 |
| 学习路径 | 生成从入口到目标实现的阅读路线 | “requests.get 是如何发出请求并拿到响应的？” |
| 影响分析 | 修改前评估波及面 | 搜索 `Session.request` → 风险 82/100、影响 8 个入口点 |

点击「导入新项目」可随时索引本地目录或 Git 仓库；改完代码后可对同一目录重新导入以更新索引。

### 命令行

```bash
# 索引与管理
python -m codeatlas ingest D:\path\to\repo --name myrepo   # --no-tests / --no-embed 可选
python -m codeatlas projects
python -m codeatlas demo                                   # 克隆并索引示例项目 requests
python -m codeatlas fetch-model                            # 下载嵌入模型（--force 重下）

# 检索与问答
python -m codeatlas search requests "redirect"             # --mode bm25|dense|hybrid|hybrid_rerank
python -m codeatlas ask requests "Session 的重试逻辑在哪里处理？"   # --no-llm

# 分析
python -m codeatlas impact requests Session.send           # --json
python -m codeatlas path requests "requests.get 如何发出请求？" --target Session.request
python -m codeatlas graph requests --kind call --focus symbol:requests.sessions.Session.send

# 评测与服务
python -m codeatlas eval          # 输出 eval/report.md
python -m codeatlas serve --port 8765
```

---

## 架构与关键设计

```
仓库
 ├─ walker ── 过滤 .git / venv / node_modules / 大文件，识别 src layout，收集 .py 与文档
 ├─ parser ── AST：函数 / 方法 / 类 / 模块、签名、docstring、调用点、
 │            局部变量类型 (var_types)、返回类型 (returns_raw)、@overload 去重
 ├─ resolver ─ 调用解析（按置信度）：
 │      self/cls 方法 → 同模块路径 → import 绑定展开 → 局部变量类型推断 →
 │      返回类型推断（adapter = self.get_adapter() → BaseAdapter）→
 │      多态派发（BaseAdapter.send → HTTPAdapter.send，低置信度标注 [多态派发]）→ 唯一名回退
 ├─ graph ── 模块依赖边；入口识别（main guard / main() / CLI-Web 装饰器 / api.py / __init__ 导出）；
 │            Tarjan 强连通分量检测模块循环与调用环
 ├─ chunks ─ 符号级代码块 + 类概览 + 文档章节块 → 本地 e5-small 向量
 └─ 持久化 ─ data/projects/<slug>/（meta / chunks / symbols / call_edges / module_graph / embeddings.npy）

查询
 ├─ expand_query（LLM）：多轮改写 + 英文检索关键词（未配置 LLM 时退化为启发式）
 ├─ 混合召回：BM25（snake/camel 拆分、复数归一、中文二元组）+ Dense + RRF
 ├─ 默认剔除测试文件分块（查询含「测试/test」才纳入）
 ├─ GraphRerank：可解释的图感知重排
 └─ 下游：
      问答 → 回答文本 + 结构化「代码溯源」（位置 / 核心函数 / 调用链 / 相关函数 / 原因 / 代码片段）
      架构分析 → 技术栈识别 + 目录结构 + 模块依赖图 / 调用关系图
      学习路径 → 调用图 BFS + 前置依赖 + LLM 阅读要点
      影响分析 → 反向调用闭包 + 模块依赖反向闭包 + 风险评分
```

### 代码溯源（回答下方的「代码溯源」卡片）

这部分**完全由代码解析与检索分数确定性生成，不经过 LLM**，因此不会出现模型编造行号的问题：

- **实现位置**：排名第一的代码证据对应的文件路径与行号区间，点击可打开完整源码并高亮定位。
- **核心函数**：类型徽标、函数/类名、签名、首行文档说明。
- **调用链**：从程序入口沿调用边 BFS 到该函数的最短路径（如 `request → Session.request → Session.prepare_request`）。
- **内部调用 / 被谁调用**：该符号直接调用与被调用的业务函数（过滤测试辅助函数），每个都可点击跳转。
- **为什么相关**：来自检索过程的真实依据，如符号名匹配、BM25 关键词命中、向量相似度、调用图邻近、被多少处代码调用等。
- **代码片段**：该符号前 14 行带行号的高亮源码（可点击打开完整代码）。

### 架构分析

- **技术栈识别**：从模块的 import 中统计第三方库（排除 Python 标准库、本地包与 Python 2 兼容分支噪声），映射为中文类别与说明（如 Web 框架、数据库 / ORM、大模型 / NLP、测试框架等）。
- **项目结构**：识别主要语言、目录布局（如 `src` 布局 / 平铺布局）、源码 / 测试 / 文档模块数、顶层目录的模块与符号分布。
- **交互图谱**：模块依赖图与调用关系图（Canvas 力导向布局），支持聚焦、缩放、平移、拖拽节点、点击查看详情与跳转影响分析 / 学习路径。
- 说明：当前使用 Python 标准库 `ast` 解析（零额外原生依赖）；若后续需要支持多语言，可在 `codeatlas/ingest/parser.py` 旁接入 Tree-sitter 解析器而不影响上层检索与分析逻辑。

### GraphRerank 特征

- 基础分：`0.55 × (0.40·RRF + 0.35·BM25归一 + 0.25·向量归一)`
- 符号名精确命中（整词匹配，避免 `head` 命中 `header`）：qualname `+0.45`；函数/方法名 `+0.32`；类名 `+0.16`
- 符号名 token 重合：`+0.035 × 重合数`（上限 `+0.18`）
- 调用图邻近 `+0.055~0.075`；同模块上下文 `+0.02`
- 意图：文档 `+0.14`（方法类降权 `-0.05`）；模块/架构 `+0.11`；测试 `+0.07`（非测试意图下测试分块降权）

### 影响分析

- 目标为类时种子包含类与全部方法；目标为模块时种子为该模块所有符号。
- 沿调用边反向 BFS 得到直接（depth=1）/ 间接（depth≥2）调用方；同时计算模块依赖反向闭包与受影响测试（调用可达 + 文本引用）。
- 风险分由间接调用方数量、直接调用方数量、是否公开接口、是否影响入口点、是否类、代码行数综合得出，输出 高 / 中 / 低。

### 数据与可移植性

- 索引中的模型名保存为相对标识 `models/multilingual-e5-small`，换机器可自动解析到本地模型目录。
- `.env`、`data/`、`models/`、`sample_repo/` 已加入 `.gitignore`，不会把密钥、索引或第三方仓库推送到远端。
- 源码检出运行时数据放在项目内；通过 `pip install` 使用时默认放在 `~/.codeatlas/`。

---

## 评测

17 道人工标注问题（10 中文 + 7 英文，覆盖 sessions / adapters / models / auth / utils / cookies / hooks），标注见 `eval/datasets.json`，完整报告见 [`eval/report.md`](eval/report.md)。

| 检索策略 | Hit@1 | Hit@3 | Hit@5 | MRR | FileHit@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25（仅关键词） | 5.9% | 23.5% | 35.3% | 0.1441 | 64.7% |
| Dense（仅向量） | 23.5% | 35.3% | 35.3% | 0.2843 | 88.2% |
| Hybrid（RRF 融合） | 11.8% | 41.2% | 47.1% | 0.2402 | 100.0% |
| Hybrid + GraphRerank | 17.6% | 29.4% | 47.1% | 0.2637 | 82.3% |
| **Hybrid + GraphRerank + LLM 查询扩展（问答实际流程）** | **70.6%** | **94.1%** | **100.0%** | **0.8157** | **100.0%** |

- 中文查询直接检索英文代码效果很差（基础策略中文 Hit@1 为 0%）；LLM 查询扩展把中文问题转成英文 API / 标识符关键词后，完整流程 MRR 达 **0.8157**。
- GraphRerank 在没有查询扩展时对 Hybrid 有正向增益（MRR 0.2402 → 0.2637）。
- 查询扩展结果缓存于 `eval/expansions.json` 以保证可复现；删除该文件并配置可用 LLM 后重跑 `python -m codeatlas eval` 可重新生成。17 题规模较小，结果用于消融对比而非绝对性能结论。

---

## 测试

```bash
python -m pytest tests/test_core.py -q
# 27 passed
```

覆盖：分词与复数归一、AST 符号与 `@overload` 去重、局部变量类型推断调用解析、入口识别、模块循环检测、文档分块、无向量时 BM25 退化、测试分块剔除、重排整词匹配、影响分析（直接/间接/类成员/模块）、学习路径（显式与自动目标）、图谱子图、技术栈与项目结构识别、调用链与代码溯源结构、首次引导页与接口校验、示例项目快速路径、模型名称可移植性、FastAPI 端到端冒烟。

想参与改进？请看 [CONTRIBUTING.md](CONTRIBUTING.md)；遇到问题或想法欢迎提 Issue（仓库已带模板）。

---

## 目录结构

```
CodeAtlas/
├─ codeatlas/
│  ├─ config.py  llm.py  store.py  analysis.py  qa.py  server.py  cli.py  bootstrap.py
│  ├─ ingest/      walker.py  docs.py  parser.py  pipeline.py
│  ├─ retrieval/   tokenizer.py  bm25.py  embedder.py  hybrid.py  rerank.py
│  └─ static/      index.html  css/app.css  js/app.js  favicon.svg
│     └─ vendor/   Tabler、Tabler Icons、marked、DOMPurify、Inter、JetBrains Mono（全部本地化）
├─ eval/           datasets.json  run_eval.py  expansions.json  report.md  results.json
├─ tests/          test_core.py
├─ docs/screenshots/
├─ .github/        workflows/ci.yml  ISSUE_TEMPLATE/
├─ .env.example  .gitignore  LICENSE  pyproject.toml  requirements.txt
├─ setup.bat  start.bat  start.sh  CONTRIBUTING.md
└─ README.md
```

运行时生成（不入库）：`data/projects/`（索引）、`models/`（嵌入模型）、`sample_repo/`（示例仓库）、`.venv/`。

### REST API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 服务与 LLM 状态 |
| GET | `/api/projects` | 已索引项目列表 |
| POST | `/api/projects/demo` | 一键加载示例项目 requests |
| POST | `/api/projects/ingest` | 索引本地目录或 Git URL |
| GET | `/api/projects/{slug}/summary` | 概览 |
| GET | `/api/projects/{slug}/search?q=&mode=&top_k=` | 纯检索 |
| POST | `/api/projects/{slug}/ask` | 问答 `{question, history, use_llm, top_k}` |
| GET | `/api/projects/{slug}/symbols/search?q=` | 符号搜索 |
| GET | `/api/projects/{slug}/symbol/{symbol_id}` | 符号详情 / 调用方 / 被调用 / 导入 |
| GET | `/api/projects/{slug}/chunk/{chunk_id}` | 代码或文档分块 |
| GET | `/api/projects/{slug}/graph?kind=module\|call&focus=&depth=&limit=` | 图谱子图 |
| POST | `/api/projects/{slug}/learning-path` | 学习路径 `{goal, target_symbol_id, use_llm}` |
| POST | `/api/projects/{slug}/impact` | 影响分析 `{symbol_id}` |

交互式接口文档：<http://127.0.0.1:8765/api/docs>。

---

## 已知限制

- 代码解析以 **Python** 为主；其他语言文件不参与符号 / 调用分析，Markdown / RST / 文本会作为文档分块。
- 调用图基于静态启发式：动态属性、`getattr`、高阶回调等无法解析；多态派发边以较低置信度（0.55）标注。
- 中文查询强依赖 LLM 查询扩展；未配置 LLM 时建议用英文提问，或配置任意可用 Key。
- 暂不支持增量索引：改代码后需对目录重新 ingest；大仓库（数万文件）的索引时间与内存占用会明显上升，可先用 `--no-tests`；`--no-embed` 可跳过向量计算。
- 嵌入在 CPU 上计算：约 1000 分块需 1 分钟；首次加载模型约 15–20 秒。
- 前端面向桌面端优化，已做基础响应式；画布节点超过 42 个时默认只显示度最高的 18 个标签，悬停 / 选中显示其余标签。
- 服务默认无鉴权、仅本机监听；面向公网部署需自行加反向代理、认证与限流。

---

## 第三方资源与许可

本项目以 [MIT License](LICENSE) 开源。

- 前端组件：Tabler Core（MIT）、Tabler Icons（MIT）、marked（MIT）、DOMPurify（Apache-2.0 / MPL-2.0）、Inter 与 JetBrains Mono 字体（OFL）
- 嵌入模型：`intfloat/multilingual-e5-small`（MIT）
- 评测示例仓库：`psf/requests`（Apache-2.0），仅在本地按需克隆，不随项目分发
