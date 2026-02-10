# 实现计划: AutoPaper Hunter

## 概述

按流水线模块顺序逐步实现，每个模块完成后附带测试验证。后端使用 Python FastAPI + hypothesis，前端使用 React + shadcn/ui + fast-check。先搭建基础设施（数据模型、存储、限流），再实现核心流水线（Fetcher → Ranker → Resolver → Downloader → Delivery），然后接入 LLM Brain 模块，最后构建前端 Dashboard 和流水线编排。

## 任务

- [x] 1. 项目初始化与基础数据模型
  - [x] 1.1 创建后端项目结构和依赖
    - 创建 `backend/` 目录，初始化 `requirements.txt`（fastapi, uvicorn, httpx, pydantic, openai, apscheduler, websockets, pytest, pytest-asyncio, hypothesis）
    - 创建 `backend/config.py`，定义配置类（API URLs, 限流参数, 文件路径等），从环境变量读取 DEEPSEEK_API_KEY
    - _Requirements: 7.4_

  - [x] 1.2 实现核心数据模型
    - 创建 `backend/models.py`，实现所有 Pydantic 模型：PaperMetadata, QScoreWeights, QScoreBreakdown, RelevanceResult, ScoredPaper, FetchTask, TaskProgress, Subscription, DownloadResult, ResolveResult, RateLimitConfig, PaperStatus 枚举
    - _Requirements: 1.5, 3.1, 9.2_

  - [x] 1.3 实现 JSON 存储层
    - 创建 `backend/storage.py`，实现 MetadataStore, DedupStore, FailedDownloadStore, SubscriptionStore, TaskStore, UpdateLogStore
    - 每个 Store 提供 load/save/add/remove 方法，处理文件不存在时自动创建
    - 创建 `backend/data/venue_tiers.json`，内置 HCI 会议等级表（CHI=S, UIST=S, CSCW=S 等）
    - _Requirements: 2.2, 6.5, 9.4, 15.1_

  - [ ]* 1.4 为数据模型和存储层编写属性测试
    - **Property 23: 元数据 DOI 唯一性** — 对 MetadataStore 执行多次 add 操作后，所有 DOI 应互不相同
    - **Validates: Requirements 9.4**

- [x] 2. Fetcher 模块实现
  - [x] 2.1 实现 DBLP Fetcher
    - 创建 `backend/fetcher.py`，实现 DblpFetcher 类
    - 调用 `https://dblp.org/search/publ/api` 解析 XML/JSON 响应
    - 提取 DOI、标题、作者、年份、会议信息
    - _Requirements: 1.1, 1.3_

  - [x] 2.2 实现 Crossref Fetcher
    - 在 `backend/fetcher.py` 中添加 CrossrefFetcher 类
    - 调用 `https://api.crossref.org/journals/{issn}/works`
    - 支持 `from-update-date` 参数用于增量更新
    - _Requirements: 1.2, 1.4, 8.2_

  - [x] 2.3 实现过滤器和去重器
    - 在 `backend/fetcher.py` 中添加 PaperFilter 类
    - 实现关键词过滤（大小写不敏感标题匹配）
    - 实现基于 DedupStore 的 DOI 去重
    - 空关键词列表时跳过过滤
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5_

  - [ ]* 2.4 为 Fetcher 编写属性测试
    - **Property 1: API 响应解析完整性** — 对任意有效 API 响应 mock，解析后每篇论文应包含 DOI、标题、作者、年份、来源
    - **Validates: Requirements 1.1, 1.2, 1.5**
    - **Property 2: 关键词过滤正确性** — 对任意论文列表和关键词列表，过滤结果中每篇论文标题应包含至少一个关键词
    - **Validates: Requirements 2.1**
    - **Property 3: 去重排除性** — 对任意论文列表和已存在 DOI 集合，去重结果不应包含已存在的 DOI
    - **Validates: Requirements 2.3**
    - **Property 4: 去重记录更新** — 对任意新论文，处理后其 DOI 应存在于去重记录中
    - **Validates: Requirements 2.4**

