"""The web's wait label (web/src/waitLabel.ts) and the Worker's stalled rule (loopboard/waits.py) share one grace:
a booked check this long past reads overdue on both (GitHub issue #7)."""
import re
from pathlib import Path

from loopboard.waits import WAKE_GRACE_SECONDS


def test_web_and_worker_share_the_grace():
    ts = (Path(__file__).resolve().parents[2] / "web" / "src" / "waitLabel.ts").read_text()
    m = re.search(r"export const WAKE_GRACE_SECONDS = (\d+(?: \* \d+)*)", ts)
    assert m, "web/src/waitLabel.ts must export WAKE_GRACE_SECONDS"
    assert eval(m.group(1)) == WAKE_GRACE_SECONDS  # noqa: S307 - digits and * only
