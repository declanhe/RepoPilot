# RepoPilot

[![CI](https://github.com/declanhe/RepoPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/declanhe/RepoPilot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](pyproject.toml)

> **开源项目智能导览**：把陌生的 Python 仓库变成可提问、可阅读、可评估影响的本地知识库。

RepoPilot 导入仓库后，用 AST 建立符号级索引、调用图与模块依赖图，再结合 **混合检索（BM25 + 向量 + GraphRerank）** 与 LLM，回答三类问题：

- 某个功能**在哪里实现**，调用流程是什么？—— 智能问答
- 想读懂某个功能，**应该按什么顺序看代码**？—— 学习路径
- 改一个函数 / 类 / 模块，**会波及哪些调用方、模块、测试和入口**？—— 影响分析

全部在本机运行：代码和问题不会上传，索引保存在本地。

| 项目概览（含新手快捷任务） | 30 秒上手指南（首次打开自动弹出） |
| --- | --- |
| ![项目概览](docs/screenshots/overview.png) | ![新手指南](docs/screenshots/help.png) |
| **智能问答（带引用与证据面板）** | **代码图谱（模块依赖 / 调用关系）** |
| ![智能问答](docs/screenshots/ask.png) | ![代码图谱](docs/screenshots/graph.png) |
| **学习路径（调用图 + LLM 解读）** | **影响分析（风险评级与检查清单）** |
| ![学习路径](docs/screenshots/path.png) | ![影响分析](docs/screenshots/impact.png) |

---

## 写给第一次用的人：5 分钟上手

**它到底能干什么？** 把这三件事记住就够了：

1. **找功能**：问「Session 的重试逻辑在哪里处理？」→ 它告诉你具体文件和函数，还能点开看源码。
2. **读流程**：输入「requests.get 是如何发出请求的？」→ 它给你排一条从入口到目标函数的阅读顺序。
3. **查影响**：改代码前搜一下要改的函数 → 它列出哪些调用方、模块、测试会受影响。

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
| 证据 / 引用 `[1]` | 回答依据的源码片段；点 `[1]` 或右侧卡片可以直接跳到那一行 |
| 检索摘要 | 没有配置 LLM 时的回答：只列出找到的代码位置，不做自然语言总结 |
| 学习路径 | 从入口一路读到目标函数的推荐顺序，附带每一步的自检问题 |
| 影响分析 | 改动某个函数/类/模块后，可能被波及的调用方、模块、测试和入口 |

**常见问题（FAQ）：**

- **一定要配置大模型 Key 吗？** 不用。不配置也能检索、看图谱、做影响分析，问答会返回「检索摘要」；配置任意 OpenAI 兼容 Key 后解锁自然语言回答与学习路径解读（见「配置 LLM」）。
- **第一次为什么有点慢？** 首次需要下载约 470MB 的嵌入模型并计算向量；之后启动只需几秒，第一次提问还要加载模型约 15–20 秒。
- **支持什么语言的项目？** 目前主要解析 Python 仓库；Markdown / RST 文档作为问答和学习路径的背景材料。
- **怎么用自己的仓库？** 左侧「导入新项目」，填本地文件夹路径或 Git 地址；改完代码对同一目录重新导入即可更新索引。
- **数据会上传吗？** 不会。索引、向量和配置都在本机；只有调用 LLM 时会把检索到的代码片段发给你的模型服务商（也可以选择不配 LLM）。

更完整的使用与原理说明见下文。

---

## 功能特性

- **小白友好**：首次使用引导页、30 秒上手指南（自动弹出一次）、概览页三个「一键体验」快捷任务、每个页面都有说明文字与示例问题；未配置 LLM 时有明确的「检索模式」提示。
- **项目概览**：入口点、核心模块、高频被调用符号（自动排除测试辅助函数）、循环依赖、调用环与索引健康度。
- **智能问答**：多轮提问 + LLM 查询扩展；回答带 `[n]` 引用，右侧检索证据显示得分拆解与命中理由，点击可定位并高亮源码；每个回答可一键「用这个问题生成学习路径」。
- **代码图谱**：Canvas 力导向图，模块依赖图 / 调用关系图；滚轮缩放、拖拽平移与节点、点击节点看详情、双击聚焦，可从节点跳转影响分析 / 学习路径。
- **学习路径**：自动定位目标符号（避开入口、优先选调用链可达节点），用调用图最短路径 + 前置依赖生成阅读步骤，LLM 为每步补充「阅读要点」与「自检问题」。
- **影响分析**：反向调用闭包 + 模块依赖反向闭包，输出风险评级与理由、直接 / 间接调用方、受影响模块与上游模块、测试文件、入口点与检查清单；内置常用符号示例，不知道选什么也能一键试。
- **静态分析加强**：`@overload` 去重；调用解析覆盖同模块、import 绑定、`self/cls`、局部变量类型、返回类型推断与**多态派发**（如 `BaseAdapter.send → HTTPAdapter.send`）。
- **可解释重排（GraphRerank）**：无需外部 Cross-Encoder，融合 RRF、BM25、向量、符号名匹配、调用图邻近与意图特征。
- **开箱即用**：首次引导、一键加载示例项目、自动下载嵌入模型、未配置 LLM 也能以纯检索模式运行。

---

## 快速开始

### 方式一：Windows 一键（推荐）

前置：Python 3.10+（推荐 3.12）或 [uv](https://docs.astral.sh/uv/)；`git` 可选（用于克隆示例仓库，没有时会自动改用 zip 下载）。

1. 获取项目：
   ```powershell
   git clone https://github.com/declanhe/RepoPilot.git
   cd RepoPilot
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
git clone https://github.com/declanhe/RepoPilot.git
cd RepoPilot

python -m venv .venv
# Windows:        .venv\Scripts\activate
# macOS / Linux:  source .venv/bin/activate
pip install -r requirements.txt

python -m repopilot fetch-model     # 下载嵌入模型（约 470MB；已存在则跳过）
python -m repopilot serve --port 8765
```

macOS / Linux 也可以直接运行 `./start.sh`：缺少虚拟环境时会自动创建。

### 方式三：从源码安装为命令（可选）

```bash
pip install -e .
repopilot serve --port 8765
```

> 首次加载嵌入模型需要约 15–20 秒，服务启动后会在后台预热。  
> **安全提示**：服务默认只监听 `127.0.0.1` 且没有鉴权，适合本机使用；不要直接暴露到公网。如需多人使用，请在前方加反向代理与认证。

---

## 配置 LLM（可选）

不配置也能用：问答会返回检索证据摘要，检索、图谱、影响分析、学习路径模板均不受影响。想要完整的问答与 LLM 解读，复制配置并填入任意 OpenAI 兼容接口即可：

```bash
cp .env.example .env      # Windows: copy .env.example .env
```

`.env.example` 里有 DeepSeek / OpenAI / 本地 Ollama 三种示例。核心配置：

| 环境变量 | 说明 | 默认 |
| --- | --- | --- |
| `REPOPILOT_LLM_BASE_URL` | OpenAI 兼容接口地址（`/v1`） | 未设置 |
| `REPOPILOT_LLM_API_KEY` | API Key | 未设置 |
| `REPOPILOT_LLM_MODEL` | 模型名 | 未设置 |
| `REPOPILOT_LLM` | 设为 `off` 可彻底关闭 LLM | `on` |
| `REPOPILOT_EMBED_MODEL` | 嵌入模型（sentence-transformers 名称或本地路径） | `models/multilingual-e5-small` |
| `REPOPILOT_DATA_DIR` | 索引存储目录 | `data/projects` |
| `REPOPILOT_MODEL_DIR` | 模型目录 | `models/multilingual-e5-small` |

兼容旧变量名 `LOCAL_LLM_*`、`OPENAI_*`、`DEEPSEEK_API_KEY`（便于复用已有环境）。

---

## 使用说明

### 网页端

在左侧选择项目后：

| 页面 | 用途 | 示例 |
| --- | --- | --- |
| 项目概览 | 看结构、入口点、核心模块、循环依赖 | 点击入口 / 核心模块可跳转源码或图谱 |
| 智能问答 | 功能定位、调用流程、多轮追问 | “Session 的重试逻辑在哪里处理？” |
| 代码图谱 | 模块依赖 / 调用关系探索 | 切换「调用关系」，聚焦 `Session.send`，点击节点看调用方 |
| 学习路径 | 生成从入口到目标实现的阅读路线 | “requests.get 是如何发出请求并拿到响应的？” |
| 影响分析 | 修改前评估波及面 | 搜索 `Session.request` → 风险 82/100、影响 8 个入口点 |

点击「导入新项目」可随时索引本地目录或 Git 仓库；改完代码后可对同一目录重新导入以更新索引。

### 命令行

```bash
# 索引与管理
python -m repopilot ingest D:\path\to\repo --name myrepo   # --no-tests / --no-embed 可选
python -m repopilot projects
python -m repopilot demo                                   # 克隆并索引示例项目 requests
python -m repopilot fetch-model                            # 下载嵌入模型（--force 重下）

# 检索与问答
python -m repopilot search requests "redirect"             # --mode bm25|dense|hybrid|hybrid_rerank
python -m repopilot ask requests "Session 的重试逻辑在哪里处理？"   # --no-llm

# 分析
python -m repopilot impact requests Session.send           # --json
python -m repopilot path requests "requests.get 如何发出请求？" --target Session.request
python -m repopilot graph requests --kind call --focus symbol:requests.sessions.Session.send

# 评测与服务
python -m repopilot eval          # 输出 eval/report.md
python -m repopilot serve --port 8765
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
 └─ 下游：问答（带引用）/ 学习路径（调用图 BFS + LLM 解读）/ 影响分析（反向闭包 + 风险评分）
```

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
- 源码检出运行时数据放在项目内；通过 `pip install` 使用时默认放在 `~/.repopilot/`。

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
- 查询扩展结果缓存于 `eval/expansions.json` 以保证可复现；删除该文件并配置可用 LLM 后重跑 `python -m repopilot eval` 可重新生成。17 题规模较小，结果用于消融对比而非绝对性能结论。

---

## 测试

```bash
python -m pytest tests/test_core.py -q
# 25 passed
```

覆盖：分词与复数归一、AST 符号与 `@overload` 去重、局部变量类型推断调用解析、入口识别、模块循环检测、文档分块、无向量时 BM25 退化、测试分块剔除、重排整词匹配、影响分析（直接/间接/类成员/模块）、学习路径（显式与自动目标）、图谱子图、首次引导页与接口校验、示例项目快速路径、模型名称可移植性、FastAPI 端到端冒烟。

想参与改进？请看 [CONTRIBUTING.md](CONTRIBUTING.md)；遇到问题或想法欢迎提 Issue（仓库已带模板）。

---

## 目录结构

```
RepoPilot/
├─ repopilot/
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
