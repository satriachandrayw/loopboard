"""Cuts a failing case to the fewest changes that still fail in the same way."""

NAMES = ("Oak", "Birch", "Cedar", "Maple", "Willow", "Aspen", "Rowan", "Alder", "Beech", "Elm")  # not alike, or the board files them together
PLAIN = {"text": "Done.", "body": "", "description": "", "links": [], "closed_by": [], "labels": [], "draft": False,
         "count": 1, "gap": 1, "dt": 0, "chunk": 100, "at": 0, "back": 0, "fault": None, "by": "bot"}


def shorten(steps: list[dict], fails, *, most: int = 400) -> list[dict]:
    """`fails(steps)` says whether they still fail. At most `most` tries; every result it returns did fail."""
    left = [most]

    def still(s):
        if left[0] <= 0:
            return False
        left[0] -= 1
        return fails(s)
    before = None
    while steps != before and left[0] > 0:
        before = steps
        size = max(len(steps) // 2, 1)
        while size:
            at = len(steps)
            while at > 0:
                at -= size
                cut = steps[:max(at, 0)] + steps[at + size:]
                if len(cut) < len(steps) and still(cut):
                    steps = cut
            size //= 2
        for n in range(len(steps)):  # then each change as plain as it can be
            for k, v in {"title": NAMES[n % len(NAMES)], **PLAIN}.items():
                if k in steps[n] and steps[n][k] != v:
                    plain = [*steps[:n], {**steps[n], k: v}, *steps[n + 1:]]
                    if still(plain):
                        steps = plain
    return steps
