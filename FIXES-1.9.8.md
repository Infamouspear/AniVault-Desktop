# AniVault 1.9.8 — Release labels and metadata context

Unmatched library cards now retain explicit season and part labels instead of
showing several indistinguishable base titles. Cards, detail headers, search and
organization views use the same local display policy. Search names remain clean
and separate from visible release qualifiers.

Title parsing retains meaningful bracketed/native names, removes technical DVD
blocks correctly, and carries parent alternate names into structural season
folders. Bounded agreement across named episode files supplies a trusted search
alias; generic episode numbers and conflicting filenames do not invent titles.

Matching uses explicit prequel evidence already returned by the catalog to
recognize subtitled seasons. A first part can be implicit when season and series
format agree; later/conflicting parts remain strict. Crowded searches can refine
using an explicit sequel name from the response. Queries remain bounded to six
and continue through the shared persistent scheduler. No title-specific IDs or
unbounded relationship crawling were added.

Underscore-separated episode labels, bracketed episode identifiers and explicit
ranges retain their intended numbers. A file labeled 88–91 is one physical file
covering that range, not Episode 91. Source/media identities, original files,
manual classifications, watch history and file-specific resumes remain intact.

Packs containing multiple files are not automatically assigned to a single
one-episode catalog special. Ambiguous collections remain reviewable with their
own correct local label, rather than borrowing misleading artwork/metadata.

The matching-policy revision refreshes eligible unresolved jobs on rescan;
it does not clear the shared request backoff or rematch identified/manual
locked titles. After installing this update, rescan to rebuild source title
evidence and let the normal metadata queue finish. No media renaming is needed.

Validation uses generated regressions, cached catalog evidence and a read-only
copy of the supplied library. The live database and media are not edited during
development. This source is prepared for the next update; publication requires
separate authorization.
