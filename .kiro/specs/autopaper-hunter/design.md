# 设计文档: AutoPaper Hunter

## 概述

AutoPaper Hunter 采用流水线（Pipeline）架构，将论文获取流程分解为独立模块：Fetcher → Ranker → Resolver → Delivery，由 Brain（LLM）提供智能评估能力，Dashboard 提供 Web 交互界面。后端使用 Python FastAPI，前端使用 React + shadcn/ui + Tailwind CSS，数据存储使用本地 JSON 文件，实时通信使用 WebSocket。

## 架构

```mermaid
graph TB
    subgraph Frontend["前端 (React + shadcn/ui)"]
        Dashboard[Dashboard SPA]
    end

    subgraph Backend["后端 (FastAPI)"]
        API[REST API 路由]
        WS[WebSocket 管理器]
        
        subgraph Pipeline["处理流水线"]
            Fetcher[Fetcher 模块]
            Filter[Filter + 去重]
            Ranker[Ranker 模块]
            Resolver[Resolver 模块]
            Downloader[Download 管理器]
            Delivery[Delivery 模块]
        end
        
        subgraph Services["服务层"]
            Brain[Brain LLM 模块]
            RateLimiter[Rate Limiter]
            Scheduler[定时调度器]
        end
        
        subgraph Storage["存储层"]
            MetadataStore[metadata.json]
            DedupStore[dedup.json]
            FailedStore[failed_downloads.json]
            SubscriptionStore[subscriptions.json]
            TaskStore[tasks.json]
            UpdateLog[update_log.json]
            VenueTier[venue_tiers.json]
            PDFDir[papers/ 目录]
        end
    end

    subgraph External["外部 API"]
        DBLP[DBLP API]
        Crossref[Crossref API]
        Unpaywall[Unpaywall API]
        SemanticScholar[Semantic Scholar API]
        DeepSeek[DeepSeek V3.2 API]
    end

    Dashboard -->|REST| API
    Dashboard <-->|WebSocket| WS
    API --> Pipeline
    Fetcher --> DBLP
    Fetcher --> Crossref
    Fetcher --> Filter
    Filter --> Ranker
    Ranker --> Brain
    Brain --> DeepSeek
    Ranker --> Resolver
    Resolver --> Unpaywall
    Resolver --> SemanticScholar
    Resolver --> Downloader
    Downloader --> Delivery
    Delivery --> PDFDir
    Delivery --> MetadataStore
    RateLimiter -.->|限流| Fetcher
    RateLimiter -.->|限流| Resolver
    RateLimiter -.->|限流| Brain
    Scheduler --> Fetcher
```

### 目录结构

```
autopaper-hunter/
├── backend/
│   ├── main.py                  # FastAPI 入口
│   ├── config.py                # 配置管理
│   ├── models.py                # 数据模型
│   ├── fetcher.py               # Fetcher 模块
│   ├── ranker.py                # Ranker 模块
│   ├── resolver.py              # Resolver 模块
│   ├── downloader.py            # PDF 下载管理器
│   ├── delivery.py              # 交付模块
│   ├── brain.py                 # LLM 智能模块
│   ├── rate_limiter.py          # 限流器
│   ├── scheduler.py             # 定时调度
│   ├── websocket_manager.py     # WebSocket 管理
│   ├── storage.py               # JSON 存储层
│   ├── pipeline.py              # 流水线编排
│   ├── requirements.txt         # Python 依赖
│   └── data/
│       ├── venue_tiers.json     # 会议等级表
│       ├── metadata.json        # 论文元数据
│       ├── dedup.json           # 去重记录
│       ├── failed_downloads.json
│       ├── subscriptions.json
│       ├── tasks.json
│       └── update_log.json
├── frontend/
│   ├── package.json
│   ├── src/
│   │   ├── App.tsx
│   │   ├── main.tsx
│   │   ├── api/                 # API 客户端
│   │   ├── components/          # UI 组件
│   │   ├── pages/               # 页面
│   │   ├── hooks/               # 自定义 hooks
│   │   └── types/               # TypeScript 类型
│   └── ...
├── papers/                      # PDF 存储目录
├── start.sh                     # 一键启动脚本
└── Prd.md
```

## 组件与接口

### 1. Fetcher 模块 (`fetcher.py`)

负责从 DBLP 和 Crossref 获取论文元数据。

