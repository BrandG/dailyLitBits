"""Cut Project Gutenberg's end matter off books already in the library.

Until the fix in ingest.find_end_marker(), clean_text() looked for the end
marker only in the last 300 lines of a download. The license after the marker
runs to ~350 lines, so the marker was never found and every book was stored
with ~2,900 words of license appended, which got mailed to whoever read that
far.

Re-ingesting would fix the text but cost every recap: replacing a book cascades
its chunks away, and recaps live on the chunks. This trims in place instead.
Chunks before the marker are untouched, recaps included, and so is everyone's
place. The chunk holding the marker is cut at it, and everything after goes.

Reports by default; writes only with --apply. Safe to run again: a book with no
marker left is reported as clean and not touched.

    docker exec dailylitbits python tools/trim_license.py
    docker exec dailylitbits python tools/trim_license.py --apply
"""

import argparse
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import db  # noqa: E402
from ingest import find_end_marker  # noqa: E402


def plan_trim(chunks):
    """Given [(sequence, content)] in order, return (cut_seq, new_content,
    drop_seqs), or None when the book has no end marker.

    The marker is found on the book's text as a whole, with the same function
    ingest uses, so the loose 'End of Project Gutenberg's X' line a few lines
    above the strict marker is honoured even when it falls in an earlier chunk.
    """
    owners = []
    lines = []
    for seq, content in chunks:
        chunk_lines = content.splitlines()
        owners.extend((seq, j) for j in range(len(chunk_lines)))
        lines.extend(chunk_lines)

    end = find_end_marker(lines)
    if end is None:
        return None

    cut_seq, offset = owners[end]
    content = dict(chunks)[cut_seq]
    new_content = "\n".join(content.splitlines()[:offset]).strip()
    drop = [seq for seq, _ in chunks if seq > cut_seq]
    if not new_content:
        drop.insert(0, cut_seq)
    return cut_seq, new_content, drop


def trim_book(conn, book_id, apply=False):
    chunks = [(r["sequence"], r["content"]) for r in conn.execute(
        "SELECT sequence, content FROM chunks WHERE book_id = ? ORDER BY sequence",
        (book_id,))]
    plan = plan_trim(chunks)
    if plan is None:
        return None
    cut_seq, new_content, drop = plan

    removed_words = sum(len(c.split()) for s, c in chunks if s in drop)
    if cut_seq not in drop:
        removed_words += len(dict(chunks)[cut_seq].split()) - len(new_content.split())

    if apply:
        with db.transaction(conn):
            if cut_seq not in drop:
                conn.execute(
                    "UPDATE chunks SET content = ?, word_count = ? "
                    "WHERE book_id = ? AND sequence = ?",
                    (new_content, len(new_content.split()), book_id, cut_seq))
            conn.executemany(
                "DELETE FROM chunks WHERE book_id = ? AND sequence = ?",
                [(book_id, s) for s in drop])
            conn.execute(
                """UPDATE books SET
                       total_chunks = (SELECT COUNT(*) FROM chunks WHERE book_id = ?),
                       total_words  = (SELECT COALESCE(SUM(word_count), 0)
                                       FROM chunks WHERE book_id = ?)
                   WHERE id = ?""",
                (book_id, book_id, book_id))

    last_seq = max((s for s, _ in chunks if s not in drop), default=0)
    return {"last_seq": last_seq, "dropped": len(drop),
            "removed_words": removed_words}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true",
                        help="Write the changes. Without it, only report.")
    parser.add_argument("--book", help="One book id, e.g. pg11")
    args = parser.parse_args()

    conn = db.connect()
    ids = ([args.book] if args.book else
           [r["id"] for r in conn.execute("SELECT id FROM books ORDER BY id")])

    trimmed = clean = 0
    words = chunks = 0
    for book_id in ids:
        result = trim_book(conn, book_id, apply=args.apply)
        if result is None:
            clean += 1
            continue
        trimmed += 1
        words += result["removed_words"]
        chunks += result["dropped"]
        print(f"  {book_id:<9} -{result['dropped']:>2} chunks "
              f"-{result['removed_words']:>5} words, now ends at {result['last_seq']}")

        # Readers already past the new end get the finished-book email on
        # their next dispatch, which finds no chunks left to send.
        for sub in conn.execute(
                "SELECT id, status, current_sequence FROM subscriptions "
                "WHERE book_id = ? AND status IN ('active', 'paused', 'queued') "
                "AND current_sequence > ?", (book_id, result["last_seq"])):
            print(f"            subscription {sub['id']} ({sub['status']}) is at "
                  f"{sub['current_sequence']}: next dispatch finishes the book")

    verb = "Trimmed" if args.apply else "Would trim"
    print(f"{verb} {trimmed} books ({chunks} chunks, {words} words); "
          f"{clean} already clean.")
    if trimmed and not args.apply:
        print("Nothing written. Re-run with --apply.")


if __name__ == "__main__":
    main()
