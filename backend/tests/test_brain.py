"""Tests for backend.brain — BrainService LLM evaluation.

Covers:
- Batch splitting logic (Requirement 10.4)
- LLM response JSON parsing (Requirement 10.3)
- Error handling and default scores (Requirement 10.5)
- OpenAI-compatible API configuration (Requirement 10.2)
- End-to-end evaluate_relevance with mocked HTTP client (Requirements 10.1-10.5)

Requirements: 10.1, 10.2, 10.3, 10.4, 10.5
"""

from __future__ import annotations

import json
import math
from typing import Optional
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from backend.brain import (
    BATCH_SIZE,
    DEFAULT_SCORE,
    BrainService,
    _build_relevance_prompt,
    _default_results,
    parse_llm_response,
    split_into_batches,
)
from backend.models import PaperMetadata, RelevanceResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_paper(
    doi: str = "10.1145/0001",
    title: str = "Test Paper",
    abstract: Optional[str] = "This is a test abstract.",
    year: int = 2024,
    venue: str = "CHI",
) -> PaperMetadata:
    """Create a PaperMetadata with minimal required fields."""
    return PaperMetadata(
        doi=doi,
        title=title,
        authors=["Author A"],
        year=year,
        venue=venue,
        source="dblp",
        abstract=abstract,
    )


def _make_papers(n: int) -> list[PaperMetadata]:
    """Create n distinct papers."""
    return [_make_paper(doi=f"10.1145/{i:04d}", title=f"Paper {i}") for i in range(n)]


def _make_llm_response_json(papers: list[PaperMetadata], scores: list[int] | None = None) -> str:
    """Build a valid JSON response string matching the expected LLM output format."""
    if scores is None:
        scores = [80] * len(papers)
    items = []
    for paper, score in zip(papers, scores):
        items.append({
            "doi": paper.doi,
            "score": score,
            "reason": f"Relevant to topic (score={score})",
        })
    return json.dumps(items)


def _make_httpx_response(content: str, status_code: int = 200) -> httpx.Response:
    """Create a mock httpx.Response with OpenAI-compatible JSON body."""
    body = {
        "choices": [
            {
                "message": {
                    "content": content,
                }
            }
        ]
    }
    response = httpx.Response(
        status_code=status_code,
        json=body,
        request=httpx.Request("POST", "https://api.deepseek.com/chat/completions"),
    )
    return response


# ===================================================================
# split_into_batches
# ===================================================================

class TestSplitIntoBatches:
    """Requirement 10.4 — papers split into batches of 10."""

    def test_empty_list(self):
        assert split_into_batches([]) == []

    def test_fewer_than_batch_size(self):
        papers = _make_papers(5)
        batches = split_into_batches(papers)
        assert len(batches) == 1
        assert len(batches[0]) == 5

    def test_exactly_batch_size(self):
        papers = _make_papers(10)
        batches = split_into_batches(papers)
        assert len(batches) == 1
        assert len(batches[0]) == 10

    def test_one_more_than_batch_size(self):
        papers = _make_papers(11)
        batches = split_into_batches(papers)
        assert len(batches) == 2
        assert len(batches[0]) == 10
        assert len(batches[1]) == 1

    def test_multiple_full_batches(self):
        papers = _make_papers(30)
        batches = split_into_batches(papers)
        assert len(batches) == 3
        assert all(len(b) == 10 for b in batches)

    def test_partial_last_batch(self):
        papers = _make_papers(23)
        batches = split_into_batches(papers)
        assert len(batches) == 3
        assert len(batches[0]) == 10
        assert len(batches[1]) == 10
        assert len(batches[2]) == 3

    def test_single_paper(self):
        papers = _make_papers(1)
        batches = split_into_batches(papers)
        assert len(batches) == 1
        assert len(batches[0]) == 1

    def test_batch_count_formula(self):
        """Number of batches should equal ceil(N / batch_size)."""
        for n in [1, 5, 10, 11, 20, 25, 100]:
            papers = _make_papers(n)
            batches = split_into_batches(papers)
            expected = math.ceil(n / BATCH_SIZE)
            assert len(batches) == expected, f"Failed for n={n}"

    def test_custom_batch_size(self):
        papers = _make_papers(7)
        batches = split_into_batches(papers, batch_size=3)
        assert len(batches) == 3
        assert len(batches[0]) == 3
        assert len(batches[1]) == 3
        assert len(batches[2]) == 1

    def test_preserves_order(self):
        papers = _make_papers(15)
        batches = split_into_batches(papers)
        flattened = [p for batch in batches for p in batch]
        assert [p.doi for p in flattened] == [p.doi for p in papers]

    def test_all_papers_present(self):
        """Every paper should appear exactly once across all batches."""
        papers = _make_papers(27)
        batches = split_into_batches(papers)
        flattened = [p for batch in batches for p in batch]
        assert len(flattened) == 27
        assert set(p.doi for p in flattened) == set(p.doi for p in papers)


