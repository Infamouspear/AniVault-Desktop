# AniVault 1.9.7 — Multiple editions

One anime can now own several physical releases. The library shows one title,
shared watch completion, rating, favorite, status, collections and franchise
membership. Each edition keeps its original source ID, media IDs, paths, extras
and file-specific resume positions.

## Using editions

Open an anime and select **Manage editions**. Link another existing release or
index a new release folder, give editions useful labels, and select a default.
The library's **Editions** button also finds hidden editions for restoration.
The detail page remembers your selection; normal Continue uses your default.
Open Folder in details follows the selected edition.

Confirm equivalent sequences only when they represent the same content. Otherwise
use **Review episode mappings**: map individual files to logical episode labels,
map a combined file to several labels, or map several pieces to one label. Blank
maps remain independent. Watched state is shared only through confirmed maps;
resume timestamps never transfer to another file. Next follows logical mapping
order and can use a mapped available edition when the preferred file is absent.

Conservative automatic detection recognizes neutral edition folders such as
`DearS (2004)/US Blu-ray (1080p)` and `DearS (2004)/JP DVD (576p)` with compatible,
complete sequences. Similar titles, matching AniList IDs, resolution or codec
alone never trigger grouping. Existing layouts need no renaming or moving;
uncertain and cross-root releases can be linked manually.

Manual labels, defaults, mappings, removals and explicit separations survive
rescans. Remove hides an edition without deleting its files or history. Ungroup
can keep shared preferences/completion or restore original release preferences.
Extras and individual alternate episode encodes retain Scanner V2 handling.

Edition names/release filenames are searchable. Library filters include multiple
editions and source/cut labels. Cards show secondary edition/size information;
Statistics distinguishes logical episodes from physical files and editions.
Storage deduplicates known file identities. Unknown sizes remain unknown.
Technical tags are explicitly filename/custom-label hints, not probe results.

## Integrity and compatibility

The migration is additive and backs up populated databases before creating the
edition tables. Existing single-release anime need no edition selection screen.
The scanner continues to own physical source reconciliation. Matching metadata
is shared and its queue deduplicated per logical title. Scoped desktop and LAN
projections quarantine incompatible privacy classifications; file access still
checks the actual physical source. LAN title/detail views use the default edition;
edition management is currently in the desktop interface.

No source media is renamed, moved, deleted, converted or rewritten.

## Rollback

Close AniVault and stop its LAN service. Preserve a separate copy of the current
database and its sidecar files first. Reinstall the previous installer and restore
the `backups/pre-editions-*.db` snapshot into the profile as `anime_hub.db`, while
the application is stopped. A restored snapshot contains state at migration time;
changes made afterward are not included. Do not overwrite a live database.

Alternatively, explicitly ungroup editions while keeping shared state before a
downgrade. Keep the pre-migration snapshot regardless. The media files require no
rollback because edition management never changes them.

## Release status

Local Windows installer and source package prepared for review. Publication and
the public updater feed remain unchanged until separately authorized.
