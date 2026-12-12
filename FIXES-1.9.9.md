# AniVault 1.9.9 — Library integrity, franchises and extras

Anime discovery requires video. Image/audio/supporting-only directories no longer
create new anime cards; supporting images inside a valid release remain assets.
Manga image-directory discovery is unchanged.

The existing franchise grid now honors saved manual groups and their order.
Verified movie retellings and conservative explicit sequel relations can connect
releases. Exact title-family evidence inside an explicitly named physical bundle
can include unmatched seasons/OVAs without assigning invented metadata. Similar
prefixes, identical AniList IDs alone, TV remakes and cross-scope content do not
create new franchise membership. Local IDs remain authoritative for navigation.

Scanner Review now includes **Library Health / Repair**. Preview identifies safe
corrections, ambiguous sources, duplicate physical releases, missing artwork and
unresolved grouping. Nothing applies until checked. Repairs back up the database,
revalidate source/owner evidence, hide supporting-asset cards reversibly, and can
attach clearly identified credit/promotional extras to an owner. Shared artwork
requires an explicit owner choice. Approved ownership survives rescans. New story
media or unavailable storage aborts reconciliation rather than losing mappings.
Manual matches, roles, collections, ratings and watch/resume state remain protected.

Roman-numeral/ordinal seasons and Ep01 filenames are recognized. Unsolicited later
seasons cannot win a base-title search simply through shared words and count.
Consistently numbered OVA episodes can queue one release lookup rather than a
lookup for every file. Mixed specials/movie packs remain for review. Historical
wrong matches are flagged, never silently replaced. Existing season context is
used when auditing subtitle-only sequels.

Duplicate DearS/Girl Meets Girl physical releases are retained for review; no new
edition UI, edition switching or shared progress is introduced in this phase.
Existing shipped edition records remain intact.

After updating, open **All Anime → Scanner Review → Library Health / Repair**.
Review and check corrections, choose an owner for shared artwork if wanted, then
apply. Reopen the library; rescan to update classification/title evidence and let
the bounded metadata queue finish. Use Reevaluate existing links and manual match
for suspicious historical associations. No media file renaming is required.

The schema adds only `library_extra_owners` and `library_repair_history`. A profile
backup precedes migration and every repair. For rollback, close AniVault and LAN,
preserve the current profile separately, install 1.9.8, and restore the pre-repair
backup if ownership must be reverted. Restoring an old backup loses later state,
so keep the current copy. Original media need no rollback.

This is a local candidate. GitHub 1.9.8 remains the published rollback release;
publication of 1.9.9 requires separate authorization.
