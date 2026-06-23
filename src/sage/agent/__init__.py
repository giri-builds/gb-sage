"""Daily newsletter ingestion agent.

Pipeline: Gmail fetch → secrets scan → HTML extract → LLM classify →
Qdrant dedup → write to pending/<YYYY-MM-DD>/<kb>/. Never writes to the
real KB repos — that's a manual review/merge step.
"""
