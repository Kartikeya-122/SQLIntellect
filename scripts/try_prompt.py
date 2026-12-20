"""Show what the prompt engine does for a question.

Usage:
  uv run python scripts/try_prompt.py "which team has most breached SLAs?"            # prompt only, no LLM call
  uv run python scripts/try_prompt.py --run "which team has most breached SLAs?"     # also ask the model
"""

import argparse
import time

from sqlintellect.db import readonly_engine
from sqlintellect.llm import make_client
from sqlintellect.prompting import PromptEngine, SQLDraft

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--run", action="store_true", help="call the LLM and print the draft")
    ap.add_argument("--show-prompt", action="store_true", help="print the full prompt")
    args = ap.parse_args()

    engine = PromptEngine(make_client(), readonly_engine())
    t0 = time.perf_counter()
    built = engine.build(args.question)
    print(f"tables chosen   : {built.tables}")
    print(f"tables dropped  : {built.dropped_tables or '-'}")
    print(f"glossary hits   : {built.glossary or '-'}")
    print(f"ambiguity hints : {built.ambiguity_hints or '-'}")
    print(f"examples        : {built.examples}")
    print(f"~prompt tokens  : {built.tokens}   (built in {time.perf_counter() - t0:.1f}s)")
    if args.show_prompt:
        print("\n" + built.system + "\n\n" + built.user)
    if args.run:
        t1 = time.perf_counter()
        draft = engine.llm.generate_structured(built.user, SQLDraft, system=built.system)
        print(f"\nLLM answered in {time.perf_counter() - t1:.1f}s")
        print(draft.model_dump_json(indent=2))
