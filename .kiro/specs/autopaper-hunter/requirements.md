# 需求文档: AutoPaper Hunter

## 简介

AutoPaper Hunter 是一个全自动科研论文获取系统，作为科研 AI 的数据获取层。系统根据用户指定的会议（如 CHI、UIST）或期刊，基于关键词或研究目的，自动发现最新论文，利用 DOI 清洗出合法 PDF 下载链接，将结构化元数据和 PDF 文件交付给下游模块。系统包含后端 Python FastAPI 服务、React Web 前端仪表盘，以及 DeepSeek LLM 智能评估模块。

## 术语表

- **Fetcher**: 论文元数据抓取模块，负责从 DBLP/Crossref 获取论文列表
- **Ranker**: 论文质量评分排序模块，基于 Q-Score 公式计算综合质量分
- **Resolver**: PDF 链接解析模块，通过 Unpaywall/Semantic Scholar 获取合法下载链接
- **Delivery**: 交付模块，负责 PDF 标准化命名和元数据清单生成
- **Brain**: LLM 智能模块，基于 DeepSeek V3.2 提供语义评估能力
- **Dashboard**: Web 前端仪表盘，提供任务管理和论文浏览界面
- **Q-Score**: 论文综合质量评分（0-100），由相关性、归一化引用、新鲜度、会议等级加权计算
- **DBLP_API**: 计算机科学文献数据库 API，用于获取 HCI/CS 领域论文元数据
- **Crossref_API**: 跨学科文献元数据 API，用于通过 ISSN 获取期刊论文
- **Unpaywall_API**: 开放获取链接查询 API，输入 DOI 返回合法 OA PDF 链接
- **Semantic_Scholar_API**: 学术搜索 API，作为 Unpaywall 的降级备选获取 openAccessPdf
- **DOI**: 数字对象标识符，论文的唯一标识
- **OA**: Open Access，开放获取
- **PAYWALL_LOCKED**: 论文状态标记，表示无法通过 OA 渠道获取 PDF
- **Rate_Limiter**: API 请求限流器，控制对外部 API 的请求频率

## 需求

### 需求 1: 会议/期刊定向抓取

**用户故事:** 作为科研人员，我希望输入会议简称+年份或期刊 ISSN，系统自动获取该集合下的所有论文元数据，以便我无需手动逐一搜索。

#### 验收标准

1. WHEN 用户提交会议简称和年份（如 `conf/chi/chi2024`）THEN Fetcher SHALL 调用 DBLP_API 获取该会议所有论文的 DOI、标题和作者列表
2. WHEN 用户提交期刊 ISSN THEN Fetcher SHALL 调用 Crossref_API 获取该期刊论文的 DOI、标题和作者列表
3. IF DBLP_API 返回错误或超时 THEN Fetcher SHALL 记录错误信息并返回描述性错误消息给调用方
4. IF Crossref_API 返回错误或超时 THEN Fetcher SHALL 记录错误信息并返回描述性错误消息给调用方
5. WHEN Fetcher 获取到论文列表 THEN Fetcher SHALL 为每篇论文返回包含 DOI、标题、作者、年份和来源的结构化数据

### 需求 2: 智能过滤与去重

**用户故事:** 作为科研人员，我希望通过关键词过滤论文并自动去重，以便只处理与我研究相关的新论文。

#### 验收标准

1. WHEN 用户提供关键词列表 THEN Fetcher SHALL 仅保留标题中包含至少一个关键词的论文
2. WHEN 过滤完成后 THEN Fetcher SHALL 对照本地已下载 DOI 记录（JSON 文件）进行去重检查
3. WHEN 论文的 DOI 已存在于本地记录中 THEN Fetcher SHALL 跳过该论文并标记为已存在
4. WHEN 新论文通过过滤和去重 THEN Fetcher SHALL 将该论文的 DOI 添加到本地去重记录中
5. IF 关键词列表为空 THEN Fetcher SHALL 保留所有论文不进行关键词过滤

