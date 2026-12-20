"""Check the configured LLM provider end to end.  Usage: uv run python scripts/llm_smoke.py"""

import time

from pydantic import BaseModel

from sqlintellect.llm import make_client


class Reply(BaseModel):
    sql: str
    explanation: str


if __name__ == "__main__":
    client = make_client()
    t = time.perf_counter()
    r = client.generate_structured(
        "Table incidents(id, priority int, state text). Write a Postgres query counting open "
        "priority 1 incidents (state = 'in_progress').", Reply, system="You write PostgreSQL.")
    print(f"structured output in {time.perf_counter() - t:.1f}s -> {r.model_dump()}")
    vec = client.embed(["incident", "service request"])
    print(f"embeddings: {len(vec)} vectors of dimension {len(vec[0])}")