# ===================================================================
# parse_llm_response
# ===================================================================

class TestParseLlmResponse:
    """Requirement 10.3 — structured JSON parsing from LLM output."""

    def test_valid_json_array(self):
        papers = _make_papers(3)
        content = _make_llm_response_json(papers, [90, 70, 50])
        results = parse_llm_response(content, papers)
        assert len(results) == 3
        assert results[0].score == 90
        assert results[1].score == 70
        assert results[2].score == 50

    def test_extracts_doi_score_reason(self):
        papers = [_make_paper(doi="10.1/test")]
        content = json.dumps([{"doi": "10.1/test", "score": 85, "reason": "Very relevant"}])
        results = parse_llm_response(content, papers)
        assert results[0].doi == "10.1/test"
        assert results[0].score == 85.0
        assert results[0].reason == "Very relevant"

    def test_invalid_json_returns_defaults(self):
        papers = _make_papers(2)
        results = parse_llm_response("this is not json", papers)
        assert len(results) == 2
        assert all(r.score == DEFAULT_SCORE for r in results)

    def test_empty_string_returns_defaults(self):
        papers = _make_papers(2)
        results = parse_llm_response("", papers)
        assert len(results) == 2
        assert all(r.score == DEFAULT_SCORE for r in results)

    def test_json_object_not_array_returns_defaults(self):
        """A JSON object (not array) should trigger default scores."""
        papers = _make_papers(1)
        content = json.dumps({"doi": "10.1/x", "score": 80, "reason": "ok"})
        results = parse_llm_response(content, papers)
        assert len(results) == 1
        assert results[0].score == DEFAULT_SCORE

    def test_missing_doi_in_response_uses_default(self):
        """If a paper's DOI is missing from the response, use default score."""
        papers = _make_papers(2)
        # Only return result for the first paper
        content = json.dumps([{
            "doi": papers[0].doi,
            "score": 90,
            "reason": "Great match",
        }])
        results = parse_llm_response(content, papers)
        assert results[0].score == 90
        assert results[1].score == DEFAULT_SCORE

    def test_missing_score_field_uses_default(self):
        papers = [_make_paper(doi="10.1/x")]
        content = json.dumps([{"doi": "10.1/x", "reason": "no score field"}])
        results = parse_llm_response(content, papers)
        assert results[0].score == DEFAULT_SCORE

    def test_missing_reason_field_uses_fallback(self):
        papers = [_make_paper(doi="10.1/x")]
        content = json.dumps([{"doi": "10.1/x", "score": 75}])
        results = parse_llm_response(content, papers)
        assert results[0].score == 75
        assert isinstance(results[0].reason, str)
        assert len(results[0].reason) > 0

    def test_score_clamped_above_100(self):
        papers = [_make_paper(doi="10.1/x")]
        content = json.dumps([{"doi": "10.1/x", "score": 150, "reason": "over"}])
        results = parse_llm_response(content, papers)
        assert results[0].score == 100.0

    def test_score_clamped_below_0(self):
        papers = [_make_paper(doi="10.1/x")]
        content = json.dumps([{"doi": "10.1/x", "score": -20, "reason": "under"}])
        results = parse_llm_response(content, papers)
        assert results[0].score == 0.0

    def test_non_numeric_score_uses_default(self):
        papers = [_make_paper(doi="10.1/x")]
        content = json.dumps([{"doi": "10.1/x", "score": "high", "reason": "text score"}])
        results = parse_llm_response(content, papers)
        assert results[0].score == DEFAULT_SCORE

    def test_markdown_code_block_stripped(self):
        """LLM sometimes wraps JSON in markdown code blocks."""
        papers = [_make_paper(doi="10.1/x")]
        inner = json.dumps([{"doi": "10.1/x", "score": 88, "reason": "good"}])
        content = f"```json\n{inner}\n```"
        results = parse_llm_response(content, papers)
        assert results[0].score == 88

    def test_markdown_code_block_no_language(self):
        """Markdown code block without language specifier."""
        papers = [_make_paper(doi="10.1/x")]
        inner = json.dumps([{"doi": "10.1/x", "score": 72, "reason": "ok"}])
        content = f"```\n{inner}\n```"
        results = parse_llm_response(content, papers)
        assert results[0].score == 72

    def test_non_dict_items_in_array_skipped(self):
        """Non-dict items in the JSON array should be skipped."""
        papers = [_make_paper(doi="10.1/x")]
        content = json.dumps(["not a dict", {"doi": "10.1/x", "score": 60, "reason": "ok"}])
        results = parse_llm_response(content, papers)
        assert results[0].score == 60

    def test_preserves_paper_order(self):
        """Results should match the order of input papers, not the LLM response order."""
        papers = _make_papers(3)
        # Return in reverse order
        items = [
            {"doi": papers[2].doi, "score": 30, "reason": "low"},
            {"doi": papers[0].doi, "score": 90, "reason": "high"},
            {"doi": papers[1].doi, "score": 60, "reason": "mid"},
        ]
        content = json.dumps(items)
        results = parse_llm_response(content, papers)
        assert results[0].doi == papers[0].doi
        assert results[0].score == 90
        assert results[1].doi == papers[1].doi
        assert results[1].score == 60
        assert results[2].doi == papers[2].doi
        assert results[2].score == 30


