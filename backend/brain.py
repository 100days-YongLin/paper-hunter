"""Brain module -- LLM-powered semantic evaluation using DeepSeek V3.2.

Provides relevance scoring for papers against a research topic using the
OpenAI-compatible DeepSeek API via httpx.

Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 11.1, 11.2, 11.3, 11.4, 12.1, 12.2, 12.3, 12.4
"""

from __future__ import annotations

import json
import logging
import math
from typing import Any, Optional

import httpx

from backend.models import PaperMetadata, RelevanceResult

logger = logging.getLogger(__name__)

# Default batch size for paper evaluation (Requirement 10.4)
BATCH_SIZE = 10

# Default relevance score when LLM call fails (Requirement 10.5)
DEFAULT_SCORE = 50

# DeepSeek model identifier
MODEL_NAME = "deepseek-chat"


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------


def split_into_batches(
    papers: list[PaperMetadata], batch_size: int = BATCH_SIZE
) -> list[list[PaperMetadata]]:
    """Split a list of papers into chunks of *batch_size*.

    Returns an empty list when *papers* is empty.
    """
    if not papers:
        return []
    return [papers[i : i + batch_size] for i in range(0, len(papers), batch_size)]


def _default_results(dois: list[str]) -> list[RelevanceResult]:
    """Return default RelevanceResult entries for each DOI.

    Every result gets DEFAULT_SCORE and a generic reason string.
    """
    return [
        RelevanceResult(doi=doi, score=DEFAULT_SCORE, reason="LLM评估不可用，使用默认分数")
        for doi in dois
    ]


def parse_llm_response(content: str, papers: list[PaperMetadata]) -> list[RelevanceResult]:
    """Parse a JSON response string from the LLM into RelevanceResult list.

    Handles:
    - Markdown code blocks
    - Invalid / empty JSON -> default results
    - JSON object (not array) -> default results
    - Missing DOIs -> default score for those papers
    - Missing score field -> DEFAULT_SCORE
    - Missing reason field -> fallback string
    - Score clamping to [0, 100]
    - Non-numeric scores -> DEFAULT_SCORE
    - Non-dict items in array are skipped
    - Results are returned in the same order as papers (not LLM response order)
    """
    dois = [p.doi for p in papers]

    # Strip markdown code fences if present
    text = content.strip()
    if text.startswith("```"):
        # Remove opening fence (with optional language tag)
        first_newline = text.index("\n") if "\n" in text else len(text)
        text = text[first_newline + 1:]
        # Remove closing fence
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3].rstrip()

    # Attempt JSON parse
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        logger.warning("Failed to parse LLM response as JSON, returning defaults")
        return _default_results(dois)

    if not isinstance(data, list):
        logger.warning("LLM response is not a JSON array, returning defaults")
        return _default_results(dois)

    # Build a lookup from DOI -> parsed item
    doi_to_item: dict[str, dict[str, Any]] = {}
    for item in data:
        if not isinstance(item, dict):
            continue
        item_doi = item.get("doi")
        if item_doi is not None:
            doi_to_item[item_doi] = item

    # Build results in input paper order
    results: list[RelevanceResult] = []
    for doi in dois:
        item = doi_to_item.get(doi)
        if item is None:
            results.append(
                RelevanceResult(doi=doi, score=DEFAULT_SCORE, reason="LLM评估不可用，使用默认分数")
            )
            continue

        # Parse score
        raw_score = item.get("score")
        try:
            score = float(raw_score)
        except (TypeError, ValueError):
            score = DEFAULT_SCORE
        else:
            # Clamp to [0, 100]
            score = max(0.0, min(100.0, score))

        # Parse reason
        reason = item.get("reason")
        if not reason or not isinstance(reason, str):
            reason = "LLM未提供理由"

        results.append(RelevanceResult(doi=doi, score=score, reason=reason))

    return results


def _build_relevance_prompt(
    research_topic: str, papers: list[PaperMetadata]
) -> str:
    """Build the prompt sent to the LLM for relevance evaluation.

    The prompt includes the research topic, and for each paper its number,
    title, DOI, and abstract (or "无摘要" when absent).  It requests a JSON
    array with score and reason fields.
    """
    lines: list[str] = []
    lines.append(f"请评估以下论文与研究方向「{research_topic}」的相关性。")
    lines.append("")
    for idx, paper in enumerate(papers, start=1):
        abstract_text = paper.abstract if paper.abstract is not None else "无摘要"
        lines.append(f"论文 {idx}:")
        lines.append(f"  标题: {paper.title}")
        lines.append(f"  DOI: {paper.doi}")
        lines.append(f"  摘要: {abstract_text}")
        lines.append("")
    lines.append(
        "请以 JSON 数组格式返回每篇论文的评估结果，每个元素包含以下字段："
    )
    lines.append('  - "doi": 论文的 DOI')
    lines.append('  - "score": 相关性评分（0-100 整数）')
    lines.append('  - "reason": 一句话评估理由')
    lines.append("")
    lines.append("示例格式:")
    lines.append('[{"doi": "10.1145/xxxxx", "score": 85, "reason": "该论文直接研究了相关主题"}]')
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# BrainService
# ---------------------------------------------------------------------------


