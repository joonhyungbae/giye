# Dataset release

`giye release` writes one Zenodo deposit and a set of request files for the data paper.
It does not upload anything.

```bash
giye release --config deploy/giye.production.toml --version 2026-10-10
```

The version is the directory name. Output is `<data>/release/<version>/`.
`<data>/release/latest` points at that directory. The pseudonym map is
`<data>/work/release/<version>_key.csv`. That file is not inside the release
directory and is not part of either tier.

Settings are the `[release]` table (docs/CONFIG.md). `open_names` must stay false
(the default): names are request-only, and `open_names = true` stops the build
(REL-GEO). `pseudonym` is `per_release`
(a new token each build) or `stable_hmac` (HMAC of the ledger id with
`pseudonym_secret`, a file that must not live under `<data>/release/`).
`licence` defaults to `CC-BY-4.0` (the open tier); `CC-BY-NC-4.0` and `CC0-1.0` are the
other values the builder writes, and any other value stops the build. `commercial_use` defaults to
false. `k` defaults to 10. `creator_family` and `creator_given` default to
`Example` and `Archive`. `creator_orcid` defaults to empty: `CITATION.cff`
then has no ORCID line, and the Zenodo creator entry keeps `TODO`.
`repository_url` defaults to empty. `site_url` defaults to `[publish] site_url`.

## One deposit and the request files (REL-GEO)

Author decision of 2026-12-14: names, `gy_id` rows and career rows are personal
information of living people. They stay with the author and are provided
directly on request. Only non-personal files go to Zenodo.

`open/` is the one Zenodo record (open, under `licence`). It has no
person-level rows. `request/` holds the person-level files. It is never
deposited anywhere: the author reviews each request at `<site_url>/request` and
provides the files under `open/DUA.md`. `zenodo/open.zenodo.json` is the
deposit metadata and is not a file of either tier. `language` is `eng` because
Zenodo takes one code; `notes` records both dataset languages as eng/kor.
Replace the creator ORCID before upload. Zenodo assigns the DOI.

`open/stats.json` is the file a data paper should cite for headline counts.
The Journal of Open Humanities Data asks authors not to copy repository text
into the paper. Paraphrase `open/README.md` and the Zenodo description.

```
<version>/
  open/                  the Zenodo deposit
    README.md            datasheet
    LICENSE              short notice of the configured licence
    CITATION.cff
    CODEBOOK.md          columns of both tiers
    DUA.md               full agreement, public so a requester can read it first
    MANIFEST.json        sha256 and rows of every file in both tiers except this manifest
    stats.json
    programmes.csv
    institutions.csv
    edition_year.csv
    entry_generation.csv
    activity_kind_year.csv
    venue_country_period.csv
    record_depth.csv
  request/               provided by the author on request; not deposited
    README.md
    CODEBOOK.md          request columns, and a pointer to the open codebook
    MANIFEST.json        same bytes as open/MANIFEST.json
    roster_facts.csv
    roster_names.csv
    people.csv
    activities.csv
  zenodo/
    open.zenodo.json
```

`MANIFEST.json` lists every file under keys `open/...` and `request/...` and
records `"tiers": {"open": "zenodo", "request": "provided by the author on
request; not deposited"}`.

CSV files are UTF-8, with a header row, snake_case columns, and no index column.
Dates are ISO 8601 (`YYYY-MM-DD`).

## Who is included

Who is included is the set the site publishes (`published_ids`): not out of
scope, on an admitted roster (`included` or `adjacent`), with an http(s) source
and a collection date, status empty, `PUBLISHED` or `STAGED`. People hidden by
request are in no file.

No participants were recruited and nobody was contacted. The rows are
information programmes and artists published themselves.

## Open record

- `programmes.csv` — one row per admitted frame. `APE-2026`, `APE-ARCHIVE` and
  `APE-CURRENT` stay separate rows. Access mode is the F2 sentence. When the
  frame has no http(s) source, the source is the earliest accepted row of
  `declared_roster_sizes.csv` for that frame. Operator credits are name, role
  and source. The quote and the snapshot path are not copied.
- `edition_year.csv` — `first_timers` only (first non-staff year in that
  programme). `edition_size` is not written: it is a count of the roster facts.
- `entry_generation.csv` — field entry generation (R1–R2, five-year bins
  anchored at 2000) by programme.