# ===================================================================
# _default_results
# ===================================================================

class TestDefaultResults:
    """Requirement 10.5 — default score=50 on failure."""

    def test_returns_correct_count(self):
        results = _default_results(["10.1/a", "10.1/b", "10.1/c"])
        assert len(results) == 3

    def test_all_scores_are_default(self):
        results = _default_results(["10.1/a", "10.1/b"])
        assert all(r.score == DEFAULT_SCORE for r in results)

    def test_dois_preserved(self):
        dois = ["10.1/x", "10.1/y"]
        results = _default_results(dois)
        assert [r.doi for r in results] == dois

    def test_reasons_are_strings(self):
        results = _default_results(["10.1/a"])
        assert isinstance(results[0].reason, str)
        assert len(results[0].reason) > 0

    def test_empty_list(self):
        results = _default_results([])
        assert results == []


# ===================================================================
# _build_relevance_prompt
# ===================================================================

class TestBuildRelevancePrompt:
    """Requirement 10.1 — prompt includes research topic and paper info."""

    def test_includes_research_topic(self):
        papers = [_make_paper()]
        prompt = _build_relevance_prompt("HCI and LLM", papers)
        assert "HCI and LLM" in prompt

    def test_includes_paper_title(self):
        papers = [_make_paper(title="My Great Paper")]
        prompt = _build_relevance_prompt("topic", papers)
        assert "My Great Paper" in prompt

    def test_includes_paper_doi(self):
        papers = [_make_paper(doi="10.1145/special")]
        prompt = _build_relevance_prompt("topic", papers)
        assert "10.1145/special" in prompt

    def test_includes_abstract(self):
        papers = [_make_paper(abstract="This paper studies X.")]
        prompt = _build_relevance_prompt("topic", papers)
        assert "This paper studies X." in prompt

    def test_no_abstract_shows_placeholder(self):
        papers = [_make_paper(abstract=None)]
        prompt = _build_relevance_prompt("topic", papers)
        assert "无摘要" in prompt

    def test_multiple_papers_numbered(self):
        papers = _make_papers(3)
        prompt = _build_relevance_prompt("topic", papers)
        assert "论文 1" in prompt
        assert "论文 2" in prompt
        assert "论文 3" in prompt

    def test_requests_json_format(self):
        papers = [_make_paper()]
        prompt = _build_relevance_prompt("topic", papers)
        assert "JSON" in prompt
        assert "score" in prompt
        assert "reason" in prompt


