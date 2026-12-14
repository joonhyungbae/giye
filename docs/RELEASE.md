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

Settings are the `[release]` table (docs/CONFIG.md). `open_roster` (default
false) decides where the roster layer goes: false keeps `roster_facts.csv` and
`roster_names.csv` in the request files, true writes them to `open/` (see the
next section). `open_names` must stay false (the default): `open_names = true`
stops the build, and its message points to `open_roster`. `pseudonym` is `per_release`
(a new token each build) or `stable_hmac` (HMAC of the ledger id with
`pseudonym_secret`, a file that must not live under `<data>/release/`).
`licence` defaults to `CC-BY-4.0` (the open tier); `CC-BY-NC-4.0` and `CC0-1.0` are the
other values the builder writes, and any other value stops the build. `commercial_use` defaults to
false. `k` defaults to 10. `creator_family` and `creator_given` default to
`Example` and `Archive`. `creator_orcid` defaults to empty: `CITATION.cff`
then has no ORCID line, and the Zenodo creator entry keeps `TODO`.
`repository_url` defaults to empty. `site_url` defaults to `[publish] site_url`.
`title` is the dataset's one title (see "One title" below). `judgements_path` is
optional (see "`stats.json`" below). `custody` and `licence_note` are optional
statements of the archive, copied into `open/README.md` as paragraphs of their
own when they are not empty: `custody` (who keeps the request files and what
happens to them) under "Distribution", `licence_note` (the archive's reason
for its licence) under "Rights, licence and credits". `known_limits` is a
third optional statement: what the archive knows to be wrong or easy to misread
in the released version, copied under "Composition". The package writes no
default text for any of them.

## One deposit and the request files (REL-GEO)

`open/` is the one Zenodo record (open, under `licence`). `request/` is never
deposited anywhere: the author reviews each request at `<site_url>/request` and
provides the files under `open/DUA.md`. REL-GEO is the rule that says which
file may be in `open/`. The build has two modes, chosen by `[release] open_roster`.

**Request-only roster (`open_roster = false`, the software default).** Names,
`gy_id` rows and career rows are treated as personal information of living
people: they stay with the author and are provided directly on request, and
only non-personal files go to the repository. `open/` has no person-level rows, and
`request/` holds `roster_facts.csv`, `roster_names.csv`, `people.csv` and
`activities.csv`.

