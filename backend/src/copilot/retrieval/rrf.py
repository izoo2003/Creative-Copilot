"""Merge two rankings without comparing their raw scores."""

from __future__ import annotations

from collections.abc import Sequence


def fuse_ranks(
    vector_ids: Sequence[str],
    fts_ids: Sequence[str],
    *,
    k: int,
    limit: int,
) -> list[tuple[str, float]]:
    """Reciprocal rank fusion. A chunk in both lists is one hit.

    Rank 1 scores ``1 / (k + 1)``. A repeated id in one list keeps its first rank.
    Ties break by chunk id so the order is stable.
    """
    if k < 1:
        raise ValueError("rrf k must be at least 1")
    if limit < 1:
        raise ValueError("limit must be at least 1")

    scores: dict[str, float] = {}
    for ranked in (vector_ids, fts_ids):
        seen: set[str] = set()
        rank = 0
        for chunk_id in ranked:
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            rank += 1
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)

    ordered = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))
    return [(chunk_id, scores[chunk_id]) for chunk_id in ordered[:limit]]
