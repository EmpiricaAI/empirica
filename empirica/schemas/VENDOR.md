# Vendored from Cortex

`org_map.schema.json` is copied byte for byte from the empirica-cortex repository, `src/cortex/schemas/org_map.schema.json`, at commit
`b5bced4b` (schema `0.2.0`). Cortex owns it: a change is a new version made there and copied here again, never edited here alone. Core reads
an organisation's map (`GET /v1/orgs/me/map`) to provision a member's practices (goal cd6a742d).

SHA-256 `73fd5425a8ed159df6625fd9bcfd728618bb1b8b906d8dc0d0e75a24e352809d`. `tests/test_org_map_vendor.py` pins it; on a re-vendor, update the file, this note and that test together.
