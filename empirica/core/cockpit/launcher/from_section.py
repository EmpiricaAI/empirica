"""A cockpit config from a workflow protocol's closed ``cockpit`` section (schema 0.5.0; goal e34afe62).

The section REQUESTS a layout: which tabs, which https sites, which practices and how each launches. It grants nothing and
carries no command: every command written here comes from this module's own table or from the person's own practice names
and sites, each checked again at write time (the schema is not trusted here, because a hand-edited protocol reaches this
function through the same door the installer uses).

Mapping, agreed with mesh-support and the extension (2026-12-21), keys checked against docs/guides/COCKPIT.md:

========== ===========================================================================================
tab        window
========== ===========================================================================================
practices  one window, one pane per ``cockpit.practices`` entry (every provisioned practice with a pane when none are
           listed); ``launch:`` is the plain program, never a resume form (refresh derives that) and never a
           permission-skipping flag
sites      one pane per ``{name, url}`` running ``term-browser <url>``; https only; left out, with a note, when
           ``term-browser`` is not on PATH
monitor    one pane that shows ``empirica status``, refreshed
artifacts  one pane running ``artifact-view``; left out, with a note, when it is not on PATH
settings   one pane showing ``empirica cockpit status``, then a shell
========== ===========================================================================================

Tab order is the section's order. No tabs: ``(None, note)``, and the automatic layout stays.
"""

from __future__ import annotations

import re
import shlex
import shutil
from collections.abc import Callable, Mapping, Sequence

from empirica.core.cockpit.launcher.config import GroupSpec, LauncherConfig, PaneSpec, ProjectSpec, validate_config

#: The only programs a practice pane may run from this section. The section names one of these three words; nothing else
#: (no flag, no path, no pipe) can reach a command line through it.
LAUNCH_PROGRAMS: dict[str, str] = {"claude": "claude", "codex": "codex", "ecodex": "ecodex"}

TABS = ("practices", "sites", "monitor", "artifacts", "settings")

#: What a practice pane runs by default, from the practice's harness (a protocol practice says none, claude-code, ecodex, both).
_HARNESS_DEFAULT = {"claude-code": "claude", "ecodex": "ecodex", "both": "claude"}

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
# https only, one token. The URL is one shlex-quoted argument, so `& ; | ( ) < >` are ordinary characters in a link and are
# accepted (a writer that refused them aborted a whole run over a query string). Still refused, as a second line behind the
# quoting: whitespace, quotes, backtick, dollar, backslash and control characters.
_URL = re.compile(r"https://[^\s'\"`$\\\x00-\x1f\x7f]{1,2040}")

# tmux runs a pane command through default-shell, and fish cannot parse `while ...; done` or `${SHELL:-sh}`: each is one
# `sh -c <script>`, as the cockpit bar's commands are (bar.py, 1.17.7).
_MONITOR_COMMAND = "sh -c " + shlex.quote("while true; do clear; empirica status; sleep 10; done")
_SETTINGS_COMMAND = "sh -c " + shlex.quote('empirica cockpit status; exec "${SHELL:-sh}"')


class SectionError(ValueError):
    """The section asks for something this writer will not write; nothing is written."""


def _default_launch(harness: str | None) -> str | None:
    return _HARNESS_DEFAULT.get(harness or "claude-code")


def _practice_panes(
    section: Mapping, practices: Sequence[Mapping], notes: list[str]
) -> tuple[list[ProjectSpec], list[PaneSpec]]:
    by_name = {p["name"]: p for p in practices}
    wanted = section.get("practices")
    if wanted:
        entries = []
        for entry in wanted:
            name, launch = entry.get("practice"), entry.get("launch")
            if not isinstance(name, str) or not _NAME.fullmatch(name):
                raise SectionError(f"cockpit.practices: {name!r} is not a practice name")
            if launch not in LAUNCH_PROGRAMS:
                raise SectionError(f"cockpit.practices[{name}].launch: {launch!r} is not one of claude, codex, ecodex")
            entries.append((name, LAUNCH_PROGRAMS[launch]))
    else:
        entries = [(p["name"], _default_launch(p.get("harness"))) for p in practices]
        entries = [(n, program) for n, program in entries if program]
        for p in practices:  # a pane here runs the plain program: say what the practice asked for beyond that
            if _default_launch(p.get("harness")) and p.get("model"):
                notes.append(f"practice {p['name']!r}: its model {p['model']!r} is not applied by the cockpit section")
            if p.get("harness") == "both":
                notes.append(f"practice {p['name']!r}: the second pane (ecodex) is not created by the cockpit section")
    projects: list[ProjectSpec] = []
    panes: list[PaneSpec] = []
    seen: set[str] = set()
    for name, program in entries:
        if name in seen:
            continue
        seen.add(name)
        practice = by_name.get(name)
        if practice is None or not practice.get("path"):
            notes.append(f"practice {name!r} is in the cockpit section but was not provisioned: left out")
            continue
        projects.append(ProjectSpec(name=name, path=str(practice["path"]), launch=str(program)))
        panes.append(PaneSpec(project_ref=name))
    return projects, panes