### 需求 3: Q-Score 论文质量评分

**用户故事:** 作为科研人员，我希望系统对每篇论文计算综合质量分，以便我优先阅读高质量、高相关性的论文。

#### 验收标准

1. WHEN 论文通过过滤和去重后 THEN Ranker SHALL 按公式 `Q-Score = W1×相关性 + W2×归一化引用 + W3×新鲜度 + W4×会议等级` 计算评分
2. THE Ranker SHALL 使用默认权重 W1=0.35、W2=0.25、W3=0.15、W4=0.25，且权重之和等于 1.0
3. WHEN 计算新鲜度分数 THEN Ranker SHALL 按以下规则映射：当年=100、1年前=80、2年前=60、3年前=40、4年前=20、5年及以上=10
4. WHEN 计算会议等级分数 THEN Ranker SHALL 按内置 venue tier 表映射：S=100、A=75、B=50、C=25、Unknown=10
5. WHEN 计算归一化引用分数 THEN Ranker SHALL 先计算年均引用数（总引用/发表年数，不足1年按1年算），再在同批次论文中做 min-max 归一化到 0-100
6. WHEN 计算相关性分数 THEN Ranker SHALL 将用户研究方向描述和论文标题+摘要发送给 Brain 模块，获取 0-100 的评分
7. THE Ranker SHALL 确保 Q-Score 结果在 0 到 100 的范围内

### 需求 4: 排序与人工审核

**用户故事:** 作为科研人员，我希望高质量论文自动下载、中等质量论文由我审核决定，以便在效率和精确度之间取得平衡。

#### 验收标准

1. WHEN 所有论文评分完成 THEN Ranker SHALL 按 Q-Score 降序排列论文列表
2. WHEN 论文 Q-Score 大于等于 60 THEN Ranker SHALL 将该论文标记为自动下载状态
3. WHEN 论文 Q-Score 在 30 到 59 之间 THEN Ranker SHALL 将该论文标记为待审核状态
4. WHEN 论文 Q-Score 小于 30 THEN Ranker SHALL 将该论文标记为折叠显示状态
5. WHEN 用户在 Dashboard 中确认待审核论文 THEN 系统 SHALL 将该论文加入下载队列

### 需求 5: OA 链路解析

**用户故事:** 作为科研人员，我希望系统自动查找论文的合法开放获取下载链接，以便我无需手动寻找 PDF。

#### 验收标准

1. WHEN 论文进入下载队列 THEN Resolver SHALL 首先调用 Unpaywall_API 查询该 DOI 的 OA 链接
2. WHEN Unpaywall_API 返回 `best_oa_location` 存在 THEN Resolver SHALL 提取该 URL 作为下载链接
3. WHEN Unpaywall_API 返回无 OA 链接 THEN Resolver SHALL 降级调用 Semantic_Scholar_API 查询 `openAccessPdf` 字段
4. WHEN Semantic_Scholar_API 返回有效的 openAccessPdf 链接 THEN Resolver SHALL 使用该链接作为下载链接
5. IF Unpaywall_API 和 Semantic_Scholar_API 均无法提供下载链接 THEN Resolver SHALL 将该论文标记为 PAYWALL_LOCKED 状态

### 需求 6: PDF 下载与验证

**用户故事:** 作为科研人员，我希望系统可靠地下载 PDF 并验证文件完整性，以便我获得的都是有效的论文文件。

#### 验收标准

1. WHEN 下载 PDF 文件 THEN Resolver SHALL 在 HTTP 请求中设置伪造的浏览器 User-Agent 头
2. WHEN PDF 文件下载完成 THEN Resolver SHALL 检查文件头部是否以 `%PDF` 开头以验证文件完整性
3. IF 下载的文件头部不以 `%PDF` 开头 THEN Resolver SHALL 将该下载标记为失败
4. IF 下载失败（超时、网络错误或非 PDF 响应）THEN Resolver SHALL 自动重试，最多 3 次，间隔按指数退避（2秒、4秒、8秒）
5. WHEN 论文经过所有重试仍然下载失败 THEN Resolver SHALL 将该 DOI、失败原因和时间戳写入 `failed_downloads.json`