- `activity_kind_year.csv` — CV-origin activity rows by kind and year.
- `venue_country_period.csv` — those same rows by KR / abroad / unresolved and
  five-year period.
- `record_depth.csv` — P6 levels.
- `institutions.csv` — venues with at least `k` people. `n_artists` is rounded
  to 5. The threshold uses the unrounded count.

`first_timers` and `entry_generation` are a staff-adjusted group-by of the
published roster. Staff is `_is_staff` (the first non-CV role). A cell under
`k` is omitted. A cell at or above `k` is rounded to 5 with `suppressed` = no.
The share is an integer percent of that programme's entrants, or `>=90`. The
token `suppressed` is not written. A build fails when a suppressed cell equals
that group-by (D5 in docs/CAREER.md). The roster facts are not in `open/`, but
the site publishes the same roster, so the check still treats them as data an
attacker holds.

CV kind × year cells under `k` stay the token `suppressed`. That table is not
a group-by of the roster facts. External-coverage suppression is unchanged.
Headline `people` and `cv_rows` in `stats.json` stay exact when they are at
least `k`. `cv_rows_suppressed` is the row mass in unpublished kind × year
cells. `cv_rows_published_rounded` is the sum of the rounded published cells.

## Request files

- `roster_facts.csv` — one row per published person and admitted roster edition.
  Columns: `gy_id`, `frame_code`, `programme`, `year`, `source_url`,
  `collected_at`. `source_url` is the membership row's own http(s) source,
  even when it embeds the person's name; a membership without an http(s)
  source gets the programme's page from the frame registry.
- `roster_names.csv` — `gy_id`, `name_ko`, `name_en`, `aliases` for published
  people. Hidden people are absent. This file is not scanned by the
  pseudonymised-file leak check, which would reject every name. It is checked
  on its own: no URL, no pseudonym token, no `ledger_id` column, and the
  `gy_id` set matches `artists.csv`.
- `people.csv` — pseudonym, entry year, entry generation, record depth,
  programme codes, team flag. No names, no `gy_id`, no URLs.
  With `[release] ipw_path` set, it also has `cv_weight`, the inverse-probability weight of a person with CV rows (empty otherwise); `ipw_method` describes the model in the codebook.
- `activities.csv` — activity-channel rows: pseudonym, year, kind, channel,
  venue id and funder id only when that entity is in `institutions.csv`,
  country, region, venue kind, event-link frame code, `cv` or `roster`.
  No titles, no free text, no source URLs, no background or hidden rows.

The pseudonym key stays out of both tiers. `people.csv` and `activities.csv`
stay pseudonymised. The generated texts call those rows career rows under a
code that changes with each release (`per_release`), or under a code that
stays the same across releases (`stable_hmac`).

## `publishable`

The open CV tables and `request/activities.csv` use one rule. A row whose
`publishable` is `no` is dropped from both. A missing or blank `publishable`
is not treated as `no` and is kept in both. The open tables also require a
`cv:` origin and channel `activity`. The request activities file requires channel
`activity` and does not require a CV origin.

## What the build refuses

The build stops if `open_names` is true, a cell under `k` would carry a value,
a suppressed cell is recoverable from another published aggregate or from a
published total, a suppressed cell equals a staff-adjusted group-by of the
published roster facts, `people.csv` or `activities.csv` holds a ledger name,
`gy_id`, URL or title, an open file holds a CV row (`cv:` origin, a CV-only
URL, or a title column), or a person hidden by request appears anywhere in the
release.

The build also stops when an open file contains a published person's name
token (`name_ko`, `name_en`, each alias, percent-decoded, lower-cased, letters
and digits only; Hangul names of two or more syllables, Latin names of four or
more letters, and the Latin name with its parts reversed). The licence and
citation author lines are the exception, and so are institution and programme
name fields: those are not person names. A single Latin word of four letters in
prose is not treated as a hit, because that token collides with ordinary
English (`date`). The same four letters still fail the build when a URL host
label or path segment equals them.

REL-GEO runs last, on the files as written, before the build output is kept:
the build stops when any CSV in `open/` has a column named `gy_id`,
`pseudonym`, `ledger_id`, `name_ko` or `name_en` (the programme's own
`name_ko` and `name_en` on `programmes.csv` are the one exception), or when any
file in `open/` or `zenodo/open.zenodo.json` contains a `GY-000000` style id
(`GY` or the archive's `id_prefix`, six digits).
