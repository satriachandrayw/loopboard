import pytest

from loopboard_connectors.plainline import MAX, plain_line


def test_plain_line_keeps_a_contract_sentence_unchanged():
    s = "Sunday's Reel is ready and needs your OK by Sunday 19:00."
    assert plain_line(s) == s


def test_plain_line_strips_ids_hashes_links_utc():
    assert plain_line("Merged #236 as b4866d8 (admin override), live 10:35 UTC; smoke:prod PASSED.") == \
        "Merged #236 (admin override), live; smoke:prod PASSED."
    assert plain_line("Opened PR #420 (https://github.com/acme/app/pull/420) from main.") == "Opened PR #420 from main."
    assert plain_line("See [the review page](https://x.test/p/1) for the frames.") == "See the review page for the frames."
    assert plain_line("Worker ctx_ce1fe0793508 is green at head 119512cfe034870727863fb1235f8124a7e02409 now.") == \
        "Worker is green at head now."
    assert plain_line("Deploy done at 03:10 UTC, version 2026.12 kept.") == "Deploy done, version 2026.12 kept."
    assert plain_line("Host gate green at 6195a96 (worker 792 passed); pushed.") == "Host gate green (worker 792 passed); pushed."


def test_plain_line_takes_the_first_paragraph_and_drops_markdown():
    s = "## **Drafts** for _next week_ are __ready__\nand attached.\n\nScripts need your OK by Friday."
    assert plain_line(s) == "Drafts for _next week_ are ready and attached."
    assert plain_line("> - Carousels are queued for Wed and Thu.") == "Carousels are queued for Wed and Thu."


def test_plain_line_first_sentence_cut_to_140():
    assert plain_line("Thu Reel is ready (77.7 s, attached). Hook on frame 0 is new.") == \
        "Thu Reel is ready (77.7 s, attached)."
    assert plain_line("Is it live? Yes.") == "Is it live?"
    assert plain_line("Done! Next is the copy.") == "Done!"
    long = "The four carousels " + "and the reels " * 20 + "are queued."
    out = plain_line(long)
    assert len(out) <= MAX + 1 and out.endswith("…") and not out[:-1].endswith(" ")
    assert long.startswith(out[:-1])


@pytest.mark.parametrize("s", [None, "", "   ", "(https://x.test/a)", "ctx_ab12cd34", "b4866d8", "**  **", 42])
def test_plain_line_empty_is_none(s):
    assert plain_line(s) is None


def test_plain_line_skips_leading_blank_lines():
    assert plain_line("\n\n  Queued for Friday.\n\nMore.") == "Queued for Friday."
