"""Compare a Claude model's recaps against the ones already stored.

Runs the same chained recap that ingest does, over the first --limit chunks of
a book, with the given model, and writes the result beside the stored recaps
(Gemini's, for the existing library). Reads the database, never writes it, so
it is safe on a book that already has recaps.

    docker exec dailylitbits python tools/recap_trial.py claude-haiku-5-5 --out /data/trial-haiku.md
"""

import argparse
import os
import sys
import time

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import ai  # noqa: E402
import db  # noqa: E402

# $ per million tokens (input, output), Claude API list prices 2026-12.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-opus-5-6": (4.00, 20.00),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("model")
    parser.add_argument("--book", default="pg11")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--out", required=True, help="Markdown file to write")
    args = parser.parse_args()

    conn = db.connect()
    rows = conn.execute(
        "SELECT sequence, content, recap FROM chunks WHERE book_id = ? "
        "ORDER BY sequence LIMIT ?", (args.book, args.limit)).fetchall()

    previous = None
    tokens_in = tokens_out = failed = 0
    started = time.time()
    lines = [f"# Recap trial: {args.model} on {args.book}, {len(rows)} chunks", ""]
    results = []
    for row in rows:
        recap = ai.generate_recap(row["content"], previous_recap=previous,
                                  model=args.model)
        usage = ai.last_usage
        ai.last_usage = {}
        tokens_in += usage.get("input_tokens", 0)
        tokens_out += usage.get("output_tokens", 0)
        if recap:
            previous = recap
        else:
            failed += 1
        results.append((row["sequence"], row["recap"], recap, usage))
        print(f"   chunk {row['sequence']}: "
              f"{usage.get('input_tokens', '?')} in / {usage.get('output_tokens', '?')} out")

    elapsed = time.time() - started
    calls = len(rows)
    price_in, price_out = PRICES.get(args.model, (0, 0))
    cost = tokens_in / 1e6 * price_in + tokens_out / 1e6 * price_out
    summary = (f"{calls} calls, {failed} without a recap, {elapsed:.0f}s "
               f"({elapsed / max(calls, 1):.2f}s per call). "
               f"Tokens: {tokens_in / max(calls, 1):.0f} in / "
               f"{tokens_out / max(calls, 1):.0f} out per call "
               f"(output includes thinking). Cost: ${cost:.4f}, "
               f"${cost / max(calls, 1):.6f} per call.")
    lines += [f"**{summary}**", ""]
    for seq, stored, new, usage in results:
        lines += [f"## Chunk {seq}", "",
                  f"**Stored:** {stored or '_none_'}", "",
                  f"**{args.model}** ({usage.get('output_tokens', '?')} out): "
                  f"{new or '_none_'}", ""]
    with open(args.out, "w") as f:
        f.write("\n".join(lines))
    print(summary)
    print(f"Written to {args.out}")


if __name__ == "__main__":
    main()
