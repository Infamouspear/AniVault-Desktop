# Phase 1 architecture and findings

Baseline: 3946fea (1.9.8). Investigation uses a read-only SQLite backup;
original database and media are never edited by development tools.

## Existing flow

`scanner.discover_series_roots` recursively separates containers. `parse_title`
and `classify_file` supply search evidence and roles. `scan_state.source_id`
uses physical paths/directory and file identities, not AniList IDs. Database
upserts keep media IDs and progress. `reconciliation.inventory/complete` only
retires after two equal readable snapshots; failed/cancelled scans roll back.
`metadata_jobs` and the persistent shared scheduler handle bounded matching and
artwork separately. Locked corrections survive rescans.

`library_franchises.build_franchises` unions AniList relation nodes, including
known nonlocal intermediate nodes. The grid caches by database/relation revision.
Its graph was disconnected from the persistent `franchise_items` manual groups.
The existing edition projection is a separate, already-shipped layer; this phase
does not introduce edition UI, grouping or shared progress.

`Organization.resolve(local:N)` and detail/playback paths retain local identity;
ambiguous AniList aliases resolve as remote, never arbitrarily to one local row.
The detail Open Folder action captures the selected physical source. Franchise
cards carry local IDs. These paths need regression coverage, not replacement.

## Confirmed causes

- Anime `contains_media` accepts images/audio. Image-only children participate in
  container discovery and become sources. This is unrelated to manga discovery.
- Franchise rendering excludes saved manual relationships, all ALTERNATIVE and
  OTHER edges, and unmatched local members. Explicit movie alternatives and the
  stored Cyberpunk relation are consequently ignored. Prefix similarity alone
  is insufficient to fix this safely.
- Generic structural extras can remain inside a parent; named sibling bonus
  folders instead become independent sources. No approved persistent ownership
  map exists to keep a repair stable across future scans.
- Ah! My Goddess `extrafanart` has eight JPEGs, no videos. It is shared artwork
  beside two seasons, so ownership cannot be inferred uniquely. Its `Specials`
  sibling is different: twelve files include original OVAs, a movie, and other
  independently cataloged specials. Automatically attaching that pack to TV
  season one would be incorrect.
- Love Hina Extras contains ten NCOP/NCED videos; a single main season exists
  beside it. Its OVA pack contains three Love Hina Again episodes and its Specials
  pack contains two named story specials. Preserve the latter releases.
- Kanokon is a mixed complete-series source (TV, an independently named OVA,
  story specials and promotional extras). Review is appropriate before splitting.
- School Rumble season three has the same metadata as season two; the explicit
  source ordinal was not understood. An existing wrong match must be flagged,
  never silently replaced. Shana II also needs ordinal normalization. Missing
  artwork alone does not establish a wrong identity.
- DearS and Girl Meets Girl have physically distinct paths. Their associations
  require duplicate/edition review; no deletion or identity merge is justified.

## Repair design

Keep scanner reconciliation, matching queue and playback authority. Require a
read-only repair preview, fresh filesystem evidence, backup, atomic application,
and explicit approval of owner changes. Retire nonmedia cards reversibly while
retaining their rows and images. Persist approved extras ownership separately;
future scans honor it. Preserve locks, collection/history IDs and privacy scope.
Combine explicit manual groups, verified relation edges and exact title-family
evidence inside explicitly named release bundles; report unresolved relationships.
No remote crawling, title-specific IDs, or new background loops.