```python
class DblpFetcher:
    async def fetch_conference(self, venue_key: str) -> list[PaperMetadata]:
        """
        调用 DBLP API: https://dblp.org/search/publ/api
        venue_key 格式: conf/chi/chi2024
        返回该会议所有论文的元数据列表
        """
        pass

class CrossrefFetcher:
    async def fetch_journal(self, issn: str) -> list[PaperMetadata]:
        """
        调用 Crossref API: https://api.crossref.org/journals/{issn}/works
        支持 from-update-date 参数用于增量更新
        """
        pass

class PaperFilter:
    def filter_by_keywords(self, papers: list[PaperMetadata], keywords: list[str]) -> list[PaperMetadata]:
        """关键词过滤，匹配标题（大小写不敏感）"""
        pass

    def deduplicate(self, papers: list[PaperMetadata], dedup_store: DedupStore) -> list[PaperMetadata]:
        """基于 DOI 去重"""
        pass
```

### 2. Ranker 模块 (`ranker.py`)

计算 Q-Score 并分类论文。

```python
class QScoreCalculator:
    def __init__(self, weights: QScoreWeights):
        self.weights = weights  # 默认 W1=0.35, W2=0.25, W3=0.15, W4=0.25

    def calculate_recency(self, year: int, current_year: int) -> float:
        """新鲜度评分: 当年=100, 1年前=80, ..., 5年+=10"""
        pass

    def calculate_venue_score(self, venue: str, tier_table: dict) -> float:
        """会议等级评分: S=100, A=75, B=50, C=25, Unknown=10"""
        pass

    def normalize_citations(self, papers: list[PaperMetadata]) -> dict[str, float]:
        """批量计算年均引用并 min-max 归一化到 0-100"""
        pass

    def calculate_qscore(self, relevance: float, citation_norm: float, 
                         recency: float, venue: float) -> float:
        """加权求和，结果裁剪到 [0, 100]"""
        pass

class PaperClassifier:
    def classify(self, paper: ScoredPaper) -> PaperStatus:
        """Q>=60 自动下载, 30-59 待审核, <30 折叠"""
        pass
```

### 3. Resolver 模块 (`resolver.py`)

解析 OA 下载链接。

```python
class UnpaywallResolver:
    async def resolve(self, doi: str, email: str) -> str | None:
        """
        GET https://api.unpaywall.org/v2/{doi}?email={email}
        返回 best_oa_location.url 或 None
        """
        pass

class SemanticScholarResolver:
    async def resolve(self, doi: str) -> str | None:
        """
        GET https://api.semanticscholar.org/graph/v1/paper/DOI:{doi}?fields=openAccessPdf
        返回 openAccessPdf.url 或 None
        """
        pass

class OAResolver:
    async def resolve(self, doi: str) -> ResolveResult:
        """
        优先 Unpaywall → 降级 Semantic Scholar → PAYWALL_LOCKED
        """
        pass
```

### 4. Downloader (`downloader.py`)

PDF 下载管理器，带重试和验证。

```python
class PdfDownloader:
    MAX_RETRIES = 3
    BACKOFF_BASE = 2  # 指数退避基数（秒）

    async def download(self, url: str, dest_path: str) -> DownloadResult:
        """
        下载 PDF，伪造 User-Agent
        验证 %PDF 文件头
        失败重试 3 次，指数退避 2s/4s/8s
        """
        pass

    def validate_pdf(self, file_path: str) -> bool:
        """检查文件头是否以 %PDF 开头"""
        pass
```

### 5. Delivery 模块 (`delivery.py`)

标准化命名和元数据生成。

```python
class PaperDelivery:
    def generate_filename(self, paper: PaperMetadata) -> str:
        """
        格式: [会议]_[年份]_[第一作者]_[标题缩写].pdf
        特殊字符替换为下划线
        """
        pass

    def save_metadata(self, paper: ScoredPaper, metadata_store: MetadataStore) -> None:
        """写入 metadata.json，确保 DOI 唯一"""
        pass
```

### 6. Brain 模块 (`brain.py`)

LLM 智能服务，基于 DeepSeek V3.2。

```python
class BrainService:
    def __init__(self, api_key: str, base_url: str = "https://api.deepseek.com"):
        """使用 OpenAI 兼容 SDK 初始化"""
        pass

    async def evaluate_relevance(self, research_topic: str, 
                                  papers: list[PaperMetadata]) -> list[RelevanceResult]:
        """
        批量评估相关性，每批 10 篇
        返回 {score: 0-100, reason: "一句话理由"}
        失败时默认 score=50
        """
        pass

    async def generate_summary(self, abstract: str) -> str:
        """生成 ≤50 字中文一句话摘要"""
        pass

    async def expand_keywords(self, research_topic: str) -> list[str]:
        """生成 5-10 个相关搜索关键词"""
        pass

    async def cluster_papers(self, papers: list[PaperMetadata]) -> dict[str, list[str]]:
        """按主题聚类，返回 {标签: [DOI列表]}"""
        pass
```

