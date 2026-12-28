"""tools/trim_license.py: cutting stored license text off books in place."""
import os
import sys

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "tools"))

import trim_license  # noqa: E402

MARKER = "*** END OF THE PROJECT GUTENBERG EBOOK TEST BOOK ***"


def _add_license(conn, book_id):
    """Turn chunk 8 into story + marker, and 9-10 into license, as ingest did."""
    conn.execute("UPDATE chunks SET content = ? WHERE book_id = ? AND sequence = 8",
                 ("The last of the story.\n\nTHE END\n\n" + MARKER + "\n\nUpdated editions",
                  book_id))
    conn.execute("UPDATE chunks SET content = 'Section 1. Project Gutenberg license.' "
                 "WHERE book_id = ? AND sequence > 8", (book_id,))


def test_report_mode_writes_nothing(conn, book):
    _add_license(conn, book)
    before = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    result = trim_license.trim_book(conn, book, apply=False)
    assert result["last_seq"] == 8 and result["dropped"] == 2
    assert conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == before


def test_apply_cuts_at_the_marker_and_keeps_recaps(conn, book):
    _add_license(conn, book)
    recaps_before = conn.execute(
        "SELECT sequence, recap FROM chunks WHERE book_id = ? AND sequence <= 8",
        (book,)).fetchall()

    trim_license.trim_book(conn, book, apply=True)

    rows = conn.execute("SELECT sequence, content, word_count, recap FROM chunks "
                        "WHERE book_id = ? ORDER BY sequence", (book,)).fetchall()
    assert [r["sequence"] for r in rows] == list(range(1, 9))
    assert rows[-1]["content"] == "The last of the story.\n\nTHE END"
    assert rows[-1]["word_count"] == 7
    assert not any("gutenberg" in r["content"].lower() for r in rows)
    assert [(r["sequence"], r["recap"]) for r in rows] == [tuple(r) for r in recaps_before]

    b = conn.execute("SELECT total_chunks, total_words FROM books WHERE id = ?",
                     (book,)).fetchone()
    assert b["total_chunks"] == 8
    assert b["total_words"] == sum(r["word_count"] for r in rows)


def test_marker_alone_in_a_chunk_drops_that_chunk(conn, book):
    conn.execute("UPDATE chunks SET content = ? WHERE book_id = ? AND sequence = 9",
                 (MARKER, book))
    result = trim_license.trim_book(conn, book, apply=True)
    assert result["last_seq"] == 8
    assert conn.execute("SELECT MAX(sequence) FROM chunks WHERE book_id = ?",
                        (book,)).fetchone()[0] == 8


def test_running_again_changes_nothing(conn, book):
    _add_license(conn, book)
    trim_license.trim_book(conn, book, apply=True)
    assert trim_license.trim_book(conn, book, apply=True) is None


def test_clean_book_is_left_alone(conn, book):
    assert trim_license.trim_book(conn, book, apply=True) is None
    assert conn.execute("SELECT COUNT(*) FROM chunks WHERE book_id = ?",
                        (book,)).fetchone()[0] == 10
