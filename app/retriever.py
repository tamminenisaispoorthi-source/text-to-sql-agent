"""Schema retrieval: pick the tables relevant to a question.

Sending only relevant tables keeps prompts small (cost, latency) and reduces
the chance the model joins the wrong table. Retrieval alone is not enough for
SQL, though: "revenue by category" matches order_items and categories, but the
join needs products in between. So after scoring, we add the tables on the
shortest foreign-key path between every pair of selected tables.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter, deque
from pathlib import Path
from typing import Protocol

import yaml

from app.schema_catalog import SchemaCatalog, TableInfo

logger = logging.getLogger("app.retriever")

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an the of in on for to by and or with what which who how many much is are was were "
    "do does did each per all any show list give me top our their from at as be this that "
    "than have has most least".split()
)


DATA_DIR = Path(__file__).parent / "data"


def load_glossary(path: Path = DATA_DIR / "glossary.yaml") -> dict[str, list[str]]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def tokenize(text: str) -> list[str]:
    tokens = []
    for tok in _TOKEN_RE.findall(text.lower()):
        if tok in _STOPWORDS:
            continue
        # Crude plural stemming: "orders" -> "order", "categories" -> "category".
        if tok.endswith("ies") and len(tok) > 4:
            tok = tok[:-3] + "y"
        elif tok.endswith("s") and not tok.endswith("ss") and len(tok) > 3:
            tok = tok[:-1]
        tokens.append(tok)
    return tokens


class SchemaRetriever(Protocol):
    def retrieve(self, question: str) -> list[TableInfo]: ...


class _BaseRetriever:
    # Keep tables scoring at least this fraction of the best table's score.
    # Without it, weak incidental matches drag in long join paths.
    RELATIVE_CUTOFF = 0.25

    def __init__(self, catalog: SchemaCatalog, top_k: int = 4):
        self.catalog = catalog
        self.top_k = top_k

    def _finalize(self, question: str, ranked: list[tuple[str, float]]) -> list[TableInfo]:
        best = ranked[0][1] if ranked else 0.0
        selected = [
            name for name, score in ranked[: self.top_k] if score > 0 and score >= best * self.RELATIVE_CUTOFF
        ]
        if not selected:
            # Nothing matched: small schemas are cheap to send whole.
            logger.info("retrieval_fallback_all_tables")
            return self.catalog.all()
        expanded = expand_join_paths(self.catalog, selected)
        logger.info(
            "schema_retrieved",
            extra={"tables": selected, "join_path_tables": [t for t in expanded if t not in selected]},
        )
        return self.catalog.get(expanded)


class LexicalSchemaRetriever(_BaseRetriever):
    """BM25 over table documents (name, comments, columns, categorical values).

    No embedding API calls, deterministic, and fast to unit test. Matching on
    column comments handles a lot of vocabulary ("buyers" is in the customers
    table comment).
    """

    def __init__(
        self,
        catalog: SchemaCatalog,
        top_k: int = 4,
        glossary: dict[str, list[str]] | None = None,
        k1: float = 1.2,
        b: float = 0.75,
    ):
        super().__init__(catalog, top_k)
        self.k1, self.b = k1, b
        # Business term -> schema terms, e.g. "spend" -> ["order_items"].
        self.glossary = {
            stem: tokenize(" ".join(t.replace("_", " ") for t in terms))
            for term, terms in (glossary or {}).items()
            for stem in tokenize(term)
        }
        self.docs = {t.name: Counter(tokenize(t.to_document())) for t in catalog.all()}
        # The table name itself is the strongest signal; count it extra.
        for name, counts in self.docs.items():
            for tok in tokenize(name.replace("_", " ")):
                counts[tok] += 3
        self.avg_len = sum(sum(c.values()) for c in self.docs.values()) / max(len(self.docs), 1)
        n = len(self.docs)
        df = Counter(tok for counts in self.docs.values() for tok in counts)
        self.idf = {tok: math.log(1 + (n - f + 0.5) / (f + 0.5)) for tok, f in df.items()}

    def score(self, question: str) -> list[tuple[str, float]]:
        q_tokens = set(tokenize(question))
        for tok in list(q_tokens):
            q_tokens.update(self.glossary.get(tok, []))
        scores = []
        for name, counts in self.docs.items():
            length = sum(counts.values())
            s = 0.0
            for tok in q_tokens:
                tf = counts.get(tok, 0)
                if tf:
                    norm = tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * length / self.avg_len))
                    s += self.idf[tok] * norm
            scores.append((name, s))
        return sorted(scores, key=lambda x: x[1], reverse=True)

    def retrieve(self, question: str) -> list[TableInfo]:
        return self._finalize(question, self.score(question))


class FaissSchemaRetriever(_BaseRetriever):
    """Embedding-based retrieval with a FAISS index (optional dependency).

    Better than BM25 on paraphrases ("clients who churned"), at the cost of an
    embedding call per question. Install requirements-faiss.txt to use it.
    """

    def __init__(self, catalog: SchemaCatalog, embeddings, top_k: int = 4):
        super().__init__(catalog, top_k)
        from langchain_community.vectorstores import FAISS

        tables = catalog.all()
        self.store = FAISS.from_texts(
            [t.to_document() for t in tables],
            embeddings,
            metadatas=[{"table": t.name} for t in tables],
        )

    def retrieve(self, question: str) -> list[TableInfo]:
        hits = self.store.similarity_search_with_score(question, k=self.top_k)
        hits.sort(key=lambda h: h[1])
        # FAISS returns L2 distance (lower is better); convert to a positive score.
        ranked = [(doc.metadata["table"], 1.0 / (1.0 + dist)) for doc, dist in hits]
        return self._finalize(question, ranked)


def expand_join_paths(catalog: SchemaCatalog, selected: list[str]) -> list[str]:
    """Add bridge tables so every selected table is reachable through FK joins."""
    result = list(selected)
    for i, start in enumerate(selected):
        for goal in selected[i + 1 :]:
            for table in _shortest_path(catalog, start, goal):
                if table not in result:
                    result.append(table)
    return result


def _shortest_path(catalog: SchemaCatalog, start: str, goal: str) -> list[str]:
    queue = deque([[start]])
    seen = {start}
    while queue:
        path = queue.popleft()
        if path[-1] == goal:
            return path
        for nxt in sorted(catalog.neighbors(path[-1])):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(path + [nxt])
    return []