- [x] 3. Rate Limiter 实现
  - [x] 3.1 实现限流器
    - 创建 `backend/rate_limiter.py`，实现 RateLimiter 类
    - 使用 asyncio.Semaphore 控制并发数
    - 使用令牌桶或滑动窗口控制每秒请求数
    - 支持 DBLP（间隔 1s）、Unpaywall（并发 3/每秒 10）、Semantic Scholar（并发 1/每秒 1）、PDF 下载（并发 5）
    - 支持通过 RateLimitConfig 配置参数
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5_

  - [ ]* 3.2 为限流器编写属性测试
    - **Property 15: DBLP 请求间隔** — 对任意连续两次 DBLP 请求，时间间隔应不少于 1 秒
    - **Validates: Requirements 7.1**
    - **Property 16: Unpaywall 并发限制** — 对任意时刻，同时进行的 Unpaywall 请求数应不超过 3
    - **Validates: Requirements 7.2**
    - **Property 18: PDF 下载并发限制** — 对任意时刻，同时进行的 PDF 下载数应不超过 5
    - **Validates: Requirements 7.5**

- [x] 4. Checkpoint — 确保所有测试通过
  - 运行 `pytest backend/`，确保所有测试通过，如有问题请询问用户。

- [x] 5. Ranker 模块实现
  - [x] 5.1 实现 Q-Score 计算器
    - 创建 `backend/ranker.py`，实现 QScoreCalculator 类
    - 实现 `calculate_recency(year, current_year)` — 新鲜度映射
    - 实现 `calculate_venue_score(venue, tier_table)` — 会议等级映射
    - 实现 `normalize_citations(papers)` — 年均引用 min-max 归一化
    - 实现 `calculate_qscore(relevance, citation_norm, recency, venue)` — 加权求和，裁剪到 [0, 100]
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.7_

  - [x] 5.2 实现论文分类器
    - 在 `backend/ranker.py` 中添加 PaperClassifier 类
    - Q-Score ≥ 60 → AUTO_DOWNLOAD, 30-59 → PENDING_REVIEW, < 30 → FOLDED
    - 实现按 Q-Score 降序排序
    - _Requirements: 4.1, 4.2, 4.3, 4.4_

  - [ ]* 5.3 为 Ranker 编写属性测试
    - **Property 5: Q-Score 计算与范围** — 对任意分量分数和权重，Q-Score 应等于加权求和且在 [0, 100] 内
    - **Validates: Requirements 3.1, 3.2, 3.7**
    - **Property 6: 新鲜度评分映射** — 对任意年份差值，新鲜度分数应遵循映射规则
    - **Validates: Requirements 3.3**
    - **Property 7: 会议等级评分映射** — 对任意会议名称，评分应遵循 tier 表
    - **Validates: Requirements 3.4**
    - **Property 8: 引用归一化范围** — 对任意论文批次，归一化分数应在 [0, 100] 内
    - **Validates: Requirements 3.5**
    - **Property 9: Q-Score 降序排列** — 对任意已评分列表，排序后应降序
    - **Validates: Requirements 4.1**
    - **Property 10: Q-Score 分类正确性** — 对任意 Q-Score，分类应匹配阈值规则
    - **Validates: Requirements 4.2, 4.3, 4.4**

- [x] 6. Resolver 与 Downloader 实现
  - [x] 6.1 实现 OA 链接解析器
    - 创建 `backend/resolver.py`，实现 UnpaywallResolver、SemanticScholarResolver、OAResolver 类
    - Unpaywall: `GET https://api.unpaywall.org/v2/{doi}?email={email}`，提取 `best_oa_location.url`
    - Semantic Scholar: `GET https://api.semanticscholar.org/graph/v1/paper/DOI:{doi}?fields=openAccessPdf`
    - OAResolver 编排优先级：Unpaywall → Semantic Scholar → PAYWALL_LOCKED
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

  - [x] 6.2 实现 PDF 下载管理器
    - 创建 `backend/downloader.py`，实现 PdfDownloader 类
    - 伪造 User-Agent 头
    - `%PDF` 文件头验证
    - 指数退避重试（2s/4s/8s，最多 3 次）
    - 失败记录写入 FailedDownloadStore
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5_

  - [ ]* 6.3 为 Resolver 和 Downloader 编写属性测试
    - **Property 11: Unpaywall URL 提取** — 对任意包含 best_oa_location 的响应，应返回该 URL
    - **Validates: Requirements 5.2**
    - **Property 12: Semantic Scholar URL 提取** — 对任意包含 openAccessPdf 的响应，应返回该 URL
    - **Validates: Requirements 5.4**
    - **Property 13: PDF 文件验证** — 对任意文件内容，validate_pdf 返回 true 当且仅当以 %PDF 开头
    - **Validates: Requirements 6.2, 6.3**
    - **Property 14: 失败下载记录** — 对任意最终失败的下载，failed_downloads.json 应包含该记录
    - **Validates: Requirements 6.5**

