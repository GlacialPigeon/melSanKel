#!/usr/bin/env python3
"""Exercise the actual installer test command in a small, isolated fixture."""
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def fixture(directory: Path) -> Path:
    (directory / "src").mkdir()
    (directory / "scripts").mkdir()
    (directory / "dev/tests").mkdir(parents=True)
    shutil.copyfile(ROOT / "install.sh", directory / "install.sh")
    # The test branch uses no terminal helpers unless prerequisites fail.
    (directory / "scripts" / "terminal.sh").write_text("#!/usr/bin/env bash\n")
    (directory / "dev/tests" / "test_01.py").write_text("print('first fixture passed')\n")
    (directory / "dev/tests" / "test_02.py").write_text("print('second fixture passed')\n")
    (directory / "dev/tests" / "test_03.py").write_text("print('third fixture passed')\n")
    return directory


def run(directory: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(directory / "install.sh"), "test"],
        capture_output=True, text=True, timeout=60,
    )


def footer(passed: int, failed: str, overall: str) -> str:
    return ("\nTEST SUMMARY\n────────────\n\n"
            "  Python syntax    PASS\n"
            "  Shell syntax     PASS\n"
            f"  Test scripts     {passed}/3 PASS\n"
            f"  Failed           {failed}\n\n"
            f"  Overall result   {overall}\n")


with tempfile.TemporaryDirectory(prefix="melsankel-test-summary-") as temp:
    directory = fixture(Path(temp))
    successful = run(directory)
    assert successful.returncode == 0, successful.stderr
    assert successful.stdout.endswith(footer(3, "0", "PASS")), successful.stdout
    for marker in ("first fixture passed", "second fixture passed",
                   "third fixture passed"):
        assert marker in successful.stdout, marker
    assert successful.stdout.count("TEST SUMMARY") == 1

    (directory / "dev/tests" / "test_02.py").write_text(
        "print('second fixture failed')\nraise SystemExit(7)\n")
    failed = run(directory)
    assert failed.returncode == 7, (failed.returncode, failed.stderr)
    assert failed.stdout.endswith(footer(1, "dev/tests/test_02.py", "FAIL")), failed.stdout
    assert "first fixture passed" in failed.stdout
    assert "second fixture failed" in failed.stdout
    assert "third fixture passed" not in failed.stdout
    assert failed.stdout.count("TEST SUMMARY") == 1

    (directory / "dev/tests" / "test_01.py").write_text("raise SystemExit(3)\n")
    first_failed = run(directory)
    assert first_failed.returncode == 3
    assert first_failed.stdout.endswith(
        footer(0, "dev/tests/test_01.py", "FAIL")), first_failed.stdout
    assert "second fixture failed" not in first_failed.stdout

print("TEST SUMMARY CHECK OK: exact success/failure output, counts and early stop")
