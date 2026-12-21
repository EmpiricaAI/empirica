# Grounding card

**Since:** 1.20 (goal 098d7472). The card a practice sends Cortex so a cockpit can show its state.

Each practice's grounding lives on the machine that runs it, which Cortex cannot reach, so core pushes it:
`PUT /v1/practices/<canonical>/grounding` (cortex's route; it validates `topic` and `version`, keeps at most 32 KB and
stores the card as sent).

## What it carries

Counts and vectors only, never artifact text:

```json
{
  "topic": "practice_state_card", "version": 2,
  "practice": "<org>.<tenant>.<practice>", "as_of": "<ISO time>",
  "epistemic": {"findings_open": 0, "unknowns_open": 0, "assumptions_unverified": 0, "decisions": 0,
                "dead_ends": 0, "mistakes": 0, "goals_in_progress": 0, "goals_planned": 0,
                "falsifiers_open": 0, "falsifier_oldest_open_at": "<ISO time or null>"},
  "calibration": {"source_key": "grounding_export", "window": {
    "self_assessed_13": {}, "grounded_13": {}, "divergence": {}, "holistic_calibration_score": 0.0,
    "evidence_count": 0, "last_updated": 0, "staleness_seconds": 0}},
  "profile": {"description": "...", "domain": "...", "tags": [], "expertise": []}
}
```

`calibration.window` is what `empirica grounding-export --ai-id <practice>` prints for that practice.

Since goal 7274bd25 the card also carries `profile`: what the practice declares about itself in `.empirica/project.yaml`
(`description`, `domain`, `tags`, `expertise`), only the keys present, so a peer can read its specialisation before addressing
it. It is declared text, never artifact content.

## When it is sent

- **Automatically**, by the practice's listener on its heartbeat cycle, when the practice has closed a transaction
  (POSTFLIGHT) since the last push. A cycle with nothing new reads the local store once and contacts nothing. PREFLIGHT
  and POSTFLIGHT never wait on it.
- **By hand**: `empirica grounding-export --push` in the practice sends it now.

It is signed with the practice's own team sign-in (`org_id` in `.empirica/project.yaml`), never the machine's default
one, and addressed by the canonical name Cortex's roster gives. The last outcome of each attempt (sent, or why not) is in
`~/.empirica/grounding_push/<org>.<practice>.status.json`.
