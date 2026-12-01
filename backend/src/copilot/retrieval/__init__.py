"""Search uploaded files. Framework-free."""

from copilot.retrieval.rrf import fuse_ranks
from copilot.retrieval.search import (
    FILE_NEVER_MENTIONS,
    LIBRARY_NEVER_MENTIONS,
    NOT_HERE,
    NOT_READY,
    Passage,
    SearchResult,
    availability_message,
    build_fts_sql,
    build_vector_sql,
    decide_search,
    embed_query,
    search_documents,
    should_abstain,
)

__all__ = [
    "FILE_NEVER_MENTIONS",
    "LIBRARY_NEVER_MENTIONS",
    "NOT_HERE",
    "NOT_READY",
    "Passage",
    "SearchResult",
    "availability_message",
    "build_fts_sql",
    "build_vector_sql",
    "decide_search",
    "embed_query",
    "fuse_ranks",
    "search_documents",
    "should_abstain",
]
