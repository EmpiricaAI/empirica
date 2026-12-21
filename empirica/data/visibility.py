"""Visibility tiers for epistemic artifacts (Phase 0 of PROPOSAL_VISIBILITY_TIERS.md).

Three tiers govern where artifacts can travel:

- ``public``  — publicly shareable; safe to push to a public repo.
- ``shared``  — visible to the team through Cortex. Phase 1 will encrypt these via git-crypt; Phase 0 is metadata-only.
- ``local``   — the default: kept off Cortex (no automatic sync, no --media upload, left behind by mesh connect unless
  --include-local). It is NOT private from the other practices on the same machine: project-search --global and the
  machine-wide global_learnings pool read it (David's ruling, 2026-11-19).

Phase 0 stores the tier in a dedicated ``visibility`` column on each artifact
table. Validation lives here in Python because SQLite ALTER TABLE ADD COLUMN
does not support CHECK constraints on existing rows; the CLI and repository
layer normalize input through :func:`normalize_visibility` before persisting.
"""

from typing import Literal

VisibilityTier = Literal["public", "shared", "local"]

VISIBILITY_TIERS: tuple[str, ...] = ("public", "shared", "local")

DEFAULT_VISIBILITY: str = "local"


def normalize_visibility(value: str | None) -> str:
    """Return a valid tier or fall back to the default.

    ``None`` and unknown values both resolve to ``DEFAULT_VISIBILITY`` ('local').

    'local' is the fail-closed direction, and the previous default ('shared')
    was a doctrine defect, not a decision: the system prompt has always said
    "local (default) — stays in this project only" (since 2026-11-19 the rule is "kept off Cortex"), while this constant said
    'shared' — and under an active L2 agreement, 'shared' IS cross-tenant
    exposure. The old docstring justified shared-on-None as "never accidentally
    promote to public", which guards the wrong boundary. Measured cost before
    the fix, David's stores alone: core 4,289 shared + 77 public, autonomy 553
    shared, workspace (CRM rows) 389 shared + 34 public — overwhelmingly
    unflagged-defaulted, not deliberate. Sharing is an OPT-IN act; a default
    cannot perform it. (Autonomy prop_7ptj5rbnybgmbejrhr5idbzbdy; historical
    rows deliberately untouched — that adjudication is David's, and a mass
    change here would conflate the defect fix with the ruling.)
    """
    if value is None:
        return DEFAULT_VISIBILITY
    v = str(value).strip().lower()
    if v in VISIBILITY_TIERS:
        return v
    return DEFAULT_VISIBILITY


#: Sources take one more tier (David, 2026-12-21; cortex a516b40d3): ``people``, shared with people of the same org that the
#: owner names in Cortex. Who is named stays in Cortex. No other artifact type takes it.
SOURCE_VISIBILITY_TIERS: tuple[str, ...] = (*VISIBILITY_TIERS, "people")
#: The source tiers that reach Cortex: registered, and their bodies pushed. ``people`` syncs like ``shared``.
SOURCE_SYNCED_TIERS: tuple[str, ...] = ("shared", "public", "people")


def normalize_source_visibility(value: str | None) -> str:
    """A source's tier: one of SOURCE_VISIBILITY_TIERS, else the default (never widened)."""
    v = str(value).strip().lower() if value is not None else ""
    return v if v in SOURCE_VISIBILITY_TIERS else normalize_visibility(value)


def source_reaches_cortex(value: str | None) -> bool:
    """Whether a source at this tier is registered on Cortex and its body pushed."""
    return value is not None and str(value).strip().lower() in SOURCE_SYNCED_TIERS
