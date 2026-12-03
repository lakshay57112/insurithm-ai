"""PostToolUse hook for Edit, Write and MultiEdit. Fast checks on the one file that changed.

Exit 2 shows the problem to Claude so it fixes it straight away. Heavier checks (the full
test suite) run at commit and PR time, not here.
- .py files must still compile.
- Web page files must not use HTML-injection APIs or inline handlers (the CSP blocks them).
"""
import json
import py_compile
import re
import sys
from pathlib import Path

BANNED_WEB = re.compile(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|\son[a-z]+=\"")


def main() -> None:
    event = json.load(sys.stdin)
    path = Path((event.get("tool_input") or {}).get("file_path") or "")
    if not path.is_file():
        sys.exit(0)
    if path.suffix == ".py":
        try:
            py_compile.compile(str(path), doraise=True, cfile=None)
        except py_compile.PyCompileError as err:
            print(f"{path.name} no longer compiles: {err.msg}", file=sys.stderr)
            sys.exit(2)
    if "web" in path.parts and path.suffix in (".js", ".html"):
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if BANNED_WEB.search(line):
                print(f"{path.name} line {n} uses an HTML-injection API or an inline handler, which the "
                      "page's Content-Security-Policy and tests/test_web.py forbid. Build elements with text nodes.", file=sys.stderr)
                sys.exit(2)
    sys.exit(0)


if __name__ == "__main__":
    main()