### 7. Rate Limiter (`rate_limiter.py`)

API 请求限流器。

```python
class RateLimiter:
    def __init__(self, config: RateLimitConfig):
        """
        配置各 API 限流参数:
        - DBLP: 间隔 1s
        - Unpaywall: 并发 3, 每秒 10
        - Semantic Scholar: 并发 1, 每秒 1
        - PDF 下载: 并发 5
        """
        pass

    async def acquire(self, api_name: str) -> None:
        """获取请求许可，必要时等待"""
        pass

    def release(self, api_name: str) -> None:
        """释放请求许可"""
        pass
```

### 8. WebSocket 管理器 (`websocket_manager.py`)

```python
class WebSocketManager:
    async def connect(self, websocket: WebSocket) -> None:
        pass

    async def broadcast_progress(self, task_id: str, progress: TaskProgress) -> None:
        """广播任务进度更新"""
        pass
```

### 9. Pipeline 编排 (`pipeline.py`)

```python
class PaperPipeline:
    async def run(self, task: FetchTask) -> PipelineResult:
        """
        编排完整流水线:
        1. Fetcher 获取元数据
        2. Filter 过滤+去重
        3. Ranker 评分+分类
        4. Resolver 解析链接（仅自动下载的论文）
        5. Downloader 下载 PDF
        6. Delivery 命名+元数据
        7. 通过 WebSocket 广播进度
        """
        pass
```

### 10. REST API 路由 (`main.py`)

```
POST   /api/tasks              # 创建抓取任务
GET    /api/tasks               # 获取任务列表
GET    /api/tasks/{id}          # 获取任务详情
POST   /api/tasks/{id}/approve  # 审核待审核论文
GET    /api/papers              # 获取论文列表（支持搜索/筛选/排序）
GET    /api/papers/{doi}/pdf    # 预览/下载 PDF
POST   /api/papers/{doi}/retry  # 重试失败下载
GET    /api/subscriptions       # 获取订阅列表
POST   /api/subscriptions       # 添加订阅
DELETE /api/subscriptions/{id}  # 删除订阅
WS     /ws/progress             # 实时进度推送
```

## 数据模型

### 核心数据结构

```python
from pydantic import BaseModel
from enum import Enum
from datetime import datetime

class PaperStatus(str, Enum):
    AUTO_DOWNLOAD = "auto_download"      # Q >= 60
    PENDING_REVIEW = "pending_review"    # 30 <= Q < 60
    FOLDED = "folded"                    # Q < 30
    DOWNLOADING = "downloading"
    DOWNLOADED = "downloaded"
    PAYWALL_LOCKED = "paywall_locked"
    FAILED = "failed"

class PaperMetadata(BaseModel):
    doi: str
    title: str
    authors: list[str]
    year: int
    venue: str                           # 会议/期刊名称
    source: str                          # "dblp" | "crossref"
    abstract: str | None = None
    citation_count: int | None = None

class QScoreWeights(BaseModel):
    relevance: float = 0.35
    citation: float = 0.25
    recency: float = 0.15
    venue: float = 0.25

class QScoreBreakdown(BaseModel):
    relevance: float
    citation_normalized: float
    recency: float
    venue: float
    total: float

class RelevanceResult(BaseModel):
    doi: str
    score: float                         # 0-100
    reason: str                          # 一句话理由

class ScoredPaper(BaseModel):
    metadata: PaperMetadata
    qscore: QScoreBreakdown
    status: PaperStatus
    relevance_reason: str | None = None
    summary: str | None = None           # ≤50字中文摘要
    topic_tag: str | None = None         # 主题标签
    pdf_path: str | None = None
    filename: str | None = None

class FetchTask(BaseModel):
    id: str
    venue_key: str | None = None         # DBLP 会议 key
    issn: str | None = None              # 期刊 ISSN
    keywords: list[str] = []
    research_topic: str | None = None    # 研究方向描述
    weights: QScoreWeights = QScoreWeights()
    created_at: datetime
    status: str = "pending"              # pending/running/completed/failed

class TaskProgress(BaseModel):
    task_id: str
    discovered: int = 0
    downloading: int = 0
    completed: int = 0
    failed: int = 0
    total: int = 0

class Subscription(BaseModel):
    id: str
    venue_key: str | None = None
    issn: str | None = None
    keywords: list[str] = []
    research_topic: str | None = None
    cron_expression: str | None = None
    interval_hours: int | None = None
    last_updated: datetime | None = None
    paper_count: int = 0

class DownloadResult(BaseModel):
    success: bool
    doi: str
    pdf_path: str | None = None
    error: str | None = None

class ResolveResult(BaseModel):
    doi: str
    url: str | None = None
    source: str | None = None            # "unpaywall" | "semantic_scholar"
    status: str                          # "resolved" | "paywall_locked"

class RateLimitConfig(BaseModel):
    dblp_interval_seconds: float = 1.0
    unpaywall_max_concurrent: int = 3
    unpaywall_max_per_second: int = 10
    semantic_scholar_max_concurrent: int = 1
    semantic_scholar_max_per_second: int = 1
    pdf_max_concurrent: int = 5
```

