"""Run the test files side by side, each in its own process.

python tests/run_parallel.py                  every test
python tests/run_parallel.py test_support     only the named files

A process per file also keeps windows left open by one file from slowing down or disturbing the next.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The longest files start first, so that none of them is left running alone at the end.
SLOW = ("test_support", "test_mod_updates", "test_performance_page", "test_mod_browser", "test_preset_explanations")
# Starts a program named Fallout76.exe, which every other test would take for the running game.
ALONE = ("test_game_guard",)


def run_file(name: str) -> tuple[str, int, float, str]:
    started = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", f"{name}.py", "-v"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="backslashreplace",
    )
    return name, done.returncode, time.monotonic() - started, done.stdout


def main(names: list[str]) -> int:
    found = {path.stem for path in (ROOT / "tests").glob("test_*.py")}
    unknown = sorted(set(names) - found)
    if unknown:
        print("No such test file:", ", ".join(unknown))
        return 2
    names = sorted(set(names) or found, key=lambda name: (SLOW.index(name) if name in SLOW else len(SLOW), name))

    failed, total, started = [], 0, time.monotonic()
    for group, workers in ((ALONE, 1), (found - set(ALONE), os.cpu_count() or 2)):
        with ThreadPoolExecutor(workers) as pool:
            for job in as_completed([pool.submit(run_file, name) for name in names if name in group]):
                name, code, seconds, output = job.result()
                ran = re.search(r"^Ran (\d+) tests?", output, re.MULTILINE)
                total += int(ran[1]) if ran else 0
                print(f"\n===== {name}: {'ok' if code == 0 else 'FAILED'} in {seconds:.0f} s =====\n{output}", flush=True)
                if code != 0:
                    failed.append(name)

    print(f"\n{total} tests from {len(names)} files in {time.monotonic() - started:.0f} s")
    if failed:
        print("FAILED:", ", ".join(sorted(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