### 需求 7: API 限流控制

**用户故事:** 作为系统运维者，我希望系统遵守各 API 的速率限制，以便避免被封禁或触发反爬机制。

#### 验收标准

1. WHEN 调用 DBLP_API THEN Rate_Limiter SHALL 确保连续请求间隔不少于 1 秒
2. WHEN 调用 Unpaywall_API THEN Rate_Limiter SHALL 限制并发请求数不超过 3 个，且每秒请求数不超过 10 次
3. WHEN 调用 Semantic_Scholar_API THEN Rate_Limiter SHALL 限制并发请求数不超过 1 个，且每秒请求数不超过 1 次
4. THE Rate_Limiter SHALL 支持通过配置文件调整各 API 的限流参数
5. WHEN PDF 下载并发执行 THEN Rate_Limiter SHALL 限制同时下载数不超过 5 个

### 需求 8: 增量更新

**用户故事:** 作为科研人员，我希望系统定时检查已订阅的会议/期刊是否有新论文，以便我不会错过最新发表的研究。

#### 验收标准

1. WHEN 用户配置了定时轮询（cron 表达式或简单间隔）THEN 系统 SHALL 按配置的时间自动触发已订阅会议/期刊的论文检查
2. WHEN 定时轮询执行 THEN Fetcher SHALL 仅拉取上次检查时间之后的新增论文
3. WHEN 轮询发现新论文 THEN 系统 SHALL 通过 WebSocket 向 Dashboard 推送通知，包含新增论文数量和已下载数量
4. WHEN 增量更新完成 THEN 系统 SHALL 将更新记录写入 `update_log.json`，包含时间戳、新增数量和处理结果

### 需求 9: 标准化交付

**用户故事:** 作为科研人员，我希望下载的论文按统一规则命名并附带完整元数据，以便我方便管理和检索。

#### 验收标准

1. WHEN PDF 下载并验证成功 THEN Delivery SHALL 按规则 `[会议/期刊]_[年份]_[第一作者]_[标题缩写].pdf` 重命名文件
2. WHEN 论文交付完成 THEN Delivery SHALL 在 `metadata.json` 中写入该论文的 DOI、标题、作者、摘要、Q-Score、LLM 相关性理由、一句话摘要和主题标签
3. IF 论文标题包含文件系统不允许的特殊字符 THEN Delivery SHALL 将特殊字符替换为下划线
4. THE Delivery SHALL 确保 `metadata.json` 中每条记录的 DOI 字段唯一

### 需求 10: LLM 语义相关性评估

**用户故事:** 作为科研人员，我希望系统通过 LLM 理解我的研究方向语义，而非简单关键词匹配，以便获得更精准的论文推荐。

#### 验收标准

1. WHEN 用户提供研究方向描述 THEN Brain SHALL 将研究方向和论文标题+摘要发送给 DeepSeek V3.2 API
2. WHEN Brain 调用 LLM THEN Brain SHALL 使用 OpenAI 兼容格式，配置 base_url 为 `https://api.deepseek.com`
3. THE Brain SHALL 要求 LLM 返回结构化 JSON 格式 `{score: 0-100, reason: "一句话理由"}`
4. WHEN 批量评估论文 THEN Brain SHALL 将论文按每批 10 篇打包发送，减少 API 调用次数
5. IF LLM API 调用失败或返回格式异常 THEN Brain SHALL 记录错误并为该论文设置默认相关性分数 50

### 需求 11: 一句话摘要与关键词扩展

**用户故事:** 作为科研人员，我希望系统为每篇论文生成中文一句话摘要并自动扩展搜索关键词，以便我快速了解论文内容并扩大搜索范围。