### JSON 存储格式

**metadata.json**:
```json
[
  {
    "doi": "10.1145/xxxxx",
    "title": "...",
    "authors": ["Author1", "Author2"],
    "year": 2024,
    "venue": "CHI",
    "qscore": {"relevance": 85, "citation_normalized": 60, "recency": 100, "venue": 100, "total": 85.25},
    "status": "downloaded",
    "relevance_reason": "该论文直接研究了LLM在设计中的应用",
    "summary": "本文提出了一种基于LLM的设计辅助框架...",
    "topic_tag": "方法类",
    "pdf_path": "papers/[CHI]_2024_Zhang_LLM_for_Design.pdf",
    "filename": "[CHI]_2024_Zhang_LLM_for_Design.pdf"
  }
]
```

**dedup.json**:
```json
{
  "downloaded_dois": ["10.1145/xxxxx", "10.1145/yyyyy"],
  "last_updated": "2024-01-15T10:30:00Z"
}
```

**failed_downloads.json**:
```json
[
  {
    "doi": "10.1145/zzzzz",
    "reason": "HTTP 403 after 3 retries",
    "timestamp": "2024-01-15T10:35:00Z",
    "url": "https://..."
  }
]
```

## 正确性属性 (Correctness Properties)

*正确性属性是系统在所有有效执行中都应保持为真的特征或行为——本质上是关于系统应该做什么的形式化陈述。属性作为人类可读规范和机器可验证正确性保证之间的桥梁。*

### Property 1: API 响应解析完整性
*For any* 有效的 DBLP 或 Crossref API 响应，解析后的每篇论文都应包含非空的 DOI、标题、作者列表、年份和来源字段。
**Validates: Requirements 1.1, 1.2, 1.5**

### Property 2: 关键词过滤正确性
*For any* 论文列表和非空关键词列表，过滤后的结果中每篇论文的标题都应包含至少一个关键词（大小写不敏感匹配）。
**Validates: Requirements 2.1**

### Property 3: 去重排除性
*For any* 论文列表和已存在的 DOI 集合，去重后的结果中不应包含任何 DOI 已在集合中的论文。
**Validates: Requirements 2.3**

### Property 4: 去重记录更新
*For any* 通过去重的新论文，处理完成后其 DOI 应存在于去重记录中。
**Validates: Requirements 2.4**

### Property 5: Q-Score 计算与范围
*For any* 四个分量分数（各在 0-100 范围内）和权重之和为 1.0 的权重配置，Q-Score 应等于加权求和，且结果在 [0, 100] 范围内。默认权重 W1=0.35, W2=0.25, W3=0.15, W4=0.25 之和应等于 1.0。
**Validates: Requirements 3.1, 3.2, 3.7**

### Property 6: 新鲜度评分映射
*For any* 论文发表年份和当前年份，新鲜度分数应严格遵循映射规则：差值 0→100, 1→80, 2→60, 3→40, 4→20, ≥5→10。
**Validates: Requirements 3.3**

### Property 7: 会议等级评分映射
*For any* 会议/期刊名称和 venue tier 表，评分应严格遵循映射：S→100, A→75, B→50, C→25, 未收录→10。
**Validates: Requirements 3.4**

### Property 8: 引用归一化范围
*For any* 包含至少两篇论文的批次，归一化后的引用分数应全部在 [0, 100] 范围内，且最大值为 100、最小值为 0。
**Validates: Requirements 3.5**

