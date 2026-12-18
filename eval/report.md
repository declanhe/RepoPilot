# RepoPilot 检索消融评测报告 — requests

- 生成时间：2026-12-19 00:10:31
- 项目索引：974 个分块（代码 817，文档 157），817 个符号，997 条调用边，107 条模块依赖边
- 嵌入模型：`models/multilingual-e5-small`
- 评测问题：17 道（人工标注目标符号与目标文件）
- 指标：**Hit@k** = 正确目标符号出现在 Top-k；**MRR** = 首个正确命中名次倒数；**FileHit@5** = Top-5 中任一分块属于目标文件

## 总体结果

| 检索策略 | Hit@1 | Hit@3 | Hit@5 | MRR | FileHit@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25（仅关键词） | 5.9% | 23.5% | 35.3% | 0.1441 | 64.7% |
| Dense（仅向量） | 23.5% | 35.3% | 35.3% | 0.2843 | 88.2% |
| Hybrid（BM25 + 向量，RRF 融合） | 11.8% | 41.2% | 47.1% | 0.2402 | 100.0% |
| Hybrid + GraphRerank（图感知重排） | 17.6% | 29.4% | 47.1% | 0.2637 | 82.3% |
| Hybrid + GraphRerank + LLM 查询扩展（问答实际流程） | 70.6% | 94.1% | 100.0% | 0.8157 | 100.0% |

## 分语言结果

| 检索策略 | 语言 | 题数 | Hit@1 | Hit@3 | MRR |
| --- | --- | ---: | ---: | ---: | ---: |
| BM25（仅关键词） | zh | 10 | 0.0% | 20.0% | 0.0667 |
| BM25（仅关键词） | en | 7 | 14.3% | 28.6% | 0.2548 |
| Dense（仅向量） | zh | 10 | 0.0% | 10.0% | 0.0333 |
| Dense（仅向量） | en | 7 | 57.1% | 71.4% | 0.6429 |
| Hybrid（BM25 + 向量，RRF 融合） | zh | 10 | 0.0% | 30.0% | 0.1000 |
| Hybrid（BM25 + 向量，RRF 融合） | en | 7 | 28.6% | 57.1% | 0.4405 |
| Hybrid + GraphRerank（图感知重排） | zh | 10 | 10.0% | 20.0% | 0.1583 |
| Hybrid + GraphRerank（图感知重排） | en | 7 | 28.6% | 42.9% | 0.4143 |
| Hybrid + GraphRerank + LLM 查询扩展（问答实际流程） | zh | 10 | 60.0% | 90.0% | 0.7367 |
| Hybrid + GraphRerank + LLM 查询扩展（问答实际流程） | en | 7 | 85.7% | 100.0% | 0.9286 |

## 观察

- 纯 BM25 的 MRR 为 0.1441，纯向量为 0.2843。
- RRF 混合（Hybrid）MRR 0.2402；加入 GraphRerank 后为 0.2637（Δ +0.0235），Hit@1 11.8% → 17.6%。
- 接入 LLM 查询扩展（问答实际流程）后，Hit@1 70.6%、Hit@5 100.0%、MRR 0.8157。
- GraphRerank 不依赖外部 Cross-Encoder，只用调用图邻近、符号名匹配与意图特征，针对「代码定位」场景做轻量重排。
- 评测默认剔除测试文件分块（除非问题显式询问测试），避免测试代码干扰源码定位；LLM 查询扩展结果缓存于 `eval/expansions.json`，保证可复现。

## 各题命中明细（Hybrid + GraphRerank + LLM 查询扩展）

| 题号 | 语言 | 目标符号 | 命中名次 | 提问 |
| --- | --- | --- | ---: | --- |
| zh-01 | zh | `Session.prepare_request` | @1 | Session 是如何把 Request 对象组装成 PreparedRequest 的？ |
| zh-02 | zh | `SessionRedirectMixin.resolve_redirects` | @5 | 重定向响应的处理逻辑在哪个方法里？ |
| zh-03 | zh | `Response.iter_content` | @2 | 流式下载大文件时，按块迭代读取响应内容靠哪个方法？ |
| zh-04 | zh | `_basic_auth_str` | @3 | HTTP 基本认证的 Authorization 请求头是怎么生成的？ |
| zh-05 | zh | `Response.json` | @1 | 解析响应 JSON 的方法在哪里实现？ |
| zh-06 | zh | `requote_uri` | @1 | 如何把带有非法字符的 URL 重新编码？ |
| zh-07 | zh | `get_environ_proxies` | @3 | 代理设置是从哪些环境变量读取的？ |
| zh-08 | zh | `HTTPAdapter.init_poolmanager` | @1 | HTTPAdapter 是在哪里初始化连接池的？ |
| zh-09 | zh | `SessionRedirectMixin.rebuild_auth` | @1 | 重定向到不同主机后，之前的认证信息是在哪里被重新处理的？ |
| zh-10 | zh | `Session.merge_environment_settings` | @1 | 发送请求前，Session 如何把环境变量里的代理等设置合并进来？ |
| en-01 | en | `HTTPAdapter.send` | @1 | Where is the retry configuration passed to the connection pool when an HTTPAdapter sends a request? |
| en-02 | en | `default_headers` | @1 | Where is the default headers dictionary for a new request built? |
| en-03 | en | `extract_cookies_to_jar` | @1 | How are cookies extracted from a response into the cookie jar? |
| en-04 | en | `Session.mount` | @1 | Where is a custom HTTPAdapter mounted for a URL prefix? |
| en-05 | en | `dispatch_hook` | @2 | Where are request hooks dispatched after a response is received? |
| en-06 | en | `Response.raise_for_status` | @1 | Which method raises an HTTPError when the response status code indicates a failure? |
| en-07 | en | `get_encoding_from_headers` | @1 | How does the library determine the default encoding from response headers? |

## 未在 Top-1 命中的题目

- **zh-02**（目标 `SessionRedirectMixin.resolve_redirects`，名次 5）：Top-3 为 `SessionRedirectMixin.get_redirect_target`、`Response.is_redirect`、`HTTPDigestAuth.handle_redirect`
- **zh-03**（目标 `Response.iter_content`，名次 2）：Top-3 为 `Response.content`、`Response.iter_content`、`Raw Response Content`
- **zh-04**（目标 `_basic_auth_str`，名次 3）：Top-3 为 `HTTPBasicAuth.__call__`、`HTTPProxyAuth.__call__`、`_basic_auth_str`
- **zh-07**（目标 `get_environ_proxies`，名次 3）：Top-3 为 `Proxies`、`proxy_bypass`、`get_environ_proxies`
- **en-05**（目标 `dispatch_hook`，名次 2）：Top-3 为 `Session.request`、`dispatch_hook`、`merge_hooks`
