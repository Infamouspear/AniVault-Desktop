# Multi-edition architecture audit and design

Baseline: 7511df16007d4f58d3986a1588bb897e602600f0, released 1.9.6.

The existing `anime` row is a physical scanner source, not a logical multi-edition
title. `media.anime_id` and media IDs are authoritative for file operations;
watched state and resume offsets currently live on each file. The scanner selects
alternate episode revisions within one source; this is distinct from an edition.
Organization deliberately preserves duplicate AniList associations as independent
local identities. Statistics, library cards and navigation consume these source
rows. No edition model exists in this baseline.

Add a logical group above existing source rows. Retain every source/media ID and
path. An edition ID is its existing physical source ID; a separate stable group
ID identifies the logical title, with a separate negative presentation ID mapped to that group. Existing positive
source IDs remain edition IDs, so moving any edition cannot change logical identity. Group state is
projected into library/search/statistics, while scanner provenance and physical
playback continue to use original source/file IDs.

Add transactional membership, explicit episode links, logical watched state,
manual separation exclusions and reversible history. Preserve original per-source
preferences when grouping; ungrouping can retain current shared choices or restore
original preferences. Resume offsets remain on their original media rows. No
timestamp is copied to another edition. Combined/reordered/non-equivalent episodes
require explicit, reviewable mappings. Automatic links require a strong structural
edition signal and a complete unambiguous sequence; equal numbers or an AniList ID
alone are insufficient evidence.

Keep discovery/classification/reconciliation in Scanner V2. Recognize neutral
edition child names relative to a meaningful parent, then conservatively group
compatible sibling releases after a successful scan. Preserve manual grouping and
explicit separation across scans. Do not issue edition-specific AniList queries.
Unavailable or removed editions retain records; available siblings provide a
playback fallback. Filesystem actions remain read-only.

Back up populated databases before the additive structural migration. No existing
single-edition entry needs a grouping row or a new selection screen. Reject manual
cross-scope groups; quarantine mixed-scope associations after reclassification,
so projections, progress, counts and LAN output cannot disclose another scope.

Validate ordinary-library performance with the existing desktop harness and a
separate hundreds-of-titles edition fixture. Use database copies for live-library
reconciliation; never apply experimental grouping to the user's live database.
Package the exact tested source and provide real Qt application captures. Do not
publish this feature without a separate explicit request.
