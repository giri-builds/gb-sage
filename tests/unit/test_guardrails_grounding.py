from sage.guardrails import grounding


def test_blocks_when_no_citations_with_context():
    answer = "RAG combines retrieval with generation. It reduces hallucinations."
    result = grounding.check(answer, retrieved_paths=["rag/intro.md"])
    assert result.blocked
    assert result.reason == "missing-citations"


def test_allows_when_no_context_retrieved():
    answer = "I don't have that in the indexed KB yet."
    result = grounding.check(answer, retrieved_paths=[])
    assert not result.blocked
    assert result.reason == "no-context-retrieved"


def test_allows_when_citations_match_retrieved():
    answer = "RAG augments LLM output with retrieved context [Source: rag/intro.md]."
    result = grounding.check(answer, retrieved_paths=["rag/intro.md", "rag/eval.md"])
    assert not result.blocked


def test_blocks_when_all_citations_hallucinated():
    answer = "Look at [Source: fake/path.md] for details."
    result = grounding.check(answer, retrieved_paths=["rag/intro.md"])
    assert result.blocked
    assert result.reason == "hallucinated-citations"


def test_partial_hallucination_warns_not_blocks():
    """If at least one citation is valid, we surface but don't block."""
    answer = "[Source: rag/intro.md] and also [Source: bogus.md]."
    result = grounding.check(answer, retrieved_paths=["rag/intro.md"])
    assert not result.blocked
    assert result.details["invalid"] == ["bogus.md"]


def test_blocks_empty_answer():
    result = grounding.check("", retrieved_paths=["rag/intro.md"])
    assert result.blocked
    assert result.reason == "empty-answer"