def _site_panes(section: Mapping, have: Callable[[str], object], notes: list[str]) -> list[PaneSpec]:
    sites = section.get("sites") or []
    if not sites:
        notes.append("the sites tab lists no sites: left out")
        return []
    panes: list[PaneSpec] = []
    for site in sites:
        url, name = site.get("url"), site.get("name")
        if not isinstance(url, str) or not _URL.fullmatch(url):
            raise SectionError(f"cockpit.sites: {url!r} is not a plain https URL")
        if not isinstance(name, str) or not name.strip():
            raise SectionError("cockpit.sites: every site needs a name")
        # '##' is tmux's literal '#': a title is format-expanded, so a name must not be able to read pane variables
        label = name.strip()[:40].replace("#", "##")
        panes.append(PaneSpec(inline_command=f"term-browser {shlex.quote(url)}", label=label))
    if not have("term-browser"):
        notes.append("the sites tab needs term-browser, which is not installed: left out")
        return []
    return panes


def build_config(
    section: Mapping, practices: Sequence[Mapping], *, have: Callable[[str], object] | None = None
) -> tuple[LauncherConfig | None, list[str]]:
    """(config, notes) for a cockpit section, or (None, notes) when it lists no tabs or nothing would be left in it.

    ``practices``: the provisioned practices, each ``{"name", "path", "harness"}``. ``have`` says whether a program is on
    PATH. Raises SectionError for a request this writer will not honour (a launch outside the table, a URL that is not plain
    https); nothing is built then, so nothing is written."""
    have = have or shutil.which  # looked up now, so PATH is read when the config is built
    notes: list[str] = []
    tabs = list(dict.fromkeys(section.get("tabs") or []))
    unknown = [t for t in tabs if t not in TABS]
    if unknown:
        raise SectionError(f"cockpit.tabs: unknown tab {unknown[0]!r}")
    if not tabs:
        return None, ["the cockpit section lists no tabs: the automatic layout stays"]
    config = LauncherConfig()
    for tab in tabs:
        if tab == "practices":
            projects, panes = _practice_panes(section, practices, notes)
            if panes:
                config.projects.extend(projects)
                config.groups.append(GroupSpec(name="practices", panes=panes, split="tiled"))
            else:
                notes.append("the practices tab has no practice to show: left out")
        elif tab == "sites":
            panes = _site_panes(section, have, notes)
            if panes:
                config.groups.append(GroupSpec(name="sites", panes=panes, split="tiled"))
        elif tab == "monitor":
            config.groups.append(
                GroupSpec(name="monitor", panes=[PaneSpec(inline_command=_MONITOR_COMMAND, label="status")])
            )
        elif tab == "artifacts":
            if have("artifact-view"):
                config.groups.append(
                    GroupSpec(name="artifacts", panes=[PaneSpec(inline_command="artifact-view", label="artifacts")])
                )
            else:
                notes.append("the artifacts tab needs artifact-view, which is not installed: left out")
        elif tab == "settings":
            config.groups.append(
                GroupSpec(name="settings", panes=[PaneSpec(inline_command=_SETTINGS_COMMAND, label="settings")])
            )
    if not config.groups:
        return None, [*notes, "nothing was left to show: the automatic layout stays"]
    errors, _warnings = validate_config(config)
    if errors:
        raise SectionError("the cockpit config built from the section does not validate: " + "; ".join(errors[:3]))
    return config, notes