- [x] 7. Delivery 模块实现
  - [x] 7.1 实现交付模块
    - 创建 `backend/delivery.py`，实现 PaperDelivery 类
    - `generate_filename(paper)` — 按 `[会议]_[年份]_[作者]_[标题缩写].pdf` 生成文件名，特殊字符替换为下划线
    - `save_metadata(paper, store)` — 写入 metadata.json，确保 DOI 唯一
    - PDF 文件重命名和移动到 `papers/` 目录
    - _Requirements: 9.1, 9.2, 9.3, 9.4_

  - [ ]* 7.2 为 Delivery 编写属性测试
    - **Property 21: 文件名生成与特殊字符处理** — 对任意论文元数据，文件名应匹配模式且不含特殊字符
    - **Validates: Requirements 9.1, 9.3**
    - **Property 22: 元数据完整性** — 对任意已交付论文，metadata 记录应包含所有必需字段
    - **Validates: Requirements 9.2**

- [x] 8. Checkpoint — 确保所有后端核心模块测试通过
  - 运行 `pytest backend/`，确保所有测试通过，如有问题请询问用户。

- [x] 9. Brain LLM 模块实现
  - [x] 9.1 实现 Brain 服务核心
    - 创建 `backend/brain.py`，实现 BrainService 类
    - 使用 OpenAI 兼容 SDK，配置 base_url 为 `https://api.deepseek.com`
    - 实现 `evaluate_relevance(research_topic, papers)` — 批量评估，每批 10 篇，返回 {score, reason}
    - 实现 LLM 响应 JSON 解析，失败时默认 score=50
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_

  - [x] 9.2 实现摘要、关键词扩展和聚类
    - 在 `backend/brain.py` 中添加：
    - `generate_summary(abstract)` — 生成 ≤50 字中文摘要，失败时返回空字符串
    - `expand_keywords(research_topic)` — 生成 5-10 个关键词
    - `cluster_papers(papers)` — 按主题聚类，失败时标签设为"未分类"
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 12.1, 12.2, 12.3, 12.4_

  - [ ]* 9.3 为 Brain 编写属性测试
    - **Property 24: LLM 响应解析** — 对任意有效 JSON 字符串，解析应正确提取 score 和 reason
    - **Validates: Requirements 10.3**
    - **Property 25: 批量评估分批** — 对任意 N 篇论文，应分为 ceil(N/10) 个批次
    - **Validates: Requirements 10.4**

- [x] 10. 流水线编排与 API 路由
  - [x] 10.1 实现流水线编排
    - 创建 `backend/pipeline.py`，实现 PaperPipeline 类
    - 编排完整流程：Fetcher → Filter → Ranker(Brain) → Resolver → Downloader → Delivery
    - 集成 WebSocket 进度广播
    - _Requirements: 1.1, 2.1, 3.1, 4.1, 5.1, 6.1, 9.1_

  - [x] 10.2 实现 WebSocket 管理器
    - 创建 `backend/websocket_manager.py`，实现连接管理和进度广播
    - _Requirements: 8.3, 13.3_

  - [x] 10.3 实现 REST API 路由
    - 在 `backend/main.py` 中实现 FastAPI 应用和所有 API 端点：
    - POST/GET /api/tasks — 任务创建和列表
    - POST /api/tasks/{id}/approve — 审核待审核论文
    - GET /api/papers — 论文列表（搜索/筛选/排序）
    - GET /api/papers/{doi}/pdf — PDF 预览
    - POST /api/papers/{doi}/retry — 重试失败下载
    - CRUD /api/subscriptions — 订阅管理
    - WS /ws/progress — WebSocket 进度
    - _Requirements: 13.2, 14.1, 14.2, 14.3, 14.4, 15.2, 15.3, 15.5_

  - [x] 10.4 实现定时调度器
    - 创建 `backend/scheduler.py`，使用 APScheduler 实现定时轮询
    - 支持 cron 表达式和简单间隔配置
    - 增量更新时仅拉取新增论文
    - 更新完成后写入 update_log.json
    - _Requirements: 8.1, 8.2, 8.4, 9.1_

