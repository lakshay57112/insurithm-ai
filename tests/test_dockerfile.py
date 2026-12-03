"""The Docker image Render runs (Dockerfile). The image isn't built in the tests, so these read the file."""

import re
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parents[1] / "Dockerfile"


def instructions() -> list[str]:
    """Each instruction on one line, with backslash continuations joined and comments dropped."""
    text = re.sub(r"\\\n\s*", " ", DOCKERFILE.read_text(encoding="utf-8"))
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def test_the_app_user_can_write_its_data_folder():
    """The app runs as a non-root user from /app and keeps its SQLite files in ./insurithm_data.

    WORKDIR makes /app owned by root, so without this the first deploy failed with
    "PermissionError: [Errno 13] Permission denied: 'insurithm_data'" (3 Dec 2026).
    """
    lines = instructions()
    user = next(i for i, line in enumerate(lines) if line.startswith("USER "))
    assert lines[user] == "USER app"
    before = " ".join(lines[:user])
    assert "mkdir -p insurithm_data" in before
    assert re.search(r"chown app:app /app insurithm_data", before)


def test_the_image_runs_as_the_app_user_not_root():
    lines = instructions()
    assert [line for line in lines if line.startswith("USER ")] == ["USER app"]
    assert lines.index("USER app") < next(i for i, line in enumerate(lines) if line.startswith("CMD "))