# ===================================================================
# BrainService.__init__
# ===================================================================

class TestBrainServiceInit:
    """Requirement 10.2 — OpenAI-compatible API with custom base_url."""

    def test_default_base_url(self):
        service = BrainService(api_key="test-key")
        assert service.base_url == "https://api.deepseek.com"

    def test_custom_base_url(self):
        service = BrainService(api_key="test-key", base_url="https://custom.api.com")
        assert service.base_url == "https://custom.api.com"

    def test_trailing_slash_stripped(self):
        service = BrainService(api_key="test-key", base_url="https://api.deepseek.com/")
        assert service.base_url == "https://api.deepseek.com"

    def test_model_default(self):
        service = BrainService(api_key="test-key")
        assert service.model == "deepseek-chat"

    def test_custom_model(self):
        service = BrainService(api_key="test-key", model="deepseek-v3")
        assert service.model == "deepseek-v3"

    def test_api_key_stored(self):
        service = BrainService(api_key="my-secret-key")
        assert service.api_key == "my-secret-key"

    def test_custom_http_client(self):
        client = httpx.AsyncClient()
        service = BrainService(api_key="key", http_client=client)
        assert service._get_client() is client


# ===================================================================
# BrainService.evaluate_relevance
# ===================================================================

class TestEvaluateRelevance:
    """Requirements 10.1-10.5 — end-to-end evaluation with mocked HTTP client."""

    @pytest.fixture()
    def service(self) -> BrainService:
        return BrainService(api_key="test-key")

    @pytest.mark.asyncio
    async def test_empty_papers_returns_empty(self, service):
        results = await service.evaluate_relevance("topic", [])
        assert results == []

    @pytest.mark.asyncio
    async def test_single_paper_success(self, service):
        papers = [_make_paper(doi="10.1/single")]
        response_content = json.dumps([
            {"doi": "10.1/single", "score": 85, "reason": "Highly relevant"}
        ])

        service._call_chat_completions = AsyncMock(return_value=response_content)

        results = await service.evaluate_relevance("HCI research", papers)
        assert len(results) == 1
        assert results[0].doi == "10.1/single"
        assert results[0].score == 85
        assert results[0].reason == "Highly relevant"

    @pytest.mark.asyncio
    async def test_batch_of_10_single_api_call(self, service):
        """10 papers should result in exactly 1 API call."""
        papers = _make_papers(10)
        response_content = _make_llm_response_json(papers)

        mock_call = AsyncMock(return_value=response_content)
        service._call_chat_completions = mock_call

        results = await service.evaluate_relevance("topic", papers)
        assert len(results) == 10
        assert mock_call.call_count == 1

    @pytest.mark.asyncio
    async def test_11_papers_two_api_calls(self, service):
        """11 papers should result in 2 API calls (batch of 10 + batch of 1)."""
        papers = _make_papers(11)

        batch1_response = _make_llm_response_json(papers[:10])
        batch2_response = _make_llm_response_json(papers[10:])

        mock_call = AsyncMock(side_effect=[batch1_response, batch2_response])
        service._call_chat_completions = mock_call

        results = await service.evaluate_relevance("topic", papers)
        assert len(results) == 11
        assert mock_call.call_count == 2

    @pytest.mark.asyncio
    async def test_25_papers_three_api_calls(self, service):
        """25 papers -> 3 batches (10 + 10 + 5)."""
        papers = _make_papers(25)

        responses = [
            _make_llm_response_json(papers[0:10]),
            _make_llm_response_json(papers[10:20]),
            _make_llm_response_json(papers[20:25]),
        ]
        mock_call = AsyncMock(side_effect=responses)
        service._call_chat_completions = mock_call

        results = await service.evaluate_relevance("topic", papers)
        assert len(results) == 25
        assert mock_call.call_count == 3

    @pytest.mark.asyncio
    async def test_api_failure_returns_default_scores(self, service):
        """When the API call raises an exception, all papers get default score=50."""
        papers = _make_papers(3)
        service._call_chat_completions = AsyncMock(
            side_effect=Exception("API connection error")
        )

        results = await service.evaluate_relevance("topic", papers)
        assert len(results) == 3
        assert all(r.score == DEFAULT_SCORE for r in results)

    @pytest.mark.asyncio
    async def test_partial_batch_failure(self, service):
        """If one batch fails but another succeeds, only the failed batch gets defaults."""
        papers = _make_papers(15)

        batch1_response = _make_llm_response_json(papers[:10], [90] * 10)
        mock_call = AsyncMock(side_effect=[
            batch1_response,
            Exception("Batch 2 failed"),
        ])
        service._call_chat_completions = mock_call

        results = await service.evaluate_relevance("topic", papers)
        assert len(results) == 15
        # First 10 should have score 90
        for r in results[:10]:
            assert r.score == 90
        # Last 5 should have default score
        for r in results[10:]:
            assert r.score == DEFAULT_SCORE

    @pytest.mark.asyncio
    async def test_malformed_response_returns_defaults(self, service):
        """Malformed LLM response -> default scores for that batch."""
        papers = _make_papers(3)
        service._call_chat_completions = AsyncMock(
            return_value="I cannot evaluate these papers."
        )

        results = await service.evaluate_relevance("topic", papers)
        assert len(results) == 3
        assert all(r.score == DEFAULT_SCORE for r in results)

    @pytest.mark.asyncio
    async def test_empty_content_returns_defaults(self, service):
        """If LLM returns empty content, use defaults."""
        papers = _make_papers(2)
        service._call_chat_completions = AsyncMock(return_value="")

        results = await service.evaluate_relevance("topic", papers)
        assert len(results) == 2
        assert all(r.score == DEFAULT_SCORE for r in results)

    @pytest.mark.asyncio
    async def test_results_preserve_input_order(self, service):
        """Results should be in the same order as input papers."""
        papers = _make_papers(5)
        scores = [10, 20, 30, 40, 50]
        response_content = _make_llm_response_json(papers, scores)
        service._call_chat_completions = AsyncMock(return_value=response_content)

        results = await service.evaluate_relevance("topic", papers)
        for i, (result, paper) in enumerate(zip(results, papers)):
            assert result.doi == paper.doi
            assert result.score == scores[i]

    @pytest.mark.asyncio
    async def test_passes_correct_model_in_payload(self, service):
        """The API call should use the configured model name."""
        papers = [_make_paper()]
        response_content = _make_llm_response_json(papers)

        # Mock at the HTTP level to inspect the payload
        mock_client = AsyncMock()
        mock_response = _make_httpx_response(response_content)
        mock_client.post = AsyncMock(return_value=mock_response)
        service._client = mock_client

        await service.evaluate_relevance("topic", papers)

        call_kwargs = mock_client.post.call_args
        payload = call_kwargs.kwargs.get("json") or call_kwargs[1].get("json")
        assert payload["model"] == "deepseek-chat"

    @pytest.mark.asyncio
    async def test_sends_authorization_header(self, service):
        """The API call should include the Bearer token."""
        papers = [_make_paper()]
        response_content = _make_llm_response_json(papers)

        mock_client = AsyncMock()
        mock_response = _make_httpx_response(response_content)
        mock_client.post = AsyncMock(return_value=mock_response)
        service._client = mock_client

        await service.evaluate_relevance("topic", papers)

        call_kwargs = mock_client.post.call_args
        headers = call_kwargs.kwargs.get("headers") or call_kwargs[1].get("headers")
        assert headers["Authorization"] == "Bearer test-key"

    @pytest.mark.asyncio
    async def test_calls_correct_endpoint(self, service):
        """The API call should target /chat/completions."""
        papers = [_make_paper()]
        response_content = _make_llm_response_json(papers)

        mock_client = AsyncMock()
        mock_response = _make_httpx_response(response_content)
        mock_client.post = AsyncMock(return_value=mock_response)
        service._client = mock_client

        await service.evaluate_relevance("topic", papers)

        call_args = mock_client.post.call_args
        url = call_args[0][0] if call_args[0] else call_args.kwargs.get("url", "")
        assert url == "https://api.deepseek.com/chat/completions"


