"""Ask one question about ready uploads."""

from __future__ import annotations

import argparse
import sys

from copilot.db import open_pool
from copilot.ingestion.parse import DocumentReadError
from copilot.llm.client import GeminiClient
from copilot.retrieval.search import format_result, search_documents


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search ready uploads and name the file and page.")
    parser.add_argument("query", help="The question to ask of the ready uploads.")
    parser.add_argument("--document", help="Limit the question to one upload id.")
    args = parser.parse_args(argv)

    from copilot.config import get_settings

    settings = get_settings()
    document_ids = [args.document] if args.document else None
    client = GeminiClient(settings)
    pool = open_pool(settings.database_url)
    try:
        with pool.connection() as conn:
            result = search_documents(
                conn,
                client,
                args.query,
                document_ids=document_ids,
                user_id=settings.demo_user_id,
                top_k_vector=settings.retrieval_top_k_vector,
                top_k_fts=settings.retrieval_top_k_fts,
                final_k=settings.retrieval_final_k,
                rrf_k=settings.retrieval_rrf_k,
                min_similarity=settings.retrieval_min_similarity,
                dim=settings.embedding_dim,
            )
    except (ValueError, DocumentReadError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    finally:
        pool.close()
    print(format_result(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
