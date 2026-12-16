#!/usr/bin/env python3
"""Regenerate the "Verified API surface" section of each docs/reference/api file from source.

Each section lists, per module (``### `path` ``) and class (``#### class `Name` ``), the class's public methods in source
order with their real signatures and the first line of their docstrings. The modules and classes come from the section's
own headers, so a doc chooses what it covers and this script keeps the entries true. It was generated once by hand on
2026-08-01 (4354f80c5) and never again, so signatures drifted (goal 208c6d8e).

The whole section is generated: anything written inside it by hand is replaced. It starts at a line that is exactly
``## Verified API surface`` and ends at the next ``## `` heading outside a code fence, or at the end of the file.

    python scripts/gen_api_surface.py          # rewrite the sections in place (all rendered before any is written)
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
MODULE_RE = re.compile(r"^### `([^`]+\.py)`\s*$")
CLASS_RE = re.compile(r"^#### class `([A-Za-z_][A-Za-z_0-9]*)`\s*$")
_MARKED_DECORATORS = ("property", "staticmethod", "classmethod")


class SurfaceError(Exception):
    """A section names a module or class that does not exist."""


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


def _code(text: str) -> str:
    """``text`` as an inline code span, with a fence longer than any backtick run inside it."""
    run = max((len(r) for r in re.findall(r"`+", text)), default=0)
    fence = "`" * (run + 1)
    pad = " " if run else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _decorators(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    marks = []
    for d in fn.decorator_list:
        name = ast.unparse(d)
        if name in _MARKED_DECORATORS or name.endswith((".setter", ".deleter")):
            marks.append(f"@{name}")
    return marks


def _entry(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async " if isinstance(fn, ast.AsyncFunctionDef) else ""
    sig = f"{prefix}{fn.name}({ast.unparse(fn.args)})"
    if fn.returns is not None:
        sig += f" -> {ast.unparse(fn.returns)}"
    marks = _decorators(fn)
    doc = (ast.get_docstring(fn) or "").strip()
    summary = doc.splitlines()[0].strip() if doc else ""
    return "- " + (" ".join(marks) + " " if marks else "") + _code(sig) + (f" — {summary}" if summary else "")


def _class_entries(path: str, class_name: str) -> list[str]:
    module = ROOT / path
    if not module.is_file():
        raise SurfaceError(f"module {path} does not exist")
    tree = ast.parse(module.read_text())
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return [
                _entry(f)
                for f in node.body
                if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and not f.name.startswith("_")
            ]
    raise SurfaceError(f"class {class_name} not found in {path}")


def render_section(section: str) -> str:
    """The section rebuilt from source, keeping its modules and classes."""
    parts = [HEADING, "", INTRO, "", ""]
    for path, classes in _targets(section):
        if not classes and not (ROOT / path).is_file():
            raise SurfaceError(f"module {path} does not exist")
        parts += [f"### `{path}`", "", ""]
        for name in classes:
            parts += [f"#### class `{name}`", ""]
            parts += _class_entries(path, name)
            parts += ["", ""]
    return "\n".join(parts).rstrip() + "\n"


def _section_bounds(text: str) -> tuple[int, int] | None:
    """(start, end) character offsets of the section, or None when the doc has none."""
    lines = text.splitlines(keepends=True)
    offset, start, fenced = 0, None, False
    for line in lines:
        stripped = line.rstrip("\r\n")  # CRLF docs (an autocrlf checkout) were skipped silently (1.19.1 second pass)
        if stripped.lstrip().startswith("```"):
            fenced = not fenced
        elif start is None and not fenced and stripped == HEADING:
            start = offset
        elif start is not None and not fenced and stripped.startswith("## "):
            return start, offset
        offset += len(line)
    return (start, len(text)) if start is not None else None


def render_doc(text: str) -> str:
    bounds = _section_bounds(text)
    if bounds is None:
        return text
    start, end = bounds
    tail = text[end:]
    return text[:start] + render_section(text[start:end]) + (("\n" + tail) if tail else "")


def main(argv: list[str]) -> int:
    check = "--check" in argv
    rendered: list[tuple[Path, str]] = []
    try:
        for doc in sorted(API_DOCS.glob("*.md")):
            text = doc.read_text()
            new = render_doc(text)
            if new != text:
                rendered.append((doc, new))
    except SurfaceError as e:
        print(f"API surface cannot be generated: {e}")
        return 2
    stale = [doc.relative_to(ROOT) for doc, _ in rendered]
    if check:
        if stale:
            print("API surface differs from source in: " + ", ".join(map(str, stale)))
            print("Run: python scripts/gen_api_surface.py")
            return 1
        print("API surface sections match source")
        return 0
    for doc, new in rendered:  # written only after every doc rendered: a failure leaves none half-done
        doc.write_text(new)
    print(f"API surface sections regenerated: {len(stale)} changed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
