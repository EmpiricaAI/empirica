#!/usr/bin/env bash
# Install empirica's git hooks into this clone's .git/hooks/.
#
# Idempotent + composable: if a beads-managed pre-push already exists, it is
# preserved as pre-push.beads so our hook can delegate to it (our ruff gate
# runs first, then the beads JSONL-sync check). Re-running is safe.
#
# Note: .git/hooks/ is not version-controlled, so this is a per-clone step.
# `bd` may re-install its own pre-push on beads operations, which would drop
# our ruff layer until you re-run `make install-hooks` — a graceful downgrade,
# not a breakage.
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
HOOK_DIR="$(git rev-parse --git-path hooks)"
SRC="$REPO_ROOT/scripts/git-hooks/pre-push"
DEST="$HOOK_DIR/pre-push"

mkdir -p "$HOOK_DIR"

# A pre-push.beads saved from our own hook by an older installer delegates to itself on every push: remove it.
if [ -f "$HOOK_DIR/pre-push.beads" ] && grep -q 'empirica pre-push' "$HOOK_DIR/pre-push.beads"; then
    rm -f "$HOOK_DIR/pre-push.beads"
    echo "removed a pre-push.beads that was a copy of empirica's own hook"
fi

# Preserve an existing beads pre-push so our hook can delegate to it. Never our own: it mentions beads too, and a second run
# saved it as pre-push.beads, which then delegated to itself on every push (1.18.3 sweep).
if [ -f "$DEST" ] && grep -qE 'bd-hooks-version|beads' "$DEST" 2>/dev/null && ! grep -q 'empirica pre-push' "$DEST"; then
    if [ ! -f "$HOOK_DIR/pre-push.beads" ]; then
        cp "$DEST" "$HOOK_DIR/pre-push.beads"
        chmod +x "$HOOK_DIR/pre-push.beads"
        echo "preserved existing beads pre-push → $HOOK_DIR/pre-push.beads"
    fi
fi

cp "$SRC" "$DEST"
chmod +x "$DEST"
echo "installed CI-parity pre-push hook → $DEST"
echo "  (runs ruff check + format --check before every push; delegates to beads if present)"

# pre-commit: the checks a command chain can lose (ruff, format, pyright on staged files; generated docs), same composition.
PC_SRC="$REPO_ROOT/scripts/git-hooks/pre-commit"
PC_DEST="$HOOK_DIR/pre-commit"
if [ -f "$PC_DEST" ] && grep -qE 'bd-hooks-version|beads' "$PC_DEST" 2>/dev/null && ! grep -q 'empirica pre-commit' "$PC_DEST"; then
    if [ ! -f "$HOOK_DIR/pre-commit.beads" ]; then
        cp "$PC_DEST" "$HOOK_DIR/pre-commit.beads"
        chmod +x "$HOOK_DIR/pre-commit.beads"
        echo "preserved existing beads pre-commit → $HOOK_DIR/pre-commit.beads"
    fi
fi
cp "$PC_SRC" "$PC_DEST"
chmod +x "$PC_DEST"
echo "installed pre-commit hook → $PC_DEST (secret scan, ruff, format and pyright on staged files; generated docs)"
