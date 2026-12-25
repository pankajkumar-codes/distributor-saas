"""app.zip carries Python's compiled files (#788): without them every new Lambda instance compiled the whole app again
before its first answer. The `lambda-zips` CI job runs the script itself, which stops if they are missing."""

from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[2] / "scripts" / "build_lambda.sh").read_text(encoding="utf-8")


def test_compiled_files_are_made_after_the_old_ones_are_removed_and_before_the_zip():
    removed = SCRIPT.index("-name '__pycache__' -prune")
    compiled = SCRIPT.index("python3 -m compileall")
    assert removed < compiled < SCRIPT.index("shutil.make_archive")


def test_python_uses_them_whatever_file_times_the_zip_carries():
    assert "--invalidation-mode unchecked-hash" in SCRIPT


def test_the_build_stops_without_python_312_compiled_files():
    assert "__pycache__/*.cpython-312.pyc" in SCRIPT
