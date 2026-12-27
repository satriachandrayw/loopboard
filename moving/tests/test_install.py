"""The installed version of a connector: from a commit, and one step back."""
import os
import shutil
import subprocess
import sys

from .conftest import ROOT


def test_install_and_back(tmp_path):
    repo, to = tmp_path / "repo", tmp_path / "to"
    (repo / "sources" / "wiki" / "connector").mkdir(parents=True)
    shutil.copy(ROOT / "sources" / "install.py", repo / "sources")
    main = repo / "sources" / "wiki" / "connector" / "__main__.py"

    def git(*args):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)

    def install(*args):
        r = subprocess.run([sys.executable, str(repo / "sources" / "install.py"), "wiki", "--to", str(to), *args], capture_output=True, text=True)
        return r.returncode

    def runs():
        return subprocess.run([sys.executable, "-I", str(to / "wiki" / "current")], capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    for n in (1, 2):
        main.write_text(f"print({n})\n")
        git("add", ".")
        git("commit", "-qm", str(n))
        main.write_text("print('not committed')\n")
        assert install() == 0 and runs() == str(n)
        if n == 1:
            assert install("--back") == 1 and runs() == "1"  # there is none before it
    assert install() == 0 and install("--back") == 0 and runs() == "1"
    assert install("--back") == 0 and runs() == "2"
    assert (to / "wiki" / os.readlink(to / "wiki" / "current") / "version").read_text().strip()