#### 验收标准

1. WHEN 论文已下载 THEN Brain SHALL 基于论文摘要生成不超过 50 字的中文一句话总结
2. WHEN 用户输入研究方向 THEN Brain SHALL 自动生成 5 到 10 个相关搜索关键词
3. IF 一句话摘要生成失败 THEN Brain SHALL 记录错误并将摘要字段设为空字符串
4. THE Brain SHALL 将生成的关键词用于扩大 DBLP_API 和 Crossref_API 的搜索范围

### 需求 12: 论文主题聚类

**用户故事:** 作为科研人员，我希望系统自动将论文按研究主题分组，以便我按主题浏览和筛选论文。

#### 验收标准

1. WHEN 一批论文抓取完成 THEN Brain SHALL 基于论文标题和摘要自动按研究主题分组
2. THE Brain SHALL 为每个分组生成描述性标签（如"方法类"、"用户研究类"、"系统工具类"）
3. WHEN 聚类完成 THEN Brain SHALL 将主题标签写入每篇论文的元数据记录中
4. IF 聚类过程失败 THEN Brain SHALL 记录错误并为所有论文设置默认标签"未分类"

### 需求 13: 任务管理面板

**用户故事:** 作为科研人员，我希望通过 Web 界面提交抓取任务并实时查看进度，以便方便地控制和监控系统运行。

#### 验收标准

1. WHEN 用户访问 Dashboard THEN Dashboard SHALL 显示任务提交表单，包含会议/期刊输入、关键词输入和研究方向描述输入
2. WHEN 用户提交抓取任务 THEN Dashboard SHALL 通过 REST API 将任务参数发送给后端并显示任务已创建确认
3. WHILE 任务正在执行 THEN Dashboard SHALL 通过 WebSocket 实时显示任务进度，包含已发现、正在下载、已完成和失败的论文数量
4. WHEN 任务完成 THEN Dashboard SHALL 更新任务状态为已完成并显示最终统计信息

### 需求 14: 论文浏览与管理

**用户故事:** 作为科研人员，我希望在 Web 界面中浏览、搜索和筛选已下载的论文，以便快速找到我需要的研究资料。

#### 验收标准

1. WHEN 用户访问论文列表页 THEN Dashboard SHALL 以卡片或表格形式展示论文，包含标题、作者、会议、年份、Q-Score、一句话摘要、相关性理由和下载状态
2. WHEN 用户输入搜索关键词 THEN Dashboard SHALL 在论文标题和作者中进行模糊匹配并实时更新结果
3. WHEN 用户选择筛选条件（会议、年份、Q-Score 范围、主题标签）THEN Dashboard SHALL 仅显示符合条件的论文
4. WHEN 用户点击论文卡片 THEN Dashboard SHALL 在浏览器中预览该论文的 PDF 文件
5. THE Dashboard SHALL 默认按 Q-Score 降序排列论文，并支持切换为按时间或引用数排序

### 需求 15: 订阅管理与失败处理

**用户故事:** 作为科研人员，我希望管理我的会议/期刊订阅并处理下载失败的论文，以便持续跟踪研究领域并补全缺失的论文。

#### 验收标准

1. WHEN 用户访问订阅管理页 THEN Dashboard SHALL 显示已订阅的会议/期刊列表，包含名称、上次更新时间和论文数量
2. WHEN 用户添加新订阅 THEN Dashboard SHALL 将订阅信息保存到本地 JSON 并立即触发首次抓取
3. WHEN 用户删除订阅 THEN Dashboard SHALL 从订阅列表中移除该条目但保留已下载的论文
4. WHEN 用户访问失败任务页 THEN Dashboard SHALL 显示 PAYWALL_LOCKED 和下载失败的论文列表，包含失败原因
5. WHEN 用户对失败论文点击重试 THEN Dashboard SHALL 将该论文重新加入下载队列