### Property 9: Q-Score 降序排列
*For any* 已评分的论文列表，排序后每篇论文的 Q-Score 应大于等于其后一篇论文的 Q-Score。
**Validates: Requirements 4.1**

### Property 10: Q-Score 分类正确性
*For any* 已评分论文，Q-Score ≥ 60 的状态应为 AUTO_DOWNLOAD，30 ≤ Q-Score < 60 的状态应为 PENDING_REVIEW，Q-Score < 30 的状态应为 FOLDED。
**Validates: Requirements 4.2, 4.3, 4.4**

### Property 11: Unpaywall URL 提取
*For any* 包含 `best_oa_location` 的 Unpaywall API 响应，Resolver 应返回该 location 的 URL 作为下载链接。
**Validates: Requirements 5.2**

### Property 12: Semantic Scholar URL 提取
*For any* 包含有效 `openAccessPdf` 的 Semantic Scholar API 响应，Resolver 应返回该 PDF 的 URL 作为下载链接。
**Validates: Requirements 5.4**

### Property 13: PDF 文件验证
*For any* 文件内容，`validate_pdf` 函数应返回 true 当且仅当文件内容以 `%PDF` 字节开头。
**Validates: Requirements 6.2, 6.3**

### Property 14: 失败下载记录
*For any* 经过所有重试仍失败的下载，`failed_downloads.json` 中应包含该 DOI 的记录，且记录包含失败原因和时间戳。
**Validates: Requirements 6.5**

### Property 15: DBLP 请求间隔
*For any* 连续两次 DBLP API 请求，Rate_Limiter 应确保两次请求的时间间隔不少于 1 秒。
**Validates: Requirements 7.1**

### Property 16: Unpaywall 并发限制
*For any* 时刻，同时进行的 Unpaywall API 请求数不应超过 3 个，且任意 1 秒窗口内的请求数不应超过 10 次。
**Validates: Requirements 7.2**

### Property 17: Semantic Scholar 并发限制
*For any* 时刻，同时进行的 Semantic Scholar API 请求数不应超过 1 个，且任意 1 秒窗口内的请求数不应超过 1 次。
**Validates: Requirements 7.3**

### Property 18: PDF 下载并发限制
*For any* 时刻，同时进行的 PDF 下载数不应超过 5 个。
**Validates: Requirements 7.5**

### Property 19: 增量拉取日期过滤
*For any* 增量更新执行，Fetcher 发送给 API 的请求参数应包含上次检查时间作为起始日期过滤条件。
**Validates: Requirements 8.2**

### Property 20: 更新日志记录
*For any* 完成的增量更新，`update_log.json` 中应包含该次更新的时间戳、新增数量和处理结果。
**Validates: Requirements 8.4**

### Property 21: 文件名生成与特殊字符处理
*For any* 论文元数据，生成的文件名应匹配模式 `[会议]_[年份]_[作者]_[标题缩写].pdf`，且不包含文件系统不允许的特殊字符（特殊字符应被替换为下划线）。
**Validates: Requirements 9.1, 9.3**

### Property 22: 元数据完整性
*For any* 已交付的论文，`metadata.json` 中的记录应包含 DOI、标题、作者、Q-Score、下载状态等所有必需字段。
**Validates: Requirements 9.2**

### Property 23: 元数据 DOI 唯一性
*For any* `metadata.json` 的状态，其中所有记录的 DOI 字段应互不相同。
**Validates: Requirements 9.4**

### Property 24: LLM 响应解析
*For any* 有效的 LLM JSON 响应字符串，Brain 的解析函数应正确提取 score（0-100 数值）和 reason（字符串）字段。
**Validates: Requirements 10.3**

### Property 25: 批量评估分批
*For any* N 篇论文的列表，Brain 应将其分为 ceil(N/10) 个批次，每批不超过 10 篇。
**Validates: Requirements 10.4**

### Property 26: 摘要长度限制
*For any* 成功生成的一句话摘要，其字符数应不超过 50。
**Validates: Requirements 11.1**

### Property 27: 关键词数量范围
*For any* 成功生成的关键词列表，其数量应在 5 到 10 之间（含边界）。
**Validates: Requirements 11.2**

### Property 28: 主题标签赋值
*For any* 成功完成聚类的论文批次，每篇论文的 topic_tag 字段应为非空字符串。
**Validates: Requirements 12.3**

