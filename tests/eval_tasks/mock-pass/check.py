import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "evals"))
from checklib import need, ok, read  # noqa: E402

need(read("answer.txt").strip() == "42", "answer.txt should contain 42")
ok()
