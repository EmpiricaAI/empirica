#!/usr/bin/env python3
"""Regenerate the "Verified API surface" section of each docs/reference/api file from source.

Each section lists, per module (``### `path` ``) and class (``#### class `Name` ``), the class's public methods in source
order with their real signatures and the first line of their docstrings. The modules and classes come from the section's
own headers, so a doc chooses what it covers and this script keeps the entries true. It was generated once by hand on
2026-08-01 (4354f80c5) and never again, so signatures drifted (goal 208c6d8e).

    python scripts/gen_api_surface.py          # rewrite the sections in place
    python scripts/gen_api_surface.py --check  # exit 1 and name the files whose section differs from source
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API_DOCS = ROOT / "docs" / "reference" / "api"
HEADING = "## Verified API surface"
INTRO = "Generated from source. Every entry below exists; the signatures are the real ones."
MODULE_RE = re.compile(r"^### `([^`]+\.py)`\s*$", re.M)
CLASS_RE = re.compile(r"^#### class `([A-Za-z_][A-Za-z_0-9]*)`\s*$", re.M)


def _targets(section: str) -> list[tuple[str, list[str]]]:
    """[(module path, [class names])] in the order the section lists them."""
    out: list[tuple[str, list[str]]] = []
    for line in section.splitlines():
        m = MODULE_RE.match(line)
        if m:
            out.append((m.group(1), []))
            continue
        c = CLASS_RE.match(line)
        if c and out:
            out[-1][1].append(c.group(1))
    return out


def _entry(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    sig = f"{fn.name}({ast.unparse(fn.args)})"
    if fn.returns is not None:
        sig += f" -> {ast.unparse(fn.returns)}"
    doc = ast.get_docstring(fn) or ""
    summary = doc.strip().splitlines()[0].strip() if doc.strip() else ""
    return f"- `{sig}`" + (f" — {summary}" if summary else "")


def _class_entries(module: Path, class_name: str) -> list[str]:
    tree = ast.parse(module.read_text())
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return [
                _entry(f)
                for f in node.body
                if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and not f.name.startswith("_")
            ]
    raise LookupError(f"class {class_name} not found in {module.relative_to(ROOT)}")


def render_section(section: str) -> str:
    """The section rebuilt from source, keeping its modules and classes."""
    parts = [HEADING, "", INTRO, "", ""]
    for path, classes in _targets(section):
        module = ROOT / path
        parts += [f"### `{path}`", "", ""]
        for name in classes:
            parts += [f"#### class `{name}`", ""]
            parts += _class_entries(module, name)
            parts += ["", ""]
    return "\n".join(parts).rstrip() + "\n"


def render_doc(text: str) -> str:
    i = text.find(HEADING)
    if i < 0:
        return text
    # The section runs to the end of the file (it is appended last); keep anything after a later top-level heading.
    rest = text[i:]
    m = re.search(r"^## (?!Verified API surface)", rest[len(HEADING) :], re.M)
    end = i + len(HEADING) + m.start() if m else len(text)
    tail = text[end:]
    return text[:i] + render_section(text[i:end]) + (("\n" + tail) if tail else "")


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for doc in sorted(API_DOCS.glob("*.md")):
        text = doc.read_text()
        if HEADING not in text:
            continue
        new = render_doc(text)
        if new != text:
            stale.append(doc.relative_to(ROOT))
            if not check:
                doc.write_text(new)
    if check:
        if stale:
            print("API surface differs from source in: " + ", ".join(map(str, stale)))
            print("Run: python scripts/gen_api_surface.py")
            return 1
        print("API surface sections match source")
        return 0
    print(f"API surface sections regenerated: {len(stale)} changed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
