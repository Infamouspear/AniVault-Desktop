# Airing and performance investigation — before implementation

Baseline source: 4ed78dd1d51b352f5c1404385dc690ac1b9e0b1a (1.9.5).
The user's database was opened read-only; quick_check returned OK. Tests and
measurements use SQLite backups, never the live library.

## Confirmed airing causes

Local release 75 has ten numbered episodes and AniList identity 212888. The
database already contains an unread missing-episode event for episode 11. The
seasonal page snapshots notification history on render; background updates
refresh card markers but not that status text. Dismissal can expose an older
present episode because truth is derived from non-dismissed history. Neither
that label nor the vault cache accounts for schedule freshness or elapsed time.

Future schedules are discarded, failures have no persistent per-title state,
finished titles are excluded from schedule retrieval, and every releasing vault
title counts toward the bell regardless of watch/follow/read eligibility.
Inventory parsing ignores Scanner V2's decimal labels. History reads commit
availability changes, invalidating caches during ordinary navigation.

AniList direct Page.airingSchedules returned episodes 1–12: episode 11 at
1796567400 (6 December 2026 14:30 UTC), episode 12 at 1797172200. The nested
Media.airingSchedule query returned no nodes in this audit. These results were
saved in build/airing196-audit. The official schedule distinguishes Sunday
streaming from Friday television: https://tempal-anime.net/onair/ . Official
episode 11 preview: https://tempal-anime.net/news/index00390000.html . This verifies
schedule evidence, not availability of a particular download or regional stream.

## Baseline workload and measured bottlenecks

packaging/audit_desktop_perf.py runs the real Qt window offscreen against a
backup of the 182-title/2,412-media library, three navigation cycles, cached local
artwork, isolated background tasks, twenty seconds idle, and two offline scans.
External requests are disabled, OS disk caches are not flushed, and Restricted
Archive measurements cover the locked guard only. This is not a human-visible
startup or authenticated Restricted benchmark.

Raw results: build/perf196-before-final/results.json and desktop.prof.
Process-cold window: 2,006 ms. Most page opens: about 40–150 ms. Scanner Review
made 543 SQL statements on its first open: source_state lookups in review_rows
and health are N+1 queries. Local scans: 2.090 and 1.765 seconds across 171 roots.
Profiling also found repeated legacy filename parsing in airing inventory and
write-on-read history invalidation. Optimize these measured paths, preserve
Scanner V2 behavior, and rerun the identical workload before claiming gains.

## Repair boundaries

Keep external schedule evidence separate from notification tombstones. Persist
refresh success/error and future schedules; require fresh, complete evidence and
reliable indexing for Up to Date. Compare every verified aired identity, preserve
zero/fractional labels as bonus identities, and flag ambiguous numbering.
Use the existing shared scheduler and bounded worker; no second HTTP budget.
Notify Watching or explicitly Following titles only; preserve read/dismiss state.
Update existing seasonal cards in place and expose per-entry diagnostics.
Do not modify media files, watch history, or Scanner V2 matching rules.

## Additional measured refinement before final packaging

The first complete candidate passed 572 tests. Its longer profile identified a
0.548-second first-minute airing tick: reconciliation invalidated the inventory
cache repeatedly while only changing notification flags. Reuse one media snapshot
for that transaction, then repeat the final comparison and full suite. The Windows
large-range test also spent 235 seconds creating its temporary 2 GiB file; mark
that generated fixture sparse on NTFS, retaining its logical size and range checks.