# ===================================================================
# BrainService.generate_summary
# ===================================================================

class TestGenerateSummary:
    """Requirements 11.1, 11.3 — generate ≤50 char Chinese summary."""

    @pytest.fixture()
    def service(self) -> BrainService:
        return BrainService(api_key="test-key")

    @pytest.mark.asyncio
    async def test_success_returns_summary(self, service):
        """Successful LLM call returns the summary text."""
        service._call_chat_completions = AsyncMock(
            return_value="本文提出了一种新的交互设计方法"
        )
        result = await service.generate_summary("This paper proposes a new interaction design method.")
        assert result == "本文提出了一种新的交互设计方法"

    @pytest.mark.asyncio
    async def test_strips_whitespace(self, service):
        """Leading/trailing whitespace should be stripped from the summary."""
        service._call_chat_completions = AsyncMock(
            return_value="  本文研究了LLM在设计中的应用  \n"
        )
        result = await service.generate_summary("Some abstract text.")
        assert result == "本文研究了LLM在设计中的应用"

    @pytest.mark.asyncio
    async def test_failure_returns_empty_string(self, service):
        """When LLM call fails, return empty string (Requirement 11.3)."""
        service._call_chat_completions = AsyncMock(
            side_effect=Exception("API connection error")
        )
        result = await service.generate_summary("Some abstract text.")
        assert result == ""

    @pytest.mark.asyncio
    async def test_http_error_returns_empty_string(self, service):
        """HTTP errors should be caught and return empty string."""
        service._call_chat_completions = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "Server Error",
                request=httpx.Request("POST", "https://api.deepseek.com/chat/completions"),
                response=httpx.Response(500),
            )
        )
        result = await service.generate_summary("Abstract text.")
        assert result == ""

    @pytest.mark.asyncio
    async def test_prompt_includes_abstract(self, service):
        """The prompt sent to LLM should include the abstract text."""
        captured_prompt = None

        async def capture_prompt(prompt: str) -> str:
            nonlocal captured_prompt
            captured_prompt = prompt
            return "摘要内容"

        service._call_chat_completions = capture_prompt
        await service.generate_summary("Deep learning for HCI applications")
        assert captured_prompt is not None
        assert "Deep learning for HCI applications" in captured_prompt

    @pytest.mark.asyncio
    async def test_prompt_requests_50_char_limit(self, service):
        """The prompt should mention the 50-character limit."""
        captured_prompt = None

        async def capture_prompt(prompt: str) -> str:
            nonlocal captured_prompt
            captured_prompt = prompt
            return "摘要"

        service._call_chat_completions = capture_prompt
        await service.generate_summary("Some abstract")
        assert captured_prompt is not None
        assert "50" in captured_prompt

    @pytest.mark.asyncio
    async def test_empty_abstract_handled(self, service):
        """An empty abstract should still produce a valid call."""
        service._call_chat_completions = AsyncMock(return_value="无内容")
        result = await service.generate_summary("")
        assert isinstance(result, str)