### Property 29: 论文搜索过滤
*For any* 搜索关键词和论文列表，搜索结果中的每篇论文的标题或作者应包含该关键词（模糊匹配）。
**Validates: Requirements 14.2**

### Property 30: 论文条件筛选
*For any* 筛选条件（会议、年份、Q-Score 范围、主题标签）和论文列表，筛选结果中的每篇论文应满足所有指定条件。
**Validates: Requirements 14.3**

### Property 31: 默认 Q-Score 排序
*For any* 论文列表的默认展示，论文应按 Q-Score 降序排列。
**Validates: Requirements 14.5**

### Property 32: 订阅删除保留论文
*For any* 订阅删除操作，该订阅关联的已下载论文应保留在 metadata.json 中不被删除。
**Validates: Requirements 15.3**

## 错误处理

### 外部 API 错误

| 错误场景 | 处理策略 |
|----------|----------|
| DBLP API 超时/错误 | 记录错误日志，返回描述性错误消息，任务标记为失败 |
| Crossref API 超时/错误 | 同上 |
| Unpaywall API 无结果 | 降级到 Semantic Scholar |
| Semantic Scholar API 无结果 | 标记论文为 PAYWALL_LOCKED |
| DeepSeek LLM API 失败 | 相关性默认 50 分，摘要设为空字符串，聚类标签设为"未分类" |

### 下载错误

| 错误场景 | 处理策略 |
|----------|----------|
| HTTP 超时 | 指数退避重试（2s/4s/8s），最多 3 次 |
| 非 PDF 响应 | 标记为失败，记入 failed_downloads.json |
| 网络错误 | 同 HTTP 超时处理 |
| 所有重试失败 | 写入 failed_downloads.json，支持手动重试 |

### 数据完整性

| 错误场景 | 处理策略 |
|----------|----------|
| JSON 文件损坏 | 备份损坏文件，创建新的空文件 |
| DOI 重复写入 | metadata.json 写入前检查 DOI 唯一性 |
| 文件名冲突 | 追加数字后缀（如 `_2`） |

### WebSocket 错误

| 错误场景 | 处理策略 |
|----------|----------|
| 连接断开 | 前端自动重连，重连后同步最新状态 |
| 广播失败 | 记录日志，不影响后端流水线执行 |

## 测试策略

### 测试框架

- **后端单元测试**: pytest + pytest-asyncio
- **后端属性测试**: hypothesis（Python 属性测试库）
- **前端单元测试**: Vitest + React Testing Library
- **前端属性测试**: fast-check（TypeScript 属性测试库）

### 属性测试配置

- 每个属性测试最少运行 100 次迭代
- 每个属性测试必须用注释引用设计文档中的属性编号
- 标签格式: `Feature: autopaper-hunter, Property {N}: {属性标题}`

### 测试分层

**单元测试（具体示例和边界情况）**:
- API 响应解析的具体示例
- 错误处理边界情况（空响应、格式异常、超时）
- 文件名生成的特殊字符边界
- Q-Score 边界值（0, 30, 59, 60, 100）
- 空关键词列表、空论文列表等边界

**属性测试（通用属性验证）**:
- 所有 32 个正确性属性对应的属性测试
- 使用 hypothesis/fast-check 生成随机输入
- 重点覆盖纯函数（评分计算、过滤、文件名生成、归一化）

**集成测试**:
- 完整流水线端到端测试（使用 mock API）
- WebSocket 通信测试
- REST API 端点测试

### 后端测试重点

| 模块 | 属性测试 | 单元测试重点 |
|------|----------|-------------|
| Fetcher | P1 (解析), P2 (过滤), P3 (去重) | API 错误处理, 空响应 |
| Ranker | P5-P10 (评分/排序/分类) | 边界值, 权重配置 |
| Resolver | P11-P13 (URL提取/PDF验证) | 降级逻辑, PAYWALL_LOCKED |
| Downloader | P14 (失败记录) | 重试逻辑, 指数退避 |
| Delivery | P21-P23 (命名/元数据) | 特殊字符, 文件冲突 |
| Brain | P24-P28 (LLM解析/批量/摘要) | API 失败降级, 格式异常 |
| Rate Limiter | P15-P18 (限流) | 并发控制, 配置变更 |

### 前端测试重点

| 模块 | 属性测试 | 单元测试重点 |
|------|----------|-------------|
| 论文列表 | P29-P31 (搜索/筛选/排序) | 空列表, 无匹配结果 |
| 订阅管理 | P32 (删除保留) | CRUD 操作 |