**Open roster (`open_roster = true`, the reference archive's setting).** The roster layer is deposited.
`roster_facts.csv` (who took part in which edition, with the source) and
`roster_names.csv` (under which name) are written to `open/` and not to
`request/`. `request/` then holds `people.csv` and `activities.csv` only. The
reason: the roster rows repeat what the programmes published and what the
public site already shows with names. The rows of `people.csv` and
`activities.csv` are derived from CVs and combine many published facts into
career profiles of living people, so they stay under the data-use agreement in
both modes.

What follows from an open roster:

- Tiers. `MANIFEST.json` records `"open_roster": true`, lists the two roster
  files under `open/…`, and says so in its `note`. The codebook defines their
  columns under `open/roster_facts.csv` and `open/roster_names.csv`.
- REL-GEO. The columns `gy_id`, `name_ko` and `name_en` and person ids are
  allowed in the two roster files and nowhere else in `open/`. No open file,
  the roster files included, may have a `pseudonym` or `ledger_id` column or
  contain a pseudonym token or a ledger id. See "What the build refuses".
- Exact roster tables. The four tables counted from the roster facts carry
  exact counts. See "Exact roster tables".
- Texts. `open/README.md`, `CODEBOOK.md`, `DUA.md`, `request/README.md`, the
  Zenodo description and the manifest note describe the mode that was built.
  The agreement covers `people.csv` and `activities.csv` only. Its
  re-identification clause forbids linking the codes of those two files to a
  `gy_id`, to a name or to rows of the open roster files. The sentence that
  allowed linking the names file to an authority file is not written, because
  that file is open.
- Withdrawal. When a person asks for withdrawal, the site takes the name and
  the records down, the person's rows are left out of the next version, and the
  author asks the repository to withdraw the earlier versions. Copies already
  downloaded cannot be recalled. `open/README.md` says so.

`zenodo/open.zenodo.json` is the
deposit metadata and is not a file of either tier. `language` is `eng` because
Zenodo takes one code; `notes` records both dataset languages as eng/kor.
Replace the creator ORCID before upload. Zenodo assigns the DOI. Once a DOI is reserved,
set `[release] doi`: the README citation and `CITATION.cff` then carry it.

`open/stats.json` is the file a data paper should cite for headline counts.
The Journal of Open Humanities Data asks authors not to copy repository text
into the paper. Paraphrase `open/README.md` and the Zenodo description.

### One title

The dataset has one title, `[release] title`. The Zenodo metadata `title`, the
`title` of `CITATION.cff`, the citation line in `open/README.md` and the first
line of `LICENSE` all write that string. Why: before 2026-12-14 the builder
wrote three wordings, so the record, its citation file and its licence notice
named the dataset differently. The default is the wording `CITATION.cff`
carried until then; the reference archive sets its own in
`deploy/giye.production.toml`.

```
<version>/
  open/                  the Zenodo deposit
    README.md            datasheet
    LICENSE              short notice of the configured licence
    CITATION.cff
    CODEBOOK.md          columns of both tiers
    DUA.md               full agreement, public so a requester can read it first
    MANIFEST.json        sha256 and rows of every file in both tiers except this manifest; the software that built them
    stats.json
    programmes.csv
    institutions.csv
    edition_year.csv
    entry_generation.csv
    activity_kind_year.csv
    venue_country_period.csv
    record_depth.csv
    programme_verdicts.csv
    editions.csv
    programme_overlap.csv
    roster_facts.csv     only with open_roster = true
    roster_names.csv     only with open_roster = true
    RULES.md             copies of the software's rule documents (see "Rule documents")
    CAREER.md
    EXPLORE.md
    RELEASE.md
    EVALUATION.md
  request/               provided by the author on request; not deposited
    README.md
    CODEBOOK.md          request columns, and a pointer to the open codebook
    MANIFEST.json        same bytes as open/MANIFEST.json
    roster_facts.csv     only with open_roster = false
    roster_names.csv     only with open_roster = false
    people.csv
    activities.csv
  zenodo/
    open.zenodo.json
```

`MANIFEST.json` lists every file under keys `open/...` and `request/...` and
records `"tiers": {"open": "zenodo", "request": "provided by the author on
request; not deposited"}` and `"open_roster": true` or `false`. With an open
roster its `note` also says that the two roster files are in `open/`, that the
four roster-derived tables are exact, and that `request/` holds `people.csv`
and `activities.csv`.

`MANIFEST.json` also records which code built the files, next to
`ledger_version` (the data): `"software": {"name": "giye", "version": …,
"commit": …, "dirty": …}`. `version` is the package version. `commit` is the
HEAD of the git checkout that contains the package (`git -C <package>
rev-parse HEAD`), and `""` when the package is an installed copy outside a
checkout, when its files are not tracked by the enclosing checkout, or when
git is not available. `dirty` is true when a tracked file under `src/` has
uncommitted changes, so a build from edited code does not pass as the commit
it names. `CODEBOOK.md` points its rule ids at
`<repository_url>/blob/<commit>/docs/RULES.md` when both are known, at the
repository when only `repository_url` is set, and at the path `docs/RULES.md`
otherwise. When rule documents were copied into `open/`, the codebook names
those copies first and the permalink after them.

### Plain texts

`[release] plain_texts = true` (it needs `open_roster = true`) writes the deposit for a reader who has
only the deposit. The README states the five admission criteria in words; the codebook has no rule
column and defines every column without rule ids; `stats.json` leaves out the `rules` key of each
judgement and the codebook lists its keys; `MANIFEST.json` has no `rule_ids`; `institutions.csv` has no
`rules` column; the rule documents below are not copied; and the deposit description on the repository
is written in paragraphs with the size of the version. The build stops when one of these texts still
holds a rule id or one of the software's internal words (`plain_text_problems`). Why: a reviewer of the
data reads the deposit alone, and an id such as K1 is defined only in the software's documents. The
reference archive builds its deposit this way.

### Robots withhold (ROBOTS-WITHHOLD)

`[release] withhold_robots_refused_cv = true` leaves out the CV rows read from a stored CV copy whose
source robots.txt now refuses. A source counts when it has a stored copy (`snapshot_path` in
`cv_sources.csv`), its latest pull ended in an error, and the latest `cv_pull_failed` item the puller
queued for it says that a parsed robots.txt refused the request (`not fetched (disallowed)`). An
unreachable robots.txt (`unreachable_disallowed`) does not count, because it says nothing about the
host's rule, and a source that a later pull fetched again is no longer withheld. The rows are left out of
`request/activities.csv`, the open CV tables and `cv_weight`; the people keep their roster rows and their
`record_depth`. `stats.json` gives the counts under `cv_withheld_robots` and the README states them. Why:
the register does not fetch what a host's robots.txt disallows, so it does not provide rows read from a copy
stored at such an address, whether the copy was stored before the check stopped requests or before the
host changed its rule. Roster rows keep the address they cite: citing an address sends no request, and no
release carries the stored bytes of a cited page.

### Rule documents

When the build runs from a checkout of the software (`<root>/src/giye` with
`<root>/docs` beside it), `docs/RULES.md`, `docs/CAREER.md`, `docs/EXPLORE.md`,
`docs/RELEASE.md` and `docs/EVALUATION.md` are copied into `open/` under their
file names, bytes unchanged. Why: the codebook cites rule ids, and a deposit
should carry the text those ids point at instead of depending on a repository
address. `MANIFEST.json` lists the copies with their sha256, and its `note`
names them. `open/README.md` says that they are copies of the software's rule
documents at the build commit and keep the software's licence (AGPL-3.0-only);
the dataset licence does not apply to them. A document that is not there (an
installed package ships no `docs/`) is skipped, and the manifest `note` names
it as not copied.

The copies are open files, so the hidden-person scan and REL-GEO read them.
The published-name scan does not: the copies are the software's own text, not
derived from the register, and their ordinary words equal name tokens. This document therefore
describes a person id, a ledger id and a pseudonym token in words and never
writes one out.

CSV files are UTF-8, with a header row, snake_case columns, and no index column.
Dates are ISO 8601 (`YYYY-MM-DD`).

## Who is included

Who is included is the set the site publishes (`published_ids`): not out of
scope, on an admitted roster (`included` or `adjacent`), with an http(s) source
and a collection date, status empty, `PUBLISHED` or `STAGED`. People hidden by
request are in no file.

No participants were recruited and nobody was contacted. The rows are
published information: roster pages, catalogues, press releases, and CVs
published online by the person or, for some, by a gallery or institution
that presents them.

## Open record

- `programmes.csv` — one row per admitted frame. `APE-2026`, `APE-ARCHIVE` and
  `APE-CURRENT` stay separate rows. Access mode is the F2 sentence. When the
  frame has no http(s) source, the source is the earliest accepted row of
  `declared_roster_sizes.csv` for that frame. Operator credits are name, role
  and source. The quote and the snapshot path are not copied.
- `edition_year.csv` — `first_timers` only (first non-staff year in that
  programme). `edition_size` is not written in this table; `editions.csv`
  gives the size of an edition.
- `entry_generation.csv` — field entry generation (R1–R2, five-year bins
  anchored at 2000) by programme.
- `activity_kind_year.csv` — CV-origin activity rows by kind and year.
- `venue_country_period.csv` — those same rows by KR / abroad / unresolved and
  five-year period.
- `record_depth.csv` — P6 levels.
- `institutions.csv` — venues with at least `k` people. `n_artists` is rounded
  to 5. The threshold uses the unrounded count.
- `programme_verdicts.csv` — one row per entry of the programme registry,
  admitted or not, in registry order: `code`, `name_ko`, `name_en`, `decision`,
  `judged_at`, the five recorded reasons (`f1_purpose`, `f2_cohort`,
  `f3_korea`, `f4_roster`, `f5_period`, whitespace collapsed, in the language
  recorded) and their English translations (`…_en`, optional keys of the
  frame's `eligibility` mapping, empty when the registry holds none). The
  eligibility `note` and the frame `notes` are not written: they hold working
  remarks.
- `editions.csv` — one row per programme and edition year that has at least
  one published person on its roster (the editions `stats.json` counts), and
  one row with year `undated` for the roster rows of a programme whose
  membership code carries no year. `n_people` is the distinct published people
  on that roster in any role, rounded to 5, and the token `suppressed` under
  `k` (with `open_roster`: the exact count of every edition). `partial` is `yes` when the registry lists the year under the frame's
  `partial_editions` (the roster was collected from a source that names only
  some participants). `declared_size` and `declared_size_source` are the
  organiser's own number for the edition and the page that states it
  (`roster_size_declared_by_edition`), exact; the number may count teams or
  works. `collected_first` and `collected_last` are the earliest and latest
  collection dates of the edition's roster rows. The table is a group-by of
  the roster facts on programme and year. No per-person source and no source
  host is written.
- `programme_overlap.csv` — `programme_a`, `programme_b`, `n_people`: for
  every pair of admitted programme codes (`programme_a` before `programme_b`
  in code order), the distinct published people with a non-staff roster row
  (R1, `_is_staff`) in both, and one row per programme with the same code
  twice for its own non-staff people. `n_people` is rounded to 5. A row under
  `k` is omitted. With `open_roster` the count is exact and every pair that
  shares at least one person is written. The counts are not additive.

The next three paragraphs describe the request-only roster (`open_roster =
false`). "Exact roster tables" below describes the open roster.

`first_timers` and `entry_generation` are a staff-adjusted group-by of the
published roster. Staff is `_is_staff` (the first non-CV role). A cell under
`k` is omitted. A cell at or above `k` is rounded to 5 with `suppressed` = no.
The share is an integer percent of that programme's entrants (omitted cells
included in the total), or `>=90`. The
token `suppressed` is not written. A build fails when a suppressed cell equals
that group-by (D5 in docs/CAREER.md). The roster facts are not in `open/`, but
the site publishes the same roster, so the check still treats them as data an
attacker holds.

CV kind × year cells under `k` stay the token `suppressed`. That table is not
a group-by of the roster facts.

`programme_overlap.csv` is a staff-adjusted group-by of the same roster and
follows the same convention: a row under `k` is omitted and the token
`suppressed` is not written. `editions.csv` is a group-by of the roster facts
with staff rows counted. An edition under `k` keeps its row, because `partial`,
`declared_size` and the collection dates describe the edition, and its
`n_people` is the token `suppressed`. The D5 check on staff-adjusted cells is
applied to `first_timers` and `entry_generation`, not to `editions.csv`.

### Exact roster tables (`open_roster = true`)

Rule: when `roster_facts.csv` is an open file, the four tables that are
group-bys of it carry exact counts and every cell. Reason: any reader can redo
each of these counts from the open roster facts, so a rounded or withheld cell
would protect nothing and would contradict the exact rows beside it. The
builders take this as one explicit mode (`exact`), set from `open_roster`.

- `editions.csv`: `n_people` is the exact count of every edition. It is never
  rounded and never `suppressed`.
- `programme_overlap.csv`: `n_people` is exact. Every pair that shares at
  least one person is written, also a pair under `k`. The row with the same
  code twice is the exact number of entrants.
- `edition_year.csv` and `entry_generation.csv`: every cell is written, also a
  cell under `k`. `n_people` is exact. `share` is the whole percent of the
  exact count over the programme's exact total, halves rounded up, with no
  `>=90` bound. `suppressed` is `no`.

`activity_kind_year.csv`, `venue_country_period.csv`, `record_depth.csv`,
`institutions.csv` and `stats.json` are the same in both modes. They depend on
CV rows or links, which stay closed, so D1–D5 apply to them as before.

### Shares (D4)

With an open roster the shares of `edition_year.csv` and
`entry_generation.csv` are exact percents (see "Exact roster tables"), and this
section applies to the other three tables.

In all five summary tables (`edition_year.csv`, `entry_generation.csv`,
`activity_kind_year.csv`, `venue_country_period.csv`, `record_depth.csv`) a
`share` is the whole percent of `round_to_5(count)` over
`round_to_5(group total)`, halves rounded up. It is computed from the rounded
counts, so it does not reveal an exact total. Why: a percent of the exact
count over the exact total, printed next to counts rounded to 5, lets a reader
solve for the exact total and then for an omitted cell. Two published cells of
10 and 20 with shares 26 and 50 give a total of 38 and an omitted cell of 9
(mock review of the deposit, 2026-12-14). The `>=90` bound (D3) is still
decided on the exact counts, and a group with an unpublished cell still has
`suppressed` shares. A percent that rounding lifts to 90 or more is written as `>=90` too.
A group whose total rounds to 0 has no percent. This
differs from D4 as docs/CAREER.md states it for the career bundle, where
percentages are computed from unrounded counts.

### `stats.json`

Headline `people` and `cv_rows` in `stats.json` stay exact when they are at
least `k`. `cv_rows_suppressed` is the row mass in unpublished kind × year
cells. `cv_rows_published_rounded` is the sum of the rounded published cells.

The file holds no path of the archive that built it: `ipw` is
`people_weighted` only, and no block names its source file.

`external_coverage` is written only when the research note
(`research/external-coverage/RESULTS.md`) states a population equal to this
build's `people` count. A note with another population describes another build
of the register, and the key is then absent. When the block is written, its
breakdown counts (`people`, `probable`) and class counts are suppressed under
`k` and otherwise rounded to 5, like every table count; a `probable` cell
whose complement is under `k` is suppressed too. The overall count and the
population stay exact. Because the overall count is exact, a breakdown
(`by_team`, `by_korean_name`, `by_programme`, `by_first_year`) in which exactly
one `probable` cell is suppressed would give that cell back by subtraction, so
the whole breakdown is the token `suppressed` (D5).

`judgements` is written only when `[release] judgements_path` is set. The
builder reads that JSON file (relative to the data directory) and writes the
object as it is; `open/README.md` then says that the key holds the counts of
the author's judgements that the data paper reports. Why: those counts are
made outside the package, and a paper should cite them from the deposit. The
build stops when the file is missing, is not a JSON object, or contains in any
key or string value, at any depth, a person id (`GY` or the archive's
`id_prefix`, a hyphen and six digits), a ledger id (the
`LED-` id `giye.ledger` allocates, or an id or `gy_id` of this ledger as an
exact token) or a pseudonym token (`ps` and 32 hex digits).

### Codebook definitions

`CODEBOOK.md` defines the coded values a reader cannot look up elsewhere:
`eligibility` says what `adjacent` means (an admitted strand whose listed works
do not meet the purpose criterion F1 while the other criteria are met;
published, and marked so analyses can treat it separately); `kr_region`
(`institutions.csv`) and `venue_region` (`request/activities.csv`) list the
region tags of `giye.normalize.gazetteer.KR_REGION` with their English names
and `기타` for other Korean regions, and the column beside each (`kr_region_en`,
`venue_region_en`) holds the same value in English (`other` for `기타`);
`access_mode` is kept in the language it was recorded in, with the registry's
translation of that sentence in `access_mode_en`; `operators` is empty when the registry records none; `team`
says a team that a roster lists under one name is one entry. A region tag
without an English name in the builder stops the build.

`activity_kind` (`activity_kind_year.csv` and `request/activities.csv`) lists
every K1 kind with a one-phrase meaning. The list is built from `KINDS` and
`KIND_MEANINGS` in `giye.normalize.kinds`, so it cannot differ from the
vocabulary the software writes; a kind without a meaning stops the build.
`record_depth` (`record_depth.csv` and `request/people.csv`) defines each of
the four P6 levels in one line. `decision` (`programme_verdicts.csv`) says what
each recorded decision means, that the reasons are the registry's record
against F1–F5, and that the English text is a translation.

## Request files

With `open_roster = true` the first two files below are written to `open/` and
are open files; their content and their own checks are the same. `request/`
then holds `people.csv` and `activities.csv`.

- `roster_facts.csv` — one row per published person and admitted roster edition.
  Columns: `gy_id`, `frame_code`, `programme`, `year`, `source_url`,
  `collected_at`, `staff`. `source_url` is the membership row's own http(s) source,
  even when it embeds the person's name; a membership without an http(s)
  source gets the programme's page from the frame registry. `staff` is `1`
  when `_is_staff` is true for that person and edition (R1), else `0`. Why: the
  open entry tables count the first non-staff year, and the roles are in no
  release file, so a recipient could not rebuild those tables without the role
  test's result.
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

The build stops if `open_names` is true (the message points to
`open_roster`), a cell under `k` would carry a value,
a suppressed cell is recoverable from another published aggregate or from a
published total, a suppressed cell equals a staff-adjusted group-by of the
published roster facts (with an open roster those tables are exact and hold no
suppressed cell), `people.csv` or `activities.csv` holds a ledger name,
`gy_id`, URL or title, an open file holds a CV row (`cv:` origin, a CV-only
URL, or a title column), or a person hidden by request appears anywhere in the
release. It also stops when the file named by `judgements_path` is missing, is
not a JSON object, or holds a person id, a ledger id or a pseudonym.

The build also stops when an open file contains a published person's name
token (`name_ko`, `name_en`, each alias, percent-decoded, lower-cased, letters
and digits only; Hangul names of two or more syllables, Latin names of four or
more letters, and the Latin name with its parts reversed). The licence and
citation author lines are the exception, and so are institution and programme
name fields: those are not person names. A single Latin word of four letters in
prose is not treated as a hit, because that token collides with ordinary
English (`date`). The same four letters still fail the build when a URL host
label or path segment equals them. With an open roster the two roster files
are not read by this scan, because published names are their content. Every
other open table and text is scanned in the same way.

With an open roster the CV-row check (`cv:` origin, CV-only URL, title column)
also reads the two roster files. A roster row's own `source_url` is a roster
source, like a programme page, so a CV URL equal to it is not reported. The
columns `gy_id`, `collected_at` and `staff` are those files' own values and are
not compared with titles.

REL-GEO runs last, on the files as written, before the build output is kept:
the build stops when any CSV in `open/` has a column named `gy_id`,
`pseudonym`, `ledger_id`, `name_ko` or `name_en` (the programme's own
`name_ko` and `name_en` on `programmes.csv` and `programme_verdicts.csv` are
the one exception), or when any file in `open/` or `zenodo/open.zenodo.json`
contains a person id: `GY` or the archive's `id_prefix`, a hyphen and six
digits.

With `open_roster = true` REL-GEO allows the columns `gy_id`, `name_ko` and
`name_en` and person ids in `roster_facts.csv` and `roster_names.csv` only.
Every other open file, every open text document and the Zenodo metadata are
checked as above. A `pseudonym` or `ledger_id` column stops the build in the
roster files too. The build also stops when any file in `open/` or the Zenodo
metadata contains a pseudonym token (`ps` and 32 hex digits) or a ledger id of
the form `giye.ledger` allocates (`LED-` and ten hex digits): a pseudonym
beside a `gy_id` or a name would undo the code of the request files. A person
hidden by request appears in no file of either tier in both modes.