# ===================================================================
# BrainService.expand_keywords
# ===================================================================

class TestExpandKeywords:
    """Requirements 11.2, 11.4 — generate 5-10 search keywords."""

    @pytest.fixture()
    def service(self) -> BrainService:
        return BrainService(api_key="test-key")

    @pytest.mark.asyncio
    async def test_success_returns_keyword_list(self, service):
        """Successful LLM call returns a list of keyword strings."""
        keywords_json = json.dumps(["HCI", "LLM", "交互设计", "用户研究", "可用性"])
        service._call_chat_completions = AsyncMock(return_value=keywords_json)
        result = await service.expand_keywords("人机交互中的大语言模型应用")
        assert result == ["HCI", "LLM", "交互设计", "用户研究", "可用性"]

    @pytest.mark.asyncio
    async def test_failure_returns_empty_list(self, service):
        """When LLM call fails, return empty list."""
        service._call_chat_completions = AsyncMock(
            side_effect=Exception("API error")
        )
        result = await service.expand_keywords("some topic")
        assert result == []

    @pytest.mark.asyncio
    async def test_handles_markdown_code_block(self, service):
        """Keywords wrapped in markdown code blocks should be parsed correctly."""
        inner = json.dumps(["keyword1", "keyword2", "keyword3", "keyword4", "keyword5"])
        content = f"```json\n{inner}\n```"
        service._call_chat_completions = AsyncMock(return_value=content)
        result = await service.expand_keywords("topic")
        assert result == ["keyword1", "keyword2", "keyword3", "keyword4", "keyword5"]

    @pytest.mark.asyncio
    async def test_handles_markdown_code_block_no_language(self, service):
        """Markdown code block without language tag should also work."""
        inner = json.dumps(["kw1", "kw2", "kw3", "kw4", "kw5"])
        content = f"```\n{inner}\n```"
        service._call_chat_completions = AsyncMock(return_value=content)
        result = await service.expand_keywords("topic")
        assert result == ["kw1", "kw2", "kw3", "kw4", "kw5"]

    @pytest.mark.asyncio
    async def test_non_list_response_returns_empty(self, service):
        """If LLM returns a JSON object instead of array, return empty list."""
        service._call_chat_completions = AsyncMock(
            return_value='{"keywords": ["a", "b"]}'
        )
        result = await service.expand_keywords("topic")
        assert result == []

    @pytest.mark.asyncio
    async def test_invalid_json_returns_empty(self, service):
        """If LLM returns non-JSON text, return empty list."""
        service._call_chat_completions = AsyncMock(
            return_value="Here are some keywords: HCI, LLM, design"
        )
        result = await service.expand_keywords("topic")
        assert result == []

    @pytest.mark.asyncio
    async def test_prompt_includes_research_topic(self, service):
        """The prompt should include the research topic."""
        captured_prompt = None

        async def capture_prompt(prompt: str) -> str:
            nonlocal captured_prompt
            captured_prompt = prompt
            return '["kw1", "kw2", "kw3", "kw4", "kw5"]'

        service._call_chat_completions = capture_prompt
        await service.expand_keywords("深度学习在医学影像中的应用")
        assert captured_prompt is not None
        assert "深度学习在医学影像中的应用" in captured_prompt

    @pytest.mark.asyncio
    async def test_filters_empty_strings(self, service):
        """Empty strings in the keyword list should be filtered out."""
        service._call_chat_completions = AsyncMock(
            return_value='["kw1", "", "kw2", "", "kw3"]'
        )
        result = await service.expand_keywords("topic")
        assert result == ["kw1", "kw2", "kw3"]