- [x] 11. Checkpoint — 确保后端完整功能测试通过
  - 运行 `pytest backend/`，确保所有测试通过，如有问题请询问用户。

- [x] 12. 前端项目初始化
  - [x] 12.1 创建 React 项目和基础配置
    - 使用 Vite 创建 React + TypeScript 项目
    - 安装 shadcn/ui、Tailwind CSS、fast-check、vitest、@testing-library/react
    - 创建 `frontend/src/types/index.ts`，定义与后端对应的 TypeScript 类型
    - 创建 `frontend/src/api/client.ts`，实现 REST API 客户端和 WebSocket 连接 hook
    - _Requirements: 13.1_

- [x] 13. 前端页面实现
  - [x] 13.1 实现任务管理页面
    - 创建任务提交表单组件（会议/期刊输入、关键词输入、研究方向描述）
    - 创建任务列表组件，显示任务状态
    - 创建实时进度条组件，通过 WebSocket 更新（已发现/下载中/完成/失败）
    - _Requirements: 13.1, 13.2, 13.3, 13.4_

  - [x] 13.2 实现论文浏览页面
    - 创建论文卡片/表格组件，展示标题、作者、会议、年份、Q-Score、摘要、相关性理由、状态
    - 实现搜索栏（标题/作者模糊匹配）
    - 实现筛选器（会议、年份、Q-Score 范围、主题标签）
    - 实现排序切换（Q-Score/时间/引用数）
    - 实现 PDF 预览（浏览器内嵌查看）
    - 实现待审核论文的审核操作（勾选确认下载）
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 4.5_

  - [x] 13.3 实现订阅管理和失败处理页面
    - 创建订阅列表组件（名称、上次更新、论文数量）
    - 实现订阅的增删操作
    - 创建失败论文列表组件（DOI、失败原因）
    - 实现重试按钮功能
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 15.5_

  - [ ]* 13.4 为前端编写属性测试
    - **Property 29: 论文搜索过滤** — 对任意搜索词和论文列表，结果中每篇论文标题或作者应匹配搜索词
    - **Validates: Requirements 14.2**
    - **Property 30: 论文条件筛选** — 对任意筛选条件和论文列表，结果中每篇论文应满足所有条件
    - **Validates: Requirements 14.3**
    - **Property 31: 默认 Q-Score 排序** — 对任意论文列表，默认展示应按 Q-Score 降序
    - **Validates: Requirements 14.5**

- [x] 14. 集成与启动脚本
  - [x] 14.1 创建一键启动脚本
    - 创建 `start.sh`，自动创建 venv、安装依赖、启动后端（uvicorn）和前端（vite dev）
    - 创建 `backend/data/` 目录下的初始 JSON 文件
    - _Requirements: 8.1_

  - [x] 14.2 前后端集成联调
    - 确保 REST API 和 WebSocket 通信正常
    - 确保 CORS 配置正确
    - 验证完整流程：任务提交 → 抓取 → 评分 → 下载 → 展示
    - _Requirements: 13.2, 13.3_

- [x] 15. Final Checkpoint — 确保所有测试通过
  - 运行 `pytest backend/` 和 `cd frontend && npx vitest --run`，确保所有测试通过，如有问题请询问用户。

## 备注

- 标记 `*` 的子任务为可选任务，可跳过以加速 MVP 开发
- 每个任务引用了具体的需求编号以确保可追溯性
- Checkpoint 任务确保增量验证
- 属性测试验证通用正确性属性，单元测试验证具体示例和边界情况
