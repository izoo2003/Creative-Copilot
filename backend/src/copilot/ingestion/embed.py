"""Embed chunk text in batches through the shared Gemini client."""

from __future__ import annotations

from typing import Any

from copilot.ingestion.parse import DocumentReadError
from copilot.llm.client import GeminiClient

TASK_DOCUMENT = "RETRIEVAL_DOCUMENT"
TASK_QUERY = "RETRIEVAL_QUERY"


def embed_texts(
    client: GeminiClient,
    texts: list[str],
    *,
    batch_size: int,
    dim: int,
    task_type: str = TASK_DOCUMENT,
) -> list[list[float]]:
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        result = client.embed(batch, task_type=task_type)
        vectors.extend(read_embeddings(result.value, count=len(batch), dim=dim))
    return vectors


def read_embeddings(response: Any, *, count: int, dim: int) -> list[list[float]]:
    embeddings = getattr(response, "embeddings", None)
    if embeddings is None and isinstance(response, dict):
        embeddings = response.get("embeddings")
    if embeddings is None or len(list(embeddings)) != count:
        raise DocumentReadError("The embedding service returned an unexpected batch.")

    vectors: list[list[float]] = []
    for item in embeddings:
        values = getattr(item, "values", None)
        if values is None and isinstance(item, dict):
            values = item.get("values")
        if values is None:
            raise DocumentReadError("The embedding service returned an unexpected batch.")
        vector = [float(value) for value in values]
        if len(vector) != dim:
            raise DocumentReadError("The embedding service returned a vector of the wrong length.")
        vectors.append(vector)
    return vectors
