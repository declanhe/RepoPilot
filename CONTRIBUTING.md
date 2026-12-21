# 参与贡献

感谢愿意改进 CodeAtlas！无论是修 bug、补文档、优化界面还是提建议都非常欢迎。

## 开发环境

```bash
git clone https://github.com/declanhe/CodeAtlas.git
cd CodeAtlas

uv venv .venv --python 3.12          # 或者 python -m venv .venv
uv pip install --python .venv/bin/python -r requirements.txt   # Windows 用 .venv\Scripts\python.exe
# 只跑测试的话，装轻量依赖即可：
#   pip install fastapi "uvicorn[standard]" python-multipart python-dotenv httpx numpy pytest
```

- 启动开发服务：`python -m codeatlas serve --port 8765`
- 运行测试：`python -m pytest tests/test_core.py -q`
- 运行评测：`python -m codeatlas eval`（需要先有已索引的 requests 项目）

## 目录速览

| 路径 | 作用 |
| --- | --- |
| `codeatlas/ingest/` | 遍历仓库、AST 解析、模块/调用图构建、持久化 |
| `codeatlas/retrieval/` | 分词、BM25、向量、混合检索、GraphRerank |
| `codeatlas/analysis.py` | 概览、符号查找、影响分析、学习路径、图谱子图 |
| `codeatlas/qa.py` | 查询扩展与带引用问答 |
| `codeatlas/static/` | 前端页面（无构建步骤，直接改 `index.html` / `css/app.css` / `js/app.js`） |
| `codeatlas/bootstrap.py` | 嵌入模型下载、示例项目准备 |
| `eval/` | 评测数据集与消融脚本 |
| `tests/` | 单元与 API 测试（不依赖真实模型，运行很快） |

## 提交 Pull Request

1. 从 `main` 开一个分支，例如 `feat/xxx` 或 `fix/xxx`。
2. 保持改动聚焦；界面或行为有变化时，同步更新 `README.md` 与截图。
3. 确保 `python -m pytest tests/test_core.py -q` 全部通过。
4. 在 PR 描述中说明：改了什么、为什么、如何验证（截图更好）。

## 代码风格

- Python 3.10+，尽量保持标准库 + 现有依赖，避免引入重型新依赖。
- 前端保持纯 HTML/CSS/JS，不引入构建工具与外部 CDN。
- 面向用户的文案请尽量通俗易懂——我们的目标之一是让刚入行的小白也能看懂。

## 安全问题

请不要在 Issue 中粘贴 API Key、`.env` 内容或私有仓库代码；发现安全问题时请通过仓库主页的联系方式私下告知。