# ===================================================================
# BrainService.cluster_papers
# ===================================================================

class TestClusterPapers:
    """Requirements 12.1, 12.2, 12.3, 12.4 — topic clustering."""

    @pytest.fixture()
    def service(self) -> BrainService:
        return BrainService(api_key="test-key")

    @pytest.mark.asyncio
    async def test_success_returns_cluster_dict(self, service):
        """Successful clustering returns a dict of label -> DOI list."""
        papers = _make_papers(4)
        response = json.dumps({
            "clusters": [
                {"label": "方法类", "dois": [papers[0].doi, papers[1].doi]},
                {"label": "用户研究类", "dois": [papers[2].doi, papers[3].doi]},
            ]
        })
        service._call_chat_completions = AsyncMock(return_value=response)
        result = await service.cluster_papers(papers)
        assert "方法类" in result
        assert "用户研究类" in result
        assert result["方法类"] == [papers[0].doi, papers[1].doi]
        assert result["用户研究类"] == [papers[2].doi, papers[3].doi]

    @pytest.mark.asyncio
    async def test_failure_returns_default_label(self, service):
        """When LLM call fails, all papers get '未分类' label (Requirement 12.4)."""
        papers = _make_papers(3)
        service._call_chat_completions = AsyncMock(
            side_effect=Exception("API error")
        )
        result = await service.cluster_papers(papers)
        assert "未分类" in result
        assert set(result["未分类"]) == {p.doi for p in papers}

    @pytest.mark.asyncio
    async def test_empty_papers_returns_empty_dict(self, service):
        """Empty paper list returns empty dict."""
        result = await service.cluster_papers([])
        assert result == {}

    @pytest.mark.asyncio
    async def test_invalid_json_returns_default(self, service):
        """Non-JSON response returns default '未分类' grouping."""
        papers = _make_papers(2)
        service._call_chat_completions = AsyncMock(
            return_value="I cannot cluster these papers."
        )
        result = await service.cluster_papers(papers)
        assert "未分类" in result
        assert set(result["未分类"]) == {p.doi for p in papers}

    @pytest.mark.asyncio
    async def test_missing_clusters_key_returns_default(self, service):
        """JSON without 'clusters' key returns default grouping."""
        papers = _make_papers(2)
        service._call_chat_completions = AsyncMock(
            return_value='{"groups": [{"label": "A", "dois": ["10.1145/0000"]}]}'
        )
        result = await service.cluster_papers(papers)
        assert "未分类" in result

    @pytest.mark.asyncio
    async def test_handles_markdown_code_block(self, service):
        """Clustering response wrapped in markdown code blocks should be parsed."""
        papers = _make_papers(2)
        inner = json.dumps({
            "clusters": [
                {"label": "系统工具类", "dois": [papers[0].doi, papers[1].doi]},
            ]
        })
        content = f"```json\n{inner}\n```"
        service._call_chat_completions = AsyncMock(return_value=content)
        result = await service.cluster_papers(papers)
        assert "系统工具类" in result
        assert result["系统工具类"] == [papers[0].doi, papers[1].doi]

    @pytest.mark.asyncio
    async def test_prompt_includes_paper_titles_and_dois(self, service):
        """The prompt should include paper titles and DOIs."""
        papers = _make_papers(2)
        captured_prompt = None

        async def capture_prompt(prompt: str) -> str:
            nonlocal captured_prompt
            captured_prompt = prompt
            return json.dumps({
                "clusters": [
                    {"label": "测试", "dois": [p.doi for p in papers]}
                ]
            })

        service._call_chat_completions = capture_prompt
        await service.cluster_papers(papers)
        assert captured_prompt is not None
        for paper in papers:
            assert paper.title in captured_prompt
            assert paper.doi in captured_prompt

    @pytest.mark.asyncio
    async def test_empty_clusters_list_returns_default(self, service):
        """If clusters list is empty, return default grouping."""
        papers = _make_papers(2)
        service._call_chat_completions = AsyncMock(
            return_value='{"clusters": []}'
        )
        result = await service.cluster_papers(papers)
        assert "未分类" in result
        assert set(result["未分类"]) == {p.doi for p in papers}

    @pytest.mark.asyncio
    async def test_non_dict_cluster_items_skipped(self, service):
        """Non-dict items in clusters array should be skipped."""
        papers = _make_papers(2)
        response = json.dumps({
            "clusters": [
                "not a dict",
                {"label": "方法类", "dois": [papers[0].doi, papers[1].doi]},
            ]
        })
        service._call_chat_completions = AsyncMock(return_value=response)
        result = await service.cluster_papers(papers)
        assert "方法类" in result

    @pytest.mark.asyncio
    async def test_http_error_returns_default(self, service):
        """HTTP errors should be caught and return default grouping."""
        papers = _make_papers(2)
        service._call_chat_completions = AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "Server Error",
                request=httpx.Request("POST", "https://api.deepseek.com/chat/completions"),
                response=httpx.Response(500),
            )
        )
        result = await service.cluster_papers(papers)
        assert "未分类" in result
        assert set(result["未分类"]) == {p.doi for p in papers}