class BrainService:
    """LLM-powered semantic evaluation service using DeepSeek V3.2.

    Uses the OpenAI-compatible chat completions endpoint via httpx.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.deepseek.com",
        model: str = MODEL_NAME,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._client = http_client

    def _get_client(self) -> httpx.AsyncClient:
        """Return the configured HTTP client, or create a new one."""
        if self._client is not None:
            return self._client
        return httpx.AsyncClient()

    async def _call_chat_completions(self, prompt: str) -> str:
        """POST to the chat/completions endpoint and return the content string."""
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
        }

        client = self._get_client()
        response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"]

    async def evaluate_relevance(
        self,
        research_topic: str,
        papers: list[PaperMetadata],
    ) -> list[RelevanceResult]:
        """Evaluate relevance of papers against research_topic.

        Papers are processed in batches of BATCH_SIZE.  If a batch call
        fails, default scores are used for that batch.  Results are returned
        in the same order as the input papers.
        """
        if not papers:
            return []

        batches = split_into_batches(papers)
        all_results: list[RelevanceResult] = []

        for batch in batches:
            prompt = _build_relevance_prompt(research_topic, batch)
            try:
                content = await self._call_chat_completions(prompt)
                batch_results = parse_llm_response(content, batch)
            except Exception:
                logger.exception("LLM batch call failed, using default scores")
                batch_results = _default_results([p.doi for p in batch])
            all_results.extend(batch_results)

        return all_results

    async def generate_summary(self, abstract: str) -> str:
        """Generate a <=50 character Chinese one-sentence summary of the abstract.

        Requirements: 11.1, 11.3
        - On success, returns a Chinese summary of at most 50 characters.
        - On any failure, logs the error and returns an empty string.
        """
        prompt = (
            "请根据以下论文摘要，生成一句不超过50个字的中文总结。\n"
            "只返回总结内容，不要包含任何其他文字。\n\n"
            f"摘要：{abstract}"
        )
        try:
            content = await self._call_chat_completions(prompt)
            summary = content.strip()
            return summary
        except Exception:
            logger.exception("Failed to generate summary, returning empty string")
            return ""

    async def expand_keywords(self, research_topic: str) -> list[str]:
        """Generate 5-10 related search keywords for the given research topic.

        Requirements: 11.2, 11.4
        - Returns a list of 5-10 keyword strings.
        - On failure, logs the error and returns an empty list.
        """
        prompt = (
            f"请根据研究方向「{research_topic}」，生成5到10个相关的搜索关键词。\n"
            '请以JSON数组格式返回，例如：[\"关键词1\", \"关键词2\", \"关键词3\"]\n'
            "只返回JSON数组，不要包含任何其他文字。"
        )
        try:
            content = await self._call_chat_completions(prompt)
            text = content.strip()
            # Strip markdown code fences if present (same logic as parse_llm_response)
            if text.startswith("```"):
                first_newline = text.index("\n") if "\n" in text else len(text)
                text = text[first_newline + 1:]
                if text.rstrip().endswith("```"):
                    text = text.rstrip()[:-3].rstrip()
            keywords = json.loads(text)
            if not isinstance(keywords, list):
                logger.warning("LLM returned non-list for keywords, returning empty list")
                return []
            return [str(kw) for kw in keywords if kw]
        except Exception:
            logger.exception("Failed to expand keywords, returning empty list")
            return []

    async def cluster_papers(
        self, papers: list[PaperMetadata]
    ) -> dict[str, list[str]]:
        """Cluster papers by research topic based on titles and abstracts.

        Requirements: 12.1, 12.2, 12.3, 12.4
        - Returns a dict mapping topic labels to lists of DOIs.
        - On failure, returns {"未分类": [all DOIs]}.
        """
        all_dois = [p.doi for p in papers]
        if not papers:
            return {}

        lines: list[str] = []
        lines.append("请根据以下论文的标题和摘要，按研究主题对论文进行分组。")
        lines.append("为每个分组生成一个描述性标签（如\"方法类\"\u3001\"用户研究类\"\u3001\"系统工具类\"\uff09。")
        lines.append("")
        for idx, paper in enumerate(papers, start=1):
            abstract_text = paper.abstract if paper.abstract is not None else "无摘要"
            lines.append(f"论文 {idx}:")
            lines.append(f"  标题: {paper.title}")
            lines.append(f"  DOI: {paper.doi}")
            lines.append(f"  摘要: {abstract_text}")
            lines.append("")
        lines.append(
            '请以JSON格式返回，格式为：{"clusters": [{"label": "标签名", "dois": ["DOI1", "DOI2"]}]}'
        )
        lines.append("只返回JSON，不要包含任何其他文字。")
        prompt = "\n".join(lines)

        try:
            content = await self._call_chat_completions(prompt)
            text = content.strip()
            # Strip markdown code fences if present
            if text.startswith("```"):
                first_newline = text.index("\n") if "\n" in text else len(text)
                text = text[first_newline + 1:]
                if text.rstrip().endswith("```"):
                    text = text.rstrip()[:-3].rstrip()
            data = json.loads(text)
            if not isinstance(data, dict) or "clusters" not in data:
                logger.warning("LLM returned unexpected format for clustering")
                return {"未分类": all_dois}
            clusters = data["clusters"]
            if not isinstance(clusters, list):
                logger.warning("LLM clusters field is not a list")
                return {"未分类": all_dois}
            result: dict[str, list[str]] = {}
            for cluster in clusters:
                if not isinstance(cluster, dict):
                    continue
                label = cluster.get("label", "未分类")
                dois = cluster.get("dois", [])
                if not isinstance(label, str) or not label:
                    label = "未分类"
                if not isinstance(dois, list):
                    continue
                result[label] = [str(d) for d in dois if d]
            if not result:
                return {"未分类": all_dois}
            return result
        except Exception:
            logger.exception("Failed to cluster papers, returning default label")
            return {"未分类": all_dois}
