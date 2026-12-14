# SPDX-License-Identifier: AGPL-3.0-only
"""Build the dataset release for a data paper.

What: writes ``<data>/release/<version>/``. ``open/`` is the Zenodo deposit
(admitted programmes, the registry's verdict on every programme, roster
editions, programme overlap, disclosure-controlled aggregates, institutions of
at least ``k`` people, the datasheet, codebook, data-use agreement, citation,
licence, manifest, and copies of the software's rule documents when the build
runs from a checkout that has them). ``request/`` is never deposited: the
author provides it on request under the agreement. ``[release] open_roster``
decides where the roster layer goes. With ``false`` (the default) ``open/``
holds no person-level row and ``request/`` holds every person-level file
(roster facts with ``gy_id`` and source URL, names, pseudonymised people and
activity-channel rows). With ``true`` the roster facts and the names are
written to ``open/``, the four tables counted from them carry exact counts,
and ``request/`` holds the pseudonymised people and activity-channel rows
only. ``zenodo/open.zenodo.json``
is the deposit metadata and is not a file of either tier. ``open/stats.json``
is the count file a paper cites. The pseudonym map is written to
``<data>/work/release/<version>_key.csv``, never inside the release directory.
When ``[release] ipw_path`` is set (a path relative to the data directory),
``request/people.csv`` gains ``cv_weight`` for people with a CV row. The
open record does not carry that weight.

Why: REL-GEO (author decision, 2026-12-14). Names, ``gy_id`` rows and career
rows are personal information of living people. They stay with the author and
are provided directly on request; only non-personal files go to Zenodo. The
same day (evening) the author decided that an archive may open the roster
layer (``open_roster``): the roster rows repeat what the programmes published
and what the public site already shows with names, while the CV-derived rows
combine many published facts into career profiles of living people, so those
stay under the agreement in both modes. Who is included is the same set the
site publishes (``published_ids`` and ``giye.export.privacy``). Aggregates
follow disclosure rules D1–D5 in docs/CAREER.md; with ``open_roster`` the
tables that are group-bys of the open roster file are exact instead.

How to run (the venv interpreter):
  .venv/bin/giye release --config deploy/giye.production.toml --version 2026-10-10

The build raises ``ReleaseError`` (exit 2) when ``[release] open_names`` is
true, a cell under ``k`` would carry a value, a suppressed cell is recoverable
from another published aggregate or from a published total, ``people.csv`` or
``activities.csv`` holds a ledger name, ``gy_id``, URL or title, an open file
holds a CV row, a person hidden by request appears anywhere in the release, an
open file carries a published person's name token, an open file has a
person-level column or a ``GY-000000`` style id (REL-GEO; with ``open_roster``
the two roster files may carry ``gy_id`` and names, and no open file may carry
a pseudonym or a ledger id), or the file named by
``[release] judgements_path`` is missing, is not a JSON object, or holds a
person id, a ledger id or a pseudonym.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import html
import json
import math
import random
import re
import secrets
import shutil
import subprocess
import unicodedata
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

from giye import __version__
from giye.collect.frames import is_admitted
from giye.config import Config, GiyeError, ReleaseSettings
from giye.explore.rim import BIN_WIDTH, STAFF_ROLE, UNDATED, code_year, generation_of
from giye.export.privacy import privacy_for
from giye.ledger.io import read_csv, write_csv, write_text_atomic
from giye.ledger.schemas import split_pipe
from giye.normalize.gazetteer import KR_REGION
from giye.normalize.kinds import KIND_MEANINGS, KINDS
from giye.normalize.rules import load_snippet_classes, published_ids, record_depth


@dataclass(frozen=True)
class _Licence:
    short: str  # how the datasheet and agreement name it
    title: str  # the full name in the LICENSE notice
    verb: str  # "licensed under" or "dedicated to the public domain under"
    legalcode: str
    zenodo: str  # Zenodo's licence id


# Open-tier licences the builder can write. Only these three, because each needs its own notice
# text and Zenodo id; another SPDX id stops the build instead of being written as CC BY 4.0.
_LICENCES = {
    "CC-BY-4.0": _Licence(
        "CC BY 4.0",
        "Creative Commons Attribution 4.0 International License",
        "licensed under",
        "https://creativecommons.org/licenses/by/4.0/legalcode",
        "cc-by-4.0",
    ),
    "CC-BY-NC-4.0": _Licence(
        "CC BY-NC 4.0",
        "Creative Commons Attribution-NonCommercial 4.0 International License",
        "licensed under",
        "https://creativecommons.org/licenses/by-nc/4.0/legalcode",
        "cc-by-nc-4.0",
    ),
    "CC0-1.0": _Licence(
        "CC0 1.0",
        "Creative Commons CC0 1.0 Universal Public Domain Dedication",
        "dedicated to the public domain under",
        "https://creativecommons.org/publicdomain/zero/1.0/legalcode",
        "cc0-1.0",
    ),
}


def _open_licence(settings: ReleaseSettings) -> _Licence:
    try:
        return _LICENCES[settings.licence]
    except KeyError:
        known = ", ".join(sorted(_LICENCES))
        raise ReleaseError(f"[release] licence {settings.licence!r} is not one the builder can write ({known})") from None

# D1–D5. k and the 90% bound are the CAREER.md figures; k is also [release].k.
CONCENTRATION = 0.90
SUPPRESSED = "suppressed"
BOUND = ">=90"
PSEUDONYM_RE = re.compile(r"^ps[0-9a-f]{32}$")
# The same token inside a longer string, and the id ``giye.ledger`` allocates
# (``LED-`` and ten hex digits). Both are searched in the judgements file.
PSEUDONYM_TOKEN_RE = re.compile(r"(?<![0-9A-Za-z])ps[0-9a-f]{32}(?![0-9A-Za-z])")
LEDGER_ID_TOKEN_RE = re.compile(r"(?<![0-9A-Za-z])LED-[0-9a-f]{10}(?![0-9A-Za-z])")
# Any id-shaped token (letters, digits, '-' and '_'), to compare with the archive's own ledger ids.
_ID_TOKEN_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]*")
YEAR_RE = re.compile(r"^\d{4}$")
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
CV_ORIGIN_RE = re.compile(r"cv:\S+")
URL_RE = re.compile(r"https?://", re.IGNORECASE)
# A weight cell is a decimal, so the leak scan can treat it as this column's
# own value. The file from bias.py uses a fixed-point string; that is what is copied.
IPW_WEIGHT_RE = re.compile(r"^(?:\d+\.\d+|\d+)$")
# research/record-depth/BIAS.md, balance section, weighted depth 4: covariates
# whose absolute standardised mean difference stays at or above 0.1. The line
# is a reading aid. The weights were not tuned to clear it. Unweighted, the
# same note reports 22 covariates at or above 0.1.

RULE_IDS = (
    "D1",
    "D2",
    "D3",
    "D4",
    "D5",
    "P6",
    "K1",
    "R1",
    "R2",
    "F2",
    "published_ids",
    "REL-GEO",
)

# Aggregate tables must not grow a column that could hold a person identifier.
AGGREGATE_FORBIDDEN = frozenset(
    {"gy_id", "ledger_id", "name_ko", "name_en", "name", "title", "source_url", "url", "origin", "aliases"}
)

OPEN_FILES = (
    "programmes.csv",
    "edition_year.csv",
    "entry_generation.csv",
    "activity_kind_year.csv",
    "venue_country_period.csv",
    "record_depth.csv",
    "institutions.csv",
    "programme_verdicts.csv",
    "editions.csv",
    "programme_overlap.csv",
)

# Rule documents of the software, copied into open/ under these names when the
# build runs from a checkout that has docs/ (an installed package has none).
# The codebook cites rule ids, and a deposit should carry the text they point at.
RULE_DOCUMENTS = ("RULES.md", "CAREER.md", "EXPLORE.md", "RELEASE.md", "EVALUATION.md")
SOFTWARE_LICENCE = "AGPL-3.0-only"


# REL-GEO: columns that make a row person-level. No open/ CSV may have one, with
# one exception: programmes.csv and programme_verdicts.csv use name_ko and
# name_en for the programme's own name, which is not a person's name.
PERSON_LEVEL_COLUMNS = frozenset({"gy_id", "pseudonym", "ledger_id", "name_ko", "name_en"})
_PROGRAMME_NAME_COLUMNS = {
    "programmes.csv": frozenset({"name_ko", "name_en"}),
    "programme_verdicts.csv": frozenset({"name_ko", "name_en"}),
}
REQUEST_TIER = "provided by the author on request; not deposited"

# The roster layer: who took part in which edition, and under which name. With
# ``[release] open_roster`` these two files are written to open/ and not to request/
# (author decision, 2026-12-14). Why: the rows repeat what the programmes published and what
# the public site already shows with names. people.csv and activities.csv are derived from
# CVs and combine many published facts into career profiles of living people, so they stay
# request-only in both modes.
ROSTER_FILES = ("roster_facts.csv", "roster_names.csv")
# REL-GEO with an open roster: the person-level columns the two roster files may carry.
# ``pseudonym`` and ``ledger_id`` are not among them: the pseudonym is the code of the
# request files, and a pseudonym beside a ``gy_id`` or a name would undo it.
_ROSTER_PERSON_COLUMNS = frozenset({"gy_id", "name_ko", "name_en"})

# Roster-derived tables (editions.csv, programme_overlap.csv, edition_year.csv,
# entry_generation.csv) and the ``exact`` mode of their builders. Rule: when the roster
# facts are an open file, these four tables carry exact counts and every cell; no count is
# rounded, omitted or written as ``suppressed``, and a share is the plain percent. Reason:
# each of these counts is a group-by of open/roster_facts.csv that any reader can redo, so a
# rounded or withheld cell would protect nothing and would contradict the exact rows beside
# it. When the roster facts are request-only, ``exact`` is false and D1, D3 and D4 apply as
# before. The CV and record tables (activity_kind_year.csv, venue_country_period.csv,
# record_depth.csv, institutions.csv, stats.json) depend on CV rows or links, which stay
# closed, so D1–D5 apply to them in both modes.


def _open_file_names(open_roster: bool) -> frozenset[str]:
    """The CSV tables ``open/`` holds: ``OPEN_FILES``, and the roster files with an open roster."""
    return frozenset(OPEN_FILES) | (frozenset(ROSTER_FILES) if open_roster else frozenset())


class ReleaseError(GiyeError):
    """The release would break a disclosure or privacy check. The message is the line."""


@dataclass
class Cell:
    """One aggregate cell before it is written.

    ``status`` is ``publish`` (rounded count), ``suppress`` (no count; D1 or
    D5) or ``bound`` (D3: the group is at least 90% this value, so the exact
    count is not written). ``n_rows`` is set on CV-row tables only.
    """

    n_people: int
    n_rows: int | None = None
    status: str = "publish"
    share: str = ""

    def measure(self, which: str) -> int:
        if which == "people":
            return self.n_people
        if self.n_rows is None:
            raise ReleaseError("a row-count check was applied to a people table")
        return self.n_rows


def quantile_allowed(n_people: int, q: float, k: int) -> bool:
    """D2. True when at least ``k`` people lie on each side of quantile ``q``.

    ``n >= k / min(q, 1-q)``: the median needs 20, the quartiles 40, P10 and
    P90 100, at ``k`` 10. Minimum and maximum are never a quantile here
    (``q`` of 0 or 1 is refused). These release tables publish counts, not
    quantiles; the builder calls this so a quantile cannot be attached later
    without the threshold. The comparison is multiplied through and allows
    ``1e-9`` because ``1 - q`` is not exact in binary, which otherwise refuses
    P90 at exactly 100.
    """
    if q <= 0 or q >= 1:
        return False
    return n_people * min(q, 1.0 - q) + 1e-9 >= k


def round_to_5(n: int) -> int:
    """D4. Nearest multiple of 5.

    An integer is never exactly halfway between two multiples of 5, so this
    does not depend on half-even rounding.
    """
    return int(5 * round(n / 5))


def _round_half_up(value: float) -> int:
    """A percentage to a whole number. Halves go up (away from zero)."""
    return math.floor(value + 0.5)


def rounded_share(n: int, total: int) -> str:
    """D4. Integer percent of the rounded count over the rounded group total, or "".

    Why: counts are published rounded to 5. A percent taken from the exact
    count over the exact total, printed next to those counts, lets a reader
    solve for the exact total and then for a cell the table left out (two
    published cells of 10 and 20 with shares 26 and 50 give a total of 38 and
    an omitted cell of 9). A percent of ``round_to_5(n)`` over
    ``round_to_5(total)`` is a function of numbers that are already rounded,
    so it does not reveal an exact total (mock review of the deposit,
    2026-12-14). A total that rounds to 0 has no percent: the result is ""
    and the caller writes its own token.
    """
    rounded_total = round_to_5(total)
    if rounded_total <= 0:
        return ""
    percent = _round_half_up(100 * round_to_5(n) / rounded_total)
    # Rounding can lift a share under the 90% bound to 90 or more (13 of 15
    # becomes 15 of 15). Such a figure would read as an exact share of a
    # near-whole group, which D3 never prints, so it takes the bound too.
    return BOUND if percent >= 100 * CONCENTRATION else str(percent)


def _primary(cells: dict[tuple, Cell], k: int) -> None:
    """D1. A cell with fewer than ``k`` people is suppressed, not published as a count."""
    for cell in cells.values():
        cell.status = "suppress" if cell.n_people < k else "publish"


def _apply_d3(cells: dict[tuple, Cell], groups: Sequence[tuple[str, list[tuple]]], k: int) -> None:
    """D3. A group that is at least 90% one value does not publish that exact share.

    Complementary cells are suppressed even when they have at least ``k``
    people: leaving them numeric would give the exact split. When the group
    has no complement (everyone is in the one cell), the rounded count stays
    and only the share is replaced by the bound. A dominant cell under ``k``
    is already suppressed and is not relabelled as a bound.
    """
    for unit, ids in groups:
        present = [cells[i] for i in ids]
        total = sum(cell.measure(unit) for cell in present)
        if total <= 0:
            continue
        dominant = max(present, key=lambda cell: (cell.measure(unit), -cell.n_people))
        if dominant.measure(unit) / total < CONCENTRATION or dominant.n_people < k:
            continue
        others = [cell for cell in present if cell is not dominant and cell.measure(unit) > 0]
        dominant.share = BOUND
        if not others:
            continue
        dominant.status = "bound"
        for cell in others:
            cell.status = "suppress"


def _unknowns(cells: Mapping[tuple, Cell], ids: Sequence[tuple]) -> list[tuple]:
    return [i for i in ids if cells[i].status != "publish"]


def _knowns(cells: Mapping[tuple, Cell], ids: Sequence[tuple]) -> list[tuple]:
    return [i for i in ids if cells[i].status == "publish"]


def _smallest(cells: Mapping[tuple, Cell], ids: Sequence[tuple], measure: str) -> tuple:
    return min(ids, key=lambda i: (cells[i].measure(measure), cells[i].n_people, i))


def _sums_match(cells: Mapping[tuple, Cell], left: Sequence[tuple], right: Sequence[tuple], measure: str) -> None:
    """The two partitions have to be the same population, or the check is not about those tables."""
    left_sum = sum(cells[i].measure(measure) for i in left)
    right_sum = sum(cells[i].measure(measure) for i in right)
    if left_sum != right_sum:
        raise ReleaseError(
            f"D5: overlapping tables do not add up ({left_sum} and {right_sum} on {measure})"
        )


def apply_disclosure(
    cells: dict[tuple, Cell],
    groups: Sequence[tuple[str, list[tuple]]],
    pairs: Sequence[tuple[list[tuple], list[tuple], str]],
    totals: Sequence[tuple[list[tuple], str]],
    k: int,
) -> None:
    """D1–D5 for one build of the aggregate cells.

    ``pairs`` are two partitions of one population (first-timers against entry
    generation; CV rows by kind and year against CV rows by country and
    period). ``totals`` are partitions whose sum is published as a headline
    count (record depth sums to the people count). A suppressed cell that is
    the only unknown in such an equation is recoverable, so the smallest
    published cell in that equation is suppressed as well (D5) until every
    equation has either no unknown or at least two. Cells only ever move from
    published to suppressed, so this stops.

    Shares (D4) are written only when every cell of the group is published.
    Otherwise the residual of the shares would recover a suppressed cell. A
    share is computed from the rounded counts (``rounded_share``).
    """
    for _left, _right, measure in pairs:
        _sums_match(cells, _left, _right, measure)
    _primary(cells, k)
    _apply_d3(cells, groups, k)
    guard = 0
    while True:
        guard += 1
        if guard > 100000:
            raise ReleaseError("D5: secondary suppression did not settle")
        victim: tuple | None = None
        for left, right, measure in pairs:
            left_unknown = _unknowns(cells, left)
            right_unknown = _unknowns(cells, right)
            if len(left_unknown) == 1 and not right_unknown and _knowns(cells, right):
                victim = _smallest(cells, _knowns(cells, right), measure)
                break
            if len(right_unknown) == 1 and not left_unknown and _knowns(cells, left):
                victim = _smallest(cells, _knowns(cells, left), measure)
                break
        if victim is None:
            for ids, measure in totals:
                unknown = _unknowns(cells, ids)
                known = _knowns(cells, ids)
                if len(unknown) == 1 and known:
                    victim = _smallest(cells, known, measure)
                    break
        if victim is None:
            break
        cells[victim].status = "suppress"
    for left, right, _measure in pairs:
        left_unknown = _unknowns(cells, left)
        right_unknown = _unknowns(cells, right)
        if (len(left_unknown) == 1 and not right_unknown) or (len(right_unknown) == 1 and not left_unknown):
            raise ReleaseError("D5: a suppressed cell is recoverable from an overlapping table")
    for ids, _measure in totals:
        unknown = _unknowns(cells, ids)
        known = _knowns(cells, ids)
        if len(unknown) == 1 and known:
            raise ReleaseError("D5: a suppressed cell is recoverable from a published total")
    _assign_shares(cells, groups)
    for cell in cells.values():
        if cell.status == "publish" and cell.n_people < k:
            raise ReleaseError("D1: a cell under k would be published")


def _assign_shares(cells: dict[tuple, Cell], groups: Sequence[tuple[str, list[tuple]]]) -> None:
    """D4 shares of one group: ``>=90``, ``suppressed``, or ``rounded_share``.

    The 90% bound (D3) was decided on the exact counts and stays. A group
    with an unpublished cell, or whose total rounds to 0, has no share.
    """
    for unit, ids in groups:
        present = [cells[i] for i in ids]
        incomplete = any(cell.status != "publish" for cell in present)
        total = sum(cell.measure(unit) for cell in present)
        for cell in present:
            if cell.share == BOUND and cell.status == "publish":
                continue
            if cell.status == "bound":
                cell.share = BOUND
            elif incomplete:
                cell.share = SUPPRESSED
            else:
                cell.share = rounded_share(cell.measure(unit), total) or SUPPRESSED


def _show_count(cell: Cell, which: str) -> str:
    """The cell as written. A suppressed or bound cell is never the digit 0."""
    if cell.status == "suppress":
        return SUPPRESSED
    if cell.status == "bound":
        return BOUND
    n = cell.measure(which)
    rounded = round_to_5(n)
    if n > 0 and rounded == 0:
        return SUPPRESSED
    return str(rounded)


def _show_flag(cell: Cell) -> str:
    if cell.status == "suppress":
        return "yes"
    if cell.status == "bound":
        return "bound"
    return "no"


def _show_share(cell: Cell) -> str:
    if cell.share:
        return cell.share
    if cell.status != "publish":
        return SUPPRESSED
    return ""


@dataclass
class _Population:
    """Published people and the roster editions the release is allowed to use."""

    artists: dict[str, dict[str, str]]
    published: set[str]
    # ledger id → admitted membership rows
    memberships: dict[str, list[dict[str, str]]]
    edition_of: object
    roles: dict[tuple[str, str], str]
    frames: dict[str, object]
    admitted_codes: set[str]
    # CV source ids whose rows the release leaves out (ROBOTS-WITHHOLD); empty when the rule is off.
    withheld_cv_sources: frozenset[str] = frozenset()


ROBOTS_REFUSAL = "not fetched (disallowed)"


def _robots_refused_cv_sources(config: Config) -> frozenset[str]:
    """ROBOTS-WITHHOLD: CV sources whose stored copy is at an address robots.txt now disallows.

    A source counts when it has a stored copy (``snapshot_path``), its latest
    pull ended in an error (``last_status`` ``error``), and the latest
    ``cv_pull_failed`` item the puller queued for it says that a parsed
    robots.txt refused the request (``not fetched (disallowed)``). The copy was
    stored by an earlier pull, before the check stopped refused requests or
    before the host changed its rule. An unreachable robots.txt
    (``unreachable_disallowed``) does not count: it says nothing about the
    host's rule. A source that a later pull fetched again has another
    ``last_status`` and is not withheld.
    Why: the register does not fetch what a host's robots.txt disallows, so it
    does not provide rows read from a copy at such an address either.
    """
    latest: dict[str, tuple[str, str]] = {}
    for row in read_csv(config.ledger / "review_queue.csv"):
        if row.get("reason") != "cv_pull_failed":
            continue
        detail = row.get("detail") or ""
        source_id = detail.split(":", 1)[0].strip()
        stamp = row.get("created_at") or ""
        if source_id and (source_id not in latest or stamp >= latest[source_id][0]):
            latest[source_id] = (stamp, detail)
    withheld = set()
    for row in read_csv(config.ledger / "cv_sources.csv"):
        source_id = row.get("source_id") or ""
        if not (row.get("snapshot_path") or "").strip() or (row.get("last_status") or "") != "error":
            continue
        if ROBOTS_REFUSAL in latest.get(source_id, ("", ""))[1]:
            withheld.add(source_id)
    return frozenset(withheld)


def _withheld_cv_row(row: Mapping[str, str], withheld: frozenset[str]) -> bool:
    """True when the row was read from a CV source that ROBOTS-WITHHOLD leaves out."""
    origin = str(row.get("origin") or "")
    return bool(withheld) and origin.startswith("cv:") and origin[len("cv:"):] in withheld


def _load_population(config: Config) -> tuple[_Population, object]:
    """The site's published set, and the privacy object the scans reuse.

    ``published_ids`` already drops ``scope=out``, a missing source, a missing
    collection date, and any status other than empty, ``PUBLISHED`` or
    ``STAGED`` (so ``HIDDEN_BY_REQUEST`` is out). Hidden ledger ids are
    removed again so a merge note that points at a hidden person cannot leak
    back in.
    """
    from giye.config import checked_frames
    from giye.normalize.rules import admitted_memberships
    from giye.publish.snapshot import _edition_resolver, _frames_document

    privacy = privacy_for(config)
    registry = checked_frames(config)
    frame_rows = list(_frames_document(config.frames).get("frames") or [])
    decisions = {frame.code: frame.eligibility.decision for frame in registry.frames}
    edition_of = _edition_resolver(frame_rows, config.field_config)
    artists = {row["ledger_id"]: row for row in read_csv(config.ledger / "artists.csv") if row.get("ledger_id")}
    # The same call the site build makes, so a person cannot be in the release and not on the site.
    published = published_ids(
        list(artists.values()),
        read_csv(config.ledger / "frame_membership.csv"),
        read_csv(config.ledger / "scope.csv"),
        frame_rows,
        edition_of,
        decisions,
    )
    published -= privacy.hidden_ids
    published = {ledger_id for ledger_id in published if artists.get(ledger_id, {}).get("status") != "HIDDEN_BY_REQUEST"}
    admitted = admitted_memberships(read_csv(config.ledger / "frame_membership.csv"), decisions, edition_of)
    by_person: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in admitted:
        if row.get("ledger_id") in published:
            by_person[row["ledger_id"]].append(row)
    roles: dict[tuple[str, str], str] = {}
    for row in read_csv(config.ledger / "activities.csv"):
        origin = row.get("origin") or ""
        if row.get("role") and origin and not origin.startswith("cv:"):
            roles.setdefault((row.get("ledger_id") or "", origin), row["role"])
    frames = {frame.code: frame for frame in registry.frames}
    admitted_codes = {code for code, frame in frames.items() if is_admitted(frame.eligibility.decision)}
    population = _Population(
        artists=artists,
        published=published,
        memberships=by_person,
        edition_of=edition_of,
        roles=roles,
        frames=frames,
        admitted_codes=admitted_codes,
    )
    return population, privacy


def _resolve(population: _Population, frame_code: str) -> tuple[str, str]:
    """Membership code → ``(programme code, year or "")``."""
    resolved = population.edition_of(frame_code)  # type: ignore[operator]
    if resolved:
        programme, year = resolved
        return str(programme), str(year or "")
    year = code_year(frame_code)
    programme = re.sub(r"-\d{4}$", "", frame_code)
    return programme, str(year) if year is not None else ""


def _is_staff(population: _Population, ledger_id: str, frame_code: str) -> bool:
    """R1. Running or judging an edition is not entering it. The role test is the rim's."""
    role = population.roles.get((ledger_id, frame_code), "")
    return bool(role and STAFF_ROLE.search(role))


def _period(year: str) -> str:
    if not YEAR_RE.fullmatch(year or ""):
        return "undated"
    _code, start = generation_of(int(year))
    return f"{start}-{start + BIN_WIDTH - 1}"


def _country_group(country: str) -> str:
    if not (country or "").strip():
        return "unresolved"
    if country.strip().upper() == "KR":
        return "KR"
    return "abroad"


def _depths(config: Config, population: _Population) -> dict[str, str]:
    """P6 level for every published person. The processed attribute wins when it is there.

    A person the attribute table missed is computed with the same function the
    normaliser uses, so the record-depth table still partitions the release.
    The evidence string is not kept: it names source ids.
    """
    attributes = read_csv(config.processed / "artist_attributes.csv")
    found = {
        row["ledger_id"]: row["value"]
        for row in attributes
        if row.get("field") == "record_depth" and row.get("ledger_id") in population.published
    }
    missing = population.published - set(found)
    if not missing:
        return found
    by_artist: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in read_csv(config.ledger / "activities.csv"):
        if row.get("ledger_id") in missing:
            by_artist[row["ledger_id"]].append(row)
    links: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in read_csv(config.ledger / "links.csv"):
        if row.get("ledger_id") in missing:
            links[row["ledger_id"]].append(row)
    sources: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in read_csv(config.ledger / "cv_sources.csv"):
        if row.get("ledger_id") in missing:
            sources[row["ledger_id"]].append(row)
    mediums: dict[str, list[str]] = defaultdict(list)
    for row in attributes:
        if row.get("field") == "medium" and row.get("ledger_id") in missing and row.get("value"):
            mediums[row["ledger_id"]].append(row["value"])
    snippet_path = config.work / "tendency" / "snippets.jsonl"
    snippets = load_snippet_classes(snippet_path) if snippet_path.is_file() else {}
    for ledger_id in sorted(missing):
        value, _evidence = record_depth(
            activities=by_artist.get(ledger_id, []),
            links=links.get(ledger_id, []),
            cv_sources=sources.get(ledger_id, []),
            medium_values=mediums.get(ledger_id, []),
            snippet_classes=snippets.get(ledger_id, []),
            memberships=[row.get("frame_code") or "" for row in population.memberships.get(ledger_id, [])],
        )
        found[ledger_id] = value
    return found


def _alnum_norm(value: str) -> str:
    """Percent-decode, lower-case, and keep letters and digits. The open name scan's normalisation."""
    text = unquote(unicodedata.normalize("NFC", value or ""))
    return "".join(character for character in text.lower() if character.isalnum())


def _hangul_syllables(value: str) -> int:
    """Hangul syllable blocks in ``value``. One precomposed block is one syllable."""
    text = unicodedata.normalize("NFC", value or "")
    return sum(1 for character in text if "\uac00" <= character <= "\ud7a3")


def _latin_letters(token: str) -> int:
    return sum(1 for character in token if "a" <= character <= "z")


def name_tokens(raw: str) -> set[str]:
    """Normalised forms of one name that the open name scan looks for.

    A Hangul name of two or more syllables, and a Latin name of four or more
    letters after normalisation. The Latin name is also taken with its
    whitespace-separated parts reversed, so a slug ``kim-haneul`` meets
    ``Haneul Kim``.
    """
    raw = (raw or "").strip()
    if not raw:
        return set()
    token = _alnum_norm(raw)
    found: set[str] = set()
    if _hangul_syllables(raw) >= 2 and token:
        found.add(token)
    if _latin_letters(token) >= 4:
        found.add(token)
        parts = raw.split()
        if len(parts) >= 2:
            reversed_name = _alnum_norm(" ".join(reversed(parts)))
            if _latin_letters(reversed_name) >= 4:
                found.add(reversed_name)
    return found


def _person_name_tokens(artist: Mapping[str, str]) -> set[str]:
    found: set[str] = set()
    for raw in (artist.get("name_ko"), artist.get("name_en"), *split_pipe(artist.get("aliases"))):
        found |= name_tokens(raw or "")
    return found


# A slash or a dot splits a URL. A hyphen or underscore does not: ``kim-haneul`` is one name.
_COMPONENT_RE = re.compile(r"[0-9a-z\uac00-\ud7a3_-]+")
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s)>\"]+")
def _author_credit_re(given: str, family: str, repository_url: str) -> re.Pattern[str]:
    """Lines that name the configured creator, not a person on the roster.

    ``family-names`` and ``given-names`` are Citation File Format keys. The
    given name, family name and repository URL come from ``[release]``.
    """
    parts = [r"family-names\s*:", r"given-names\s*:"]
    for value in (given, family, repository_url):
        text = (value or "").strip()
        if not text:
            continue
        parts.append(re.escape(text))
        if "://" in text:
            bare = text.split("://", 1)[1]
            if bare:
                parts.append(re.escape(bare))
    return re.compile("|".join(parts), re.IGNORECASE)


def _url_components(url: str) -> set[str]:
    """Host labels and path segments with hyphens and underscores removed.

    ``program/art`` stays two pieces, so it does not become ``mart``.
    ``kim-haneul`` is one piece.
    """
    text = unquote(unicodedata.normalize("NFC", url or "")).lower()
    found = set()
    for part in _COMPONENT_RE.findall(text):
        token = "".join(character for character in part if character.isalnum())
        if token:
            found.add(token)
    return found


def _prose_forms(value: str) -> set[str]:
    """Word spans that can equal a whole name token.

    A single Latin word of four letters is not a span. That token collides
    with ordinary English in the datasheet: one published name normalises to
    ``date``. A longer word, a Hangul word of two or more syllables, and a
    span of up to six adjacent words are included. A URL host label or path
    segment of four Latin letters is still a hit (``_url_components``).
    """
    words = re.findall(r"[0-9A-Za-z\uac00-\ud7a3]+", unicodedata.normalize("NFC", value or ""))
    norms = [token for token in (_alnum_norm(word) for word in words) if token]
    forms: set[str] = set()
    for index, token in enumerate(norms):
        if _latin_letters(token) >= 5 or _hangul_syllables(token) >= 2:
            forms.add(token)
        joined = token
        for nxt in norms[index + 1 : index + 6]:
            joined += nxt
            forms.add(joined)
    return forms


def _open_value_forms(value: str) -> set[str]:
    """Normalised pieces of one open cell or document in which a name token can sit."""
    if (value or "").lower().startswith(("http://", "https://")):
        return _url_components(value)
    forms = _prose_forms(value)
    for url in _URL_IN_TEXT_RE.findall(value or ""):
        forms.update(_url_components(url))
    return forms


def _strip_author_credit(text: str, pattern: re.Pattern[str]) -> str:
    """Drop citation lines. The configured creator is the one name the open record may show."""
    kept = [line for line in text.splitlines() if not pattern.search(line)]
    return "\n".join(kept)


# Institution and programme name fields are not person names.
_OPEN_NAME_SKIP = {
    "programmes.csv": frozenset({"name_ko", "name_en", "operators"}),
    # The programme's name and the registry's reasons about the programme. The reasons name
    # institutions (one admitted programme's host is named after a person in the register) and use
    # ordinary nouns that are also the names of teams, so a token match there says nothing about a
    # person. The eligibility ``note`` and the frame ``notes``, where a person can be discussed, are
    # never written.
    "programme_verdicts.csv": frozenset(
        {
            "name_ko",
            "name_en",
            *(f"{field}{suffix}" for field in ("f1_purpose", "f2_cohort", "f3_korea", "f4_roster", "f5_period") for suffix in ("", "_en")),
        }
    ),
    "institutions.csv": frozenset({"name", "aliases"}),
}


def open_name_leaks(
    tables: Mapping[str, tuple[list[str], list[dict[str, str]]]],
    texts: Mapping[str, str],
    tokens: set[str],
    *,
    creator_given: str = "",
    creator_family: str = "",
    repository_url: str = "",
) -> list[str]:
    """Reasons an open file carries a published name token. Empty means clear.

    The token is ``name_tokens``. A URL hits when a host label or a path
    segment equals a token. Prose hits when a word span equals a token.
    Substring search on the whole file is not used: a programme page can
    contain a four-letter name (``apecamp`` contains ``camp``), and the
    datasheet's word ``date`` is itself a normalised name.
    The licence and citation author lines are not hits, and neither are
    institution or programme name fields.
    """
    if not tokens:
        return []
    reasons = []
    credit = _author_credit_re(creator_given, creator_family, repository_url)
    for filename, (columns, rows) in tables.items():
        skipped = _OPEN_NAME_SKIP.get(filename, frozenset())
        for column in columns:
            if column in skipped:
                continue
            for row in rows:
                if _open_value_forms(row.get(column) or "") & tokens:
                    reasons.append(f"open/{filename} column {column} contains a published name")
                    break
    for filename, text in texts.items():
        if _open_value_forms(_strip_author_credit(text, credit)) & tokens:
            reasons.append(f"open/{filename} contains a published name")
    return reasons


def _roster_facts(population: _Population) -> tuple[list[str], list[dict[str, str]]]:
    """One row per published person and admitted roster edition.

    The file goes to ``request/``, or to ``open/`` with ``[release] open_roster``.

    ``source_url`` is the membership row's own source. When it is not
    http(s), the frame registry's page is used instead. A per-person URL that
    embeds a name stays: request-only, the file is not deposited (REL-GEO);
    open, the names are deposited beside it in ``roster_names.csv``.

    ``staff`` is the result of the role test (R1, ``_is_staff``) for that
    person and edition. The open entry tables count the first non-staff year,
    and the roles are not in any release file, so a recipient could not
    rebuild those tables without this column.
    """
    fields = ["gy_id", "frame_code", "programme", "year", "source_url", "collected_at", "staff"]
    rows: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for ledger_id in sorted(population.published):
        artist = population.artists[ledger_id]
        for mem in sorted(population.memberships.get(ledger_id, []), key=lambda row: row.get("frame_code") or ""):
            frame_code = mem.get("frame_code") or ""
            if (ledger_id, frame_code) in seen:
                continue
            seen.add((ledger_id, frame_code))
            programme, year = _resolve(population, frame_code)
            source = (mem.get("source_url") or "").strip()
            if not source.startswith("http"):
                frame = population.frames.get(programme)
                source = getattr(frame, "source_url", "") if frame else ""
            collected = (mem.get("collected_at") or artist.get("collected_at") or "").strip()
            rows.append(
                {
                    "gy_id": artist.get("gy_id") or "",
                    "frame_code": frame_code,
                    "programme": programme,
                    "year": year,
                    "source_url": source,
                    "collected_at": collected,
                    "staff": "1" if _is_staff(population, ledger_id, frame_code) else "0",
                }
            )
    rows.sort(key=lambda row: (row["gy_id"], row["frame_code"]))
    return fields, rows


def _declared_http_source(config: Config, code: str) -> str:
    """Earliest accepted http(s) source in ``declared_roster_sizes.csv`` for ``code``.

    Earliest is the edition string in ascending order. A row that is not
    ``accepted``, or whose source is not http(s), is not a candidate. The
    quote and the snapshot path on that file are not read.
    """
    path = config.work / "declared_roster_sizes.csv"
    if not path.is_file():
        return ""
    chosen_edition: str | None = None
    chosen = ""
    for row in read_csv(path):
        if (row.get("status") or "").strip() != "accepted":
            continue
        if (row.get("frame") or "").strip() != code:
            continue
        url = (row.get("source_url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        edition = (row.get("edition") or "").strip()
        if chosen_edition is None or edition < chosen_edition:
            chosen_edition = edition
            chosen = url
    return chosen


def _programmes(population: _Population, config: Config) -> tuple[list[str], list[dict[str, str]]]:
    """One row per admitted frame. Access mode is the recorded F2 sentence.

    Frames that share a stem stay separate rows. The operator quote and the
    snapshot path stay out: the path is a local file, and the quote is page
    text that can name participants. The credit is the name, the role and the
    http(s) source the registry already checked. When the frame's own source
    is not http(s), the earliest accepted declared-roster source is used.
    """
    fields = [
        "code",
        "name_ko",
        "name_en",
        "years_covered",
        "access_mode",
        "access_mode_en",
        "eligibility",
        "source_url",
        "operators",
    ]
    rows: list[dict[str, str]] = []
    for code in sorted(population.admitted_codes):
        frame = population.frames[code]
        credits = []
        for operator in frame.operators:  # type: ignore[attr-defined]
            parts = [operator.name_ko, operator.name_en, operator.role, operator.source_url]
            credits.append(" / ".join(part for part in parts if part))
        rows.append(
            {
                "code": code,
                "name_ko": frame.name_ko,  # type: ignore[attr-defined]
                "name_en": frame.name_en,  # type: ignore[attr-defined]
                "years_covered": frame.years_covered,  # type: ignore[attr-defined]
                "access_mode": " ".join((frame.eligibility.f2_cohort or "").split()),  # type: ignore[attr-defined]
                # The registry's own translation of that sentence; empty when it holds none.
                "access_mode_en": " ".join((frame.eligibility.f2_cohort_en or "").split()),  # type: ignore[attr-defined]
                "eligibility": frame.eligibility.decision,  # type: ignore[attr-defined]
                "source_url": _programme_source(frame, code, config),
                "operators": " | ".join(credits),
            }
        )
    return fields, rows


# Column of programme_verdicts.csv → attribute of the recorded judgement. The
# F3 column keeps the registry's own key (``f3_korea``); the loader stores that
# sentence as ``f3_territory``.
_VERDICT_REASONS = (
    ("f1_purpose", "f1_purpose"),
    ("f2_cohort", "f2_cohort"),
    ("f3_korea", "f3_territory"),
    ("f4_roster", "f4_roster"),
    ("f5_period", "f5_period"),
)
VERDICT_FIELDS = [
    "code",
    "name_ko",
    "name_en",
    "decision",
    "judged_at",
    *(column for column, _attribute in _VERDICT_REASONS),
    *(f"{column}_en" for column, _attribute in _VERDICT_REASONS),
]
EDITION_FIELDS = [
    "programme",
    "year",
    "n_people",
    "partial",
    "declared_size",
    "declared_size_source",
    "collected_first",
    "collected_last",
]
OVERLAP_FIELDS = ["programme_a", "programme_b", "n_people"]
UNDATED_EDITION = "undated"
_DATE_PREFIX_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _one_line(value: str) -> str:
    """Whitespace collapsed, the way ``access_mode`` is written: a YAML block keeps its line breaks."""
    return " ".join((value or "").split())


def _programme_verdicts(population: _Population) -> list[dict[str, str]]:
    """One row per entry of the programme registry, admitted or not, in registry order.

    Why: ``programmes.csv`` lists only what was admitted, so a reader could
    not see which programmes were examined and turned down, or why. The
    reasons are the registry's record against F1–F5 in the language recorded,
    and beside them the English translation when the registry has one
    (``f1_purpose_en`` … in ``frames.yml``; empty otherwise).

    The eligibility ``note`` and the frame ``notes`` are not written: they
    hold working remarks, not the recorded judgement.
    """
    rows = []
    # ``population.frames`` was filled from the registry in file order, and a dict keeps it.
    for code, frame in population.frames.items():
        eligibility = frame.eligibility  # type: ignore[attr-defined]
        row = {
            "code": code,
            "name_ko": frame.name_ko,  # type: ignore[attr-defined]
            "name_en": frame.name_en,  # type: ignore[attr-defined]
            "decision": eligibility.decision,
            "judged_at": _one_line(eligibility.judged_at),
        }
        for column, attribute in _VERDICT_REASONS:
            row[column] = _one_line(getattr(eligibility, attribute))
            row[f"{column}_en"] = _one_line(getattr(eligibility, f"{attribute}_en"))
        rows.append(row)
    return rows


def _rounded_or_suppressed(n: int, k: int) -> str:
    """D1 and D4 for one count that keeps its row: ``suppressed`` under ``k``, else rounded to 5.

    A count that rounds to 0 is ``suppressed`` too, as in ``_show_count``: no
    cell says 0 when somebody is in it (it can happen only at ``k`` under 3).
    """
    rounded = round_to_5(n)
    if n < k or (n > 0 and rounded == 0):
        return SUPPRESSED
    return str(rounded)


def _editions(
    population: _Population, roster: Sequence[Mapping[str, str]], k: int, *, exact: bool = False
) -> list[dict[str, str]]:
    """One row per roster edition: a group-by of the roster facts on programme and year.

    An edition is what ``stats["editions"]`` counts, a (programme, year) pair
    of the roster facts. Roster rows whose membership code carries no year
    form one more row per programme with year ``undated``, the same word the
    entry tables use, so every roster row is in exactly one row here.

    ``n_people`` counts everyone on the roster of that edition, whatever
    their role (staff rows included). ``partial`` is the registry's statement
    that the edition's source names only some participants
    (``partial_editions``). ``declared_size`` is the number the organiser
    announced for the edition (``roster_size_declared_by_edition``), exact
    because it is the organiser's own published figure, with the page that
    states it. The collection dates are the earliest and latest
    ``collected_at`` of the edition's roster rows.

    Each row describes an edition, not a person: no per-person source URL and
    no source host is written. An edition under ``k`` keeps its row, because
    the other columns are facts about the edition, and its count is the token
    ``suppressed``.

    ``exact`` (the roster facts are an open file; see the rule above
    ``_open_file_names``): ``n_people`` is the exact count of every edition,
    never rounded and never ``suppressed``.
    """
    people: dict[tuple[str, str], set[str]] = defaultdict(set)
    dates: dict[tuple[str, str], list[str]] = defaultdict(list)
    for row in roster:
        key = (row.get("programme") or "", row.get("year") or UNDATED_EDITION)
        people[key].add(row.get("gy_id") or "")
        # A timestamp is cut to its date; a value in another form is not a date this table can order.
        found = _DATE_PREFIX_RE.match((row.get("collected_at") or "").strip())
        if found:
            dates[key].append(found.group(0))
    rows = []
    for (programme, year), members in sorted(people.items()):
        frame = population.frames.get(programme)
        declared = frame.declared_size(year) if frame is not None else None  # type: ignore[attr-defined]
        partial = frame is not None and year in frame.partial_editions  # type: ignore[attr-defined]
        collected = dates.get((programme, year), [])
        rows.append(
            {
                "programme": programme,
                "year": year,
                "n_people": str(len(members)) if exact else _rounded_or_suppressed(len(members), k),
                "partial": "yes" if partial else "no",
                "declared_size": str(declared.size) if declared is not None else "",
                "declared_size_source": declared.source if declared is not None else "",
                "collected_first": min(collected) if collected else "",
                "collected_last": max(collected) if collected else "",
            }
        )
    return rows


def _programme_overlap(population: _Population, k: int, *, exact: bool = False) -> list[dict[str, str]]:
    """People who entered both of two admitted programmes, and each programme's own entrants.

    Entering is a non-staff roster row (R1, ``_is_staff``), the same test the
    entry tables use, so the row where both codes are the same is the number
    of entrants those tables divide by. A pair is written once, with the
    codes in ascending order.

    A count under ``k`` is left out, never written as ``suppressed``: the
    convention of the entry tables, which are group-bys of the same roster. A
    count that rounds to 0 is left out too (possible only at ``k`` under 3).

    ``exact`` (the roster facts are an open file; see the rule above
    ``_open_file_names``): every pair with at least one shared person is
    written with its exact count, and the row with the same code twice is the
    exact number of entrants. A pair that shares nobody has no row.
    """
    entrants: dict[str, set[str]] = defaultdict(set)
    for ledger_id in population.published:
        for mem in population.memberships.get(ledger_id, []):
            frame_code = mem.get("frame_code") or ""
            if _is_staff(population, ledger_id, frame_code):
                continue
            programme, _year = _resolve(population, frame_code)
            if programme in population.admitted_codes:
                entrants[programme].add(ledger_id)
    codes = sorted(population.admitted_codes)
    rows = []
    for index, first in enumerate(codes):
        for second in codes[index:]:
            n_people = len(entrants[first] & entrants[second])
            if exact:
                if n_people > 0:
                    rows.append({"programme_a": first, "programme_b": second, "n_people": str(n_people)})
                continue
            rounded = round_to_5(n_people)
            if n_people < k or rounded == 0:
                continue
            rows.append({"programme_a": first, "programme_b": second, "n_people": str(rounded)})
    return rows


def _source_checkout_docs() -> Path | None:
    """``docs/`` of the checkout this package runs from, or None for an installed copy.

    A checkout is ``<root>/src/giye`` with ``<root>/docs`` beside ``src``. An
    installed package sits in ``site-packages`` and ships no documents, so the
    parent directory's name is the test: a ``docs`` directory that merely
    happens to sit two levels above some other install is not read.
    """
    package = Path(__file__).resolve().parents[1]
    if package.parent.name != "src":
        return None
    docs = package.parent.parent / "docs"
    return docs if docs.is_dir() else None


def _rule_documents() -> tuple[dict[str, bytes], list[str]]:
    """Bytes of the rule documents that exist, and the names of those that do not.

    The bytes are read once, so the copy that is scanned is the copy that is
    written. A missing document is skipped and named in the manifest note.
    """
    docs = _source_checkout_docs()
    found: dict[str, bytes] = {}
    missing: list[str] = []
    for name in RULE_DOCUMENTS:
        path = docs / name if docs is not None else None
        if path is not None and path.is_file():
            found[name] = path.read_bytes()
        else:
            missing.append(name)
    return found, missing


def _name_list(names: Sequence[str]) -> str:
    """``a``, ``a and b`` or ``a, b and c``, each name in backticks."""
    quoted = [f"`{name}`" for name in names]
    if len(quoted) <= 1:
        return "".join(quoted)
    return ", ".join(quoted[:-1]) + " and " + quoted[-1]


def _programme_source(frame: object, code: str, config: Config) -> str:
    """The frame page when it is http(s); otherwise the earliest accepted declared source."""
    source = (getattr(frame, "source_url", "") or "").strip()
    if source.startswith(("http://", "https://")):
        return source
    fallback = _declared_http_source(config, code)
    return fallback or source


def _staff_shares(cells: dict[tuple, Cell], programme_index: int, *, exact: bool = False) -> None:
    """Share of the full staff-adjusted group, including cells that will be omitted.

    The denominator is every entrant in the programme, so an omitted cell under
    ``k`` does not inflate the published percent. A cell that is at least 90%
    of that group (on the exact counts, D3) is ``>=90``. Anything else kept is
    ``rounded_share``: the rounded count over that total rounded to 5, so the
    percent does not give away the exact total or the omitted cells. A total
    that rounds to 0 leaves the share empty; no such cell reaches the file at
    ``k`` of 3 or more.

    ``exact`` (the roster facts are an open file; see the rule above
    ``_open_file_names``): the share is the whole percent of the exact count
    over the exact total, halves up, with no ``>=90`` bound. The counts
    beside it are exact, so the percent gives away nothing they do not.
    """
    grouped: dict[str, list[Cell]] = defaultdict(list)
    for key, cell in cells.items():
        grouped[str(key[programme_index])].append(cell)
    for group in grouped.values():
        total = sum(cell.n_people for cell in group)
        if total <= 0:
            continue
        for cell in group:
            if exact:
                cell.share = str(_round_half_up(100 * cell.n_people / total))
            elif cell.n_people / total >= CONCENTRATION:
                cell.share = BOUND
            else:
                cell.share = rounded_share(cell.n_people, total)


def _staff_row(cell: Cell, k: int, *, exact: bool = False) -> dict[str, str] | None:
    """Omit a staff-adjusted cell under ``k``. Publish ``round_to_5`` otherwise.

    ``apply_disclosure`` is not used. It would store ``suppress`` on this
    group-by, and a suppressed cell would equal a count ``roster_facts``
    already shows. With a request-only roster ``roster_facts`` is not in
    ``open/``, but the site publishes the same rows, so it stays the
    auxiliary data this check assumes an attacker holds.

    ``exact`` (the roster facts are an open file; see the rule above
    ``_open_file_names``): no cell is omitted and the count is written as it
    is.
    """
    if cell.n_people < k and not exact:
        return None
    if cell.status == "suppress" or cell.share == SUPPRESSED:
        raise ReleaseError("D5: a suppressed cell equals a staff-adjusted group-by of published roster_facts")
    count = cell.n_people if exact else round_to_5(cell.n_people)
    return {"n_people": str(count), "share": cell.share, "suppressed": "no"}


def _assert_no_suppressed_staff_rows(rows: Sequence[dict[str, str]]) -> None:
    """D5. These rows are the staff-adjusted group-by. ``suppressed`` must not appear."""
    for row in rows:
        if row.get("suppressed") != "no" or SUPPRESSED in row.values():
            raise ReleaseError("D5: a suppressed cell equals a staff-adjusted group-by of published roster_facts")


def _entrant_tables(
    population: _Population, k: int, *, exact: bool = False
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """First-timers and entry generation. Edition size is not written.

    Edition size repeats a count of ``roster_facts`` (staff included), so the
    measure is omitted entirely, including cells already at or above ``k``.

    Both written tables are a staff-adjusted group-by. Staff is ``_is_staff``
    (the first non-CV role). A cell under ``k`` is left out. A cell at or
    above ``k`` is rounded to 5 with ``suppressed`` = no, including a cell a
    secondary-suppression pass would have labelled ``suppressed``.

    Entry generation is the rim's (R1–R2): the earliest non-staff roster year
    across programmes, in five-year bins anchored at 2000. Each person is
    counted once per programme they entered (a non-staff edition), in that
    one field-entry bin. First-timers partition the same people by the first
    non-staff year of that programme.

    ``exact`` (the roster facts are an open file; see the rule above
    ``_open_file_names``): every cell is written, also one under ``k``, with
    its exact count, the plain percent of the programme's entrants as its
    share, and ``suppressed`` = no.
    """
    first_people: dict[tuple[str, str], set[str]] = defaultdict(set)
    gen_people: dict[tuple[str, str], set[str]] = defaultdict(set)
    for ledger_id in population.published:
        dated_nonstaff: list[int] = []
        by_programme: dict[str, list[str]] = defaultdict(list)
        for mem in population.memberships.get(ledger_id, []):
            frame_code = mem.get("frame_code") or ""
            programme, year = _resolve(population, frame_code)
            if _is_staff(population, ledger_id, frame_code):
                continue
            if programme:
                by_programme[programme].append(year)
            if YEAR_RE.fullmatch(year):
                dated_nonstaff.append(int(year))
        if not by_programme:
            continue
        if dated_nonstaff:
            generation = generation_of(min(dated_nonstaff))[0]
        else:
            generation = UNDATED
        for programme, years in by_programme.items():
            dated = [int(year) for year in years if YEAR_RE.fullmatch(year)]
            entry = str(min(dated)) if dated else "undated"
            first_people[(programme, entry)].add(ledger_id)
            gen_people[(programme, generation)].add(ledger_id)
    first_cells = {
        ("first_timers", programme, year): Cell(n_people=len(people))
        for (programme, year), people in first_people.items()
    }
    gen_cells = {
        (programme, generation): Cell(n_people=len(people)) for (programme, generation), people in gen_people.items()
    }
    _staff_shares(first_cells, 1, exact=exact)
    _staff_shares(gen_cells, 0, exact=exact)
    edition_rows = _measure_rows(first_cells, k, exact=exact)
    gen_rows = []
    for (programme, generation), cell in sorted(gen_cells.items()):
        written = _staff_row(cell, k, exact=exact)
        if written is None:
            continue
        gen_rows.append({"programme": programme, "generation": generation, **written})
    _assert_no_suppressed_staff_rows([*edition_rows, *gen_rows])
    return edition_rows, gen_rows


def _measure_rows(first_cells: dict[tuple, Cell], k: int, *, exact: bool = False) -> list[dict[str, str]]:
    """``first_timers`` only. ``edition_size`` is skipped: it repeats ``roster_facts``."""
    rows = []
    for (_measure, programme, year), cell in sorted(first_cells.items(), key=lambda item: (item[0][1], item[0][2])):
        written = _staff_row(cell, k, exact=exact)
        if written is None:
            continue
        rows.append({"programme": programme, "year": year, "measure": "first_timers", **written})
    return rows


def _kept_cv_row(row: Mapping[str, str], withheld: frozenset[str] = frozenset()) -> bool:
    """A CV activity row the open tables and ``cv_weight`` both count.

    ``origin`` starts with ``cv:``, the channel is ``activity``, the source is
    not withheld (``_withheld_cv_row``), and ``publishable`` is not ``no``. A
    missing ``publishable`` is kept, the same rule as ``_publishable_dropped``.
    """
    if not str(row.get("origin") or "").startswith("cv:"):
        return False
    if _withheld_cv_row(row, withheld):
        return False
    if (row.get("activity_channel") or "") != "activity":
        return False
    return not _publishable_dropped(row)


def _publishable_dropped(row: Mapping[str, str]) -> bool:
    """True when ``publishable`` is ``no``.

    A missing or blank value is not treated as ``no``. The open CV tables and
    ``request/activities.csv`` both call this, so they drop the same rows
    and keep a missing value the same way.
    """
    return (row.get("publishable") or "").strip().lower() == "no"


def _cv_tables(
    config: Config, population: _Population, k: int
) -> tuple[list[dict[str, str]], list[dict[str, str]], dict[tuple, Cell], dict[tuple, Cell], dict[str, tuple[int, int]]]:
    """CV-origin activity rows: kind × year, and country group × five-year period.

    A row is kept when ``origin`` starts with ``cv:``, ``activity_channel`` is
    ``activity``, and ``publishable`` is not ``no`` (``_publishable_dropped``).
    Background and hidden channels are not in these counts. Both tables count
    the same rows (``n_rows`` adds up). ``n_people`` does not: one person can
    have several kinds and both a domestic and an abroad row.
    """
    kind_people: dict[tuple[str, str], set[str]] = defaultdict(set)
    kind_rows: dict[tuple[str, str], int] = defaultdict(int)
    country_people: dict[tuple[str, str], set[str]] = defaultdict(set)
    country_rows: dict[tuple[str, str], int] = defaultdict(int)
    kind_people_all: dict[str, set[str]] = defaultdict(set)
    kind_rows_all: dict[str, int] = defaultdict(int)
    cv_people: set[str] = set()
    for row in read_csv(config.processed / "activities.csv"):
        if not _kept_cv_row(row, population.withheld_cv_sources):
            continue
        ledger_id = row.get("ledger_id") or ""
        if ledger_id not in population.published:
            continue
        cv_people.add(ledger_id)
        year = row.get("year") or ""
        year_key = year if YEAR_RE.fullmatch(year) else "undated"
        kind = row.get("activity_kind") or "unresolved"
        bucket = _country_group(row.get("venue_country") or "")
        period = _period(year_key if year_key != "undated" else "")
        kind_people[(kind, year_key)].add(ledger_id)
        kind_rows[(kind, year_key)] += 1
        country_people[(bucket, period)].add(ledger_id)
        country_rows[(bucket, period)] += 1
        kind_people_all[kind].add(ledger_id)
        kind_rows_all[kind] += 1
    kind_cells = {
        key: Cell(n_people=len(kind_people[key]), n_rows=kind_rows[key]) for key in kind_rows
    }
    country_cells = {
        key: Cell(n_people=len(country_people[key]), n_rows=country_rows[key]) for key in country_rows
    }
    groups: list[tuple[str, list[tuple]]] = []
    years = sorted({key[1] for key in kind_cells})
    for year in years:
        groups.append(("rows", [key for key in kind_cells if key[1] == year]))
    periods = sorted({key[1] for key in country_cells})
    for period in periods:
        groups.append(("rows", [key for key in country_cells if key[1] == period]))
    pairs: list[tuple[list[tuple], list[tuple], str]] = []
    for period in periods:
        kind_ids = [key for key in kind_cells if _period(key[1] if key[1] != "undated" else "") == period]
        country_ids = [key for key in country_cells if key[1] == period]
        pairs.append((kind_ids, country_ids, "rows"))
    # Kind totals are cited in stats.json. They are a margin of n_rows, so one
    # suppressed year of a kind would be recoverable from that total.
    kind_totals = [
        ([key for key in kind_cells if key[0] == kind], "rows") for kind in sorted({key[0] for key in kind_cells})
    ]
    if set(kind_cells) & set(country_cells):
        raise ReleaseError("D5: kind and country cells share a key")
    apply_disclosure({**kind_cells, **country_cells}, groups, pairs, kind_totals, k)
    kind_out = [
        {
            "activity_kind": kind,
            "year": year,
            "n_people": _show_count(cell, "people"),
            "n_rows": _show_count(cell, "rows"),
            "share": _show_share(cell),
            "suppressed": _show_flag(cell),
        }
        for (kind, year), cell in sorted(kind_cells.items())
    ]
    country_out = [
        {
            "venue_country": bucket,
            "period": period,
            "n_people": _show_count(cell, "people"),
            "n_rows": _show_count(cell, "rows"),
            "share": _show_share(cell),
            "suppressed": _show_flag(cell),
        }
        for (bucket, period), cell in sorted(country_cells.items())
    ]
    by_kind = {kind: (len(people), kind_rows_all[kind]) for kind, people in kind_people_all.items()}
    by_kind["__cv_people__"] = (len(cv_people), sum(kind_rows_all.values()))
    return kind_out, country_out, kind_cells, country_cells, by_kind


def _depth_table(depths: dict[str, str], k: int, *, publish_total: bool) -> tuple[list[dict[str, str]], dict[tuple, Cell]]:
    """One row per record-depth level that anyone has. The levels partition published people."""
    counts: dict[str, int] = defaultdict(int)
    for value in depths.values():
        counts[str(value)] += 1
    cells = { (level,): Cell(n_people=n) for level, n in counts.items() }
    ids = list(cells)
    groups = [("people", ids)] if ids else []
    totals = [(ids, "people")] if publish_total and ids else []
    apply_disclosure(cells, groups, [], totals, k)
    rows = [
        {
            "record_depth": level,
            "n_people": _show_count(cell, "people"),
            "share": _show_share(cell),
            "suppressed": _show_flag(cell),
        }
        for (level,), cell in sorted(cells.items())
    ]
    return rows, cells


def _institutions(config: Config, k: int) -> tuple[list[str], list[dict[str, str]], set[str]]:
    """Venue entities with at least ``k`` distinct people. ``n_artists`` is rounded to 5.

    The threshold is applied to the unrounded count, so a venue of 8 people is
    left out even though 8 would round to 10.
    """
    path = config.processed / "venues.csv"
    if not path.is_file():
        raise ReleaseError(f"processed venues not found ({path}); run giye normalize")
    fields = ["venue_id", "name", "aliases", "kind", "city", "country", "kr_region", "kr_region_en", "n_artists", "rules"]
    rows = []
    kept: set[str] = set()
    for row in read_csv(path):
        try:
            n_artists = int(row.get("n_artists") or 0)
        except ValueError:
            continue
        if n_artists < k or not row.get("venue_id"):
            continue
        kept.add(row["venue_id"])
        rounded = round_to_5(n_artists)
        rows.append(
            {
                "venue_id": row.get("venue_id") or "",
                "name": row.get("name") or "",
                "aliases": row.get("aliases") or "",
                "kind": row.get("kind") or "",
                "city": row.get("city") or "",
                "country": row.get("country") or "",
                "kr_region": row.get("kr_region") or "",
                "kr_region_en": _region_en(row.get("kr_region") or ""),
                "n_artists": str(rounded if not (n_artists > 0 and rounded == 0) else SUPPRESSED),
                "rules": row.get("rules") or "",
            }
        )
    rows.sort(key=lambda row: row["venue_id"])
    return fields, rows, kept


def _pseudonyms(
    ledger_ids: Sequence[str],
    *,
    mode: str,
    secret: Path | None,
    output: Path,
    rng: random.Random | None,
) -> dict[str, str]:
    """One token per person. ``per_release`` is random; ``stable_hmac`` repeats across versions.

    The secret file has to sit outside the release directory: a key left in
    the deposit would undo the pseudonym.
    """
    if mode == "stable_hmac":
        if secret is None or not secret.is_file():
            raise ReleaseError("[release] pseudonym = stable_hmac needs pseudonym_secret, a file that exists")
        if _is_inside(secret, output) or _is_inside(secret, output.parent):
            raise ReleaseError("pseudonym secret must not live inside the release directory")
        key = secret.read_bytes().strip()
        if not key:
            raise ReleaseError("pseudonym secret is empty")
        return {ledger_id: "ps" + hmac.new(key, ledger_id.encode("utf-8"), hashlib.sha256).hexdigest()[:32] for ledger_id in ledger_ids}
    used: set[str] = set()
    out: dict[str, str] = {}
    for ledger_id in sorted(ledger_ids):
        while True:
            token = "ps" + secrets.token_hex(16) if rng is None else "ps" + "".join(rng.choice("0123456789abcdef") for _ in range(32))
            if token not in used and PSEUDONYM_RE.fullmatch(token):
                used.add(token)
                out[ledger_id] = token
                break
    return out


def _is_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def _request_people(
    population: _Population,
    pseudonym: dict[str, str],
    depths: dict[str, str],
    config: Config,
) -> list[dict[str, str]]:
    from giye.normalize.language import language_for
    from giye.resolve.teams import team_like

    language = language_for(config)
    words = config.field_config.compiled_team_words()
    # Field entry and the programme list, staff editions included in the list
    # because the list is membership, not the entry year.
    field_year: dict[str, int | None] = {}
    programmes: dict[str, set[str]] = defaultdict(set)
    nonstaff_years: dict[str, list[int]] = defaultdict(list)
    for ledger_id in population.published:
        for mem in population.memberships.get(ledger_id, []):
            frame_code = mem.get("frame_code") or ""
            programme, year = _resolve(population, frame_code)
            if programme:
                programmes[ledger_id].add(programme)
            if not _is_staff(population, ledger_id, frame_code) and YEAR_RE.fullmatch(year):
                nonstaff_years[ledger_id].append(int(year))
        field_year[ledger_id] = min(nonstaff_years[ledger_id]) if nonstaff_years[ledger_id] else None
    rows = []
    for ledger_id in population.published:
        artist = population.artists[ledger_id]
        year = field_year.get(ledger_id)
        generation = generation_of(year)[0] if year is not None else UNDATED
        rows.append(
            {
                "pseudonym": pseudonym[ledger_id],
                "entry_year": str(year) if year is not None else "",
                "entry_generation": generation,
                "record_depth": depths[ledger_id],
                "programmes": "|".join(sorted(programmes.get(ledger_id, ()))),
                "team": "1" if team_like(artist, words=words, language=language) else "0",
            }
        )
    rows.sort(key=lambda row: row["pseudonym"])
    return rows


def _request_activities(
    config: Config,
    population: _Population,
    pseudonym: dict[str, str],
    institutions: set[str],
) -> list[dict[str, str]]:
    """Activity-channel rows only. Venue and funder ids survive only when the entity is in the open list.

    A row with ``publishable`` ``no`` is skipped, after the channel test.
    A missing ``publishable`` is kept (``_publishable_dropped``), the same
    rule as the open CV tables. Titles, free text, source URLs and the raw
    ``origin`` (it embeds a source id) are not copied. ``origin_type`` is
    ``cv`` or ``roster``.
    """
    if not (config.processed / "activities.csv").is_file():
        raise ReleaseError(f"processed activities not found ({config.processed / 'activities.csv'}); run giye normalize")
    rows = []
    for row in read_csv(config.processed / "activities.csv"):
        if (row.get("activity_channel") or "") != "activity":
            continue
        if _publishable_dropped(row) or _withheld_cv_row(row, population.withheld_cv_sources):
            continue
        ledger_id = row.get("ledger_id") or ""
        if ledger_id not in population.published:
            continue
        year = row.get("year") or ""
        if year and not YEAR_RE.fullmatch(year):
            year = ""
        venue_id = row.get("venue_id") or ""
        funder_id = row.get("funder_id") or ""
        event_link = row.get("event_link") or ""
        if not CODE_RE.fullmatch(event_link):
            event_link = ""
        origin = row.get("origin") or ""
        rows.append(
            {
                "pseudonym": pseudonym[ledger_id],
                "year": year,
                "activity_kind": row.get("activity_kind") or "",
                "activity_channel": "activity",
                "venue_id": venue_id if venue_id in institutions else "",
                "venue_country": (row.get("venue_country") or "").strip(),
                "venue_region": row.get("venue_region") or "",
                "venue_region_en": _region_en(row.get("venue_region") or ""),
                "venue_kind": row.get("venue_kind") or "",
                "funder_id": funder_id if funder_id in institutions else "",
                "event_link": event_link,
                "origin_type": "cv" if origin.startswith("cv:") else "roster",
            }
        )
    rows.sort(key=lambda row: (row["pseudonym"], row["year"], row["activity_kind"], row["venue_id"], row["event_link"]))
    return rows


ROSTER_NAME_FIELDS = ["gy_id", "name_ko", "name_en", "aliases"]


def _request_roster_names(population: _Population) -> list[dict[str, str]]:
    """Published people only: ``gy_id`` and the names. No pseudonym column.

    The file goes to ``request/``, or to ``open/`` with ``[release] open_roster``.
    ``HIDDEN_BY_REQUEST`` is skipped. Those people are already outside
    ``population.published``; the status test is the second gate. This table
    is not passed to ``restricted_leaks``, which treats a ``gy_id`` and a
    ledger name as a leak.
    """
    rows = []
    for ledger_id in sorted(population.published):
        artist = population.artists[ledger_id]
        if (artist.get("status") or "") == "HIDDEN_BY_REQUEST":
            continue
        rows.append(
            {
                "gy_id": artist.get("gy_id") or "",
                "name_ko": artist.get("name_ko") or "",
                "name_en": artist.get("name_en") or "",
                "aliases": artist.get("aliases") or "",
            }
        )
    rows.sort(key=lambda row: row["gy_id"])
    return rows


def _check_roster_names(rows: Sequence[dict[str, str]], population: _Population) -> None:
    """The name file's own check. ``restricted_leaks`` cannot scan it.

    No URL, no pseudonym token, no ``ledger_id`` column. Every ``gy_id`` is
    the published person's id in ``artists.csv``, and the row count is the
    published set.
    """
    if "ledger_id" in ROSTER_NAME_FIELDS:
        raise ReleaseError("roster_names.csv has a ledger_id column")
    if len(rows) != len(population.published):
        raise ReleaseError(
            f"roster_names.csv has {len(rows)} rows; published people are {len(population.published)}"
        )
    by_gy = {}
    for ledger_id in population.published:
        artist = population.artists[ledger_id]
        gy_id = artist.get("gy_id") or ""
        if not gy_id or gy_id in by_gy:
            raise ReleaseError("a published person has a missing or duplicate gy_id")
        by_gy[gy_id] = artist
    seen: set[str] = set()
    for row in rows:
        gy_id = row.get("gy_id") or ""
        artist = by_gy.get(gy_id)
        if artist is None or gy_id in seen:
            raise ReleaseError("roster_names gy_id does not match artists.csv")
        seen.add(gy_id)
        if (row.get("name_ko") or "") != (artist.get("name_ko") or ""):
            raise ReleaseError("roster_names name_ko does not match artists.csv")
        if (row.get("name_en") or "") != (artist.get("name_en") or ""):
            raise ReleaseError("roster_names name_en does not match artists.csv")
        blob = "\n".join(row.get(column) or "" for column in ROSTER_NAME_FIELDS)
        if URL_RE.search(blob):
            raise ReleaseError("roster_names.csv holds a URL")
        if PSEUDONYM_RE.search(blob):
            raise ReleaseError("roster_names.csv holds a pseudonym")
    if seen != set(by_gy):
        raise ReleaseError("roster_names gy_id does not match artists.csv")


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value or "").strip()


def _ledger_secrets(config: Config) -> dict[str, set[str]]:
    """Names, ids, URLs and titles ``people.csv`` and ``activities.csv`` must not contain.

    Names are exact tokens, the same way a public tree is scanned against the
    ledger. A one-character name is not a token. Titles that are only a
    four-digit year are not treated as titles: the year column is a year.
    """
    names: set[str] = set()
    gy_ids: set[str] = set()
    ledger_ids: set[str] = set()
    for row in read_csv(config.ledger / "artists.csv"):
        if row.get("gy_id"):
            gy_ids.add(row["gy_id"].strip())
        if row.get("ledger_id"):
            ledger_ids.add(row["ledger_id"].strip())
        for raw in (row.get("name_ko"), row.get("name_en"), *split_pipe(row.get("aliases"))):
            name = _nfc(raw or "")
            if len(name) >= 2:
                names.add(name)
    urls = {row["url"].strip() for row in read_csv(config.ledger / "links.csv") if row.get("url")}
    titles = set()
    cv_origins = set()
    cv_urls = set()
    for row in read_csv(config.ledger / "activities.csv"):
        title = _nfc(row.get("title") or "")
        if len(title) >= 2 and not YEAR_RE.fullmatch(title):
            titles.add(title)
        origin = row.get("origin") or ""
        if origin.startswith("cv:"):
            cv_origins.add(origin)
    for row in read_csv(config.ledger / "cv_sources.csv"):
        for key in ("url", "fetch_url"):
            if row.get(key):
                cv_urls.add(row[key].strip())
    return {
        "names": names,
        "gy_ids": gy_ids,
        "ledger_ids": ledger_ids,
        "urls": urls,
        "titles": titles,
        "cv_origins": cv_origins,
        "cv_urls": cv_urls,
    }


# Values a pseudonymised request column is allowed to hold even when a ledger title happens to use the same letters.
_KIND_SET = frozenset(KINDS) | {"unresolved"}


def _structural(column: str, value: str, *, frame_codes: set[str], venue_ids: set[str], regions: set[str]) -> bool:
    """True when ``value`` is this column's own code, not a copied ledger string."""
    if column == "pseudonym":
        return bool(PSEUDONYM_RE.fullmatch(value))
    if column in {"year", "entry_year"}:
        return bool(YEAR_RE.fullmatch(value))
    if column in {"entry_generation", "generation"}:
        return value == UNDATED or value.startswith("GEN-")
    if column == "record_depth":
        return value in {"1", "2", "3", "4"}
    if column == "team":
        return value in {"0", "1"}
    if column == "cv_weight":
        return bool(IPW_WEIGHT_RE.fullmatch(value))
    if column == "activity_kind":
        return value in _KIND_SET
    if column == "activity_channel":
        return value == "activity"
    if column == "origin_type":
        return value in {"cv", "roster"}
    if column == "venue_country":
        return bool(re.fullmatch(r"[A-Z]{2}", value))
    if column == "venue_region":
        return value in regions
    if column == "venue_region_en":
        return value in {_region_en(region) for region in regions}
    if column in {"venue_id", "funder_id"}:
        return value in venue_ids
    if column == "venue_kind":
        return bool(re.fullmatch(r"[a-z_]+", value))
    if column == "event_link":
        return value in frame_codes or bool(CODE_RE.fullmatch(value))
    if column == "programmes":
        parts = [part for part in value.split("|") if part]
        return bool(parts) and all(part in frame_codes for part in parts)
    return False


def restricted_leaks(
    tables: Mapping[str, tuple[list[str], list[dict[str, str]]]],
    secrets: Mapping[str, set[str]],
    *,
    frame_codes: set[str],
    venue_ids: set[str],
    regions: set[str],
) -> list[str]:
    """Reasons a pseudonymised request table (people, activities) echoes the ledger. Empty means the tables are clear.

    A cell that is only its column's code (a year, a kind, a frame code, a
    venue id) is not reported: those strings are produced by the builder.
    Anything else that equals a name, a ``gy_id``, a ledger id, a link URL or
    a title is a leak. Any ``http`` URL is a leak even when it is not in
    ``links.csv``.
    """
    reasons = []
    names = secrets["names"]
    gy_ids = secrets["gy_ids"]
    ledger_ids = secrets["ledger_ids"]
    urls = secrets["urls"]
    titles = secrets["titles"]
    for filename, (columns, rows) in tables.items():
        for row in rows:
            for column in columns:
                value = _nfc(row.get(column) or "")
                if not value:
                    continue
                pieces = [value, *value.split("|")] if column == "programmes" else [value]
                for piece in pieces:
                    piece = _nfc(piece)
                    if not piece:
                        continue
                    if URL_RE.search(piece) or piece in urls:
                        reasons.append(f"{filename} column {column} holds a URL")
                        break
                    structural = _structural(
                        column, piece, frame_codes=frame_codes, venue_ids=venue_ids, regions=regions
                    )
                    if structural:
                        continue
                    if piece in gy_ids or piece in ledger_ids:
                        reasons.append(f"{filename} column {column} holds an id")
                        break
                    if piece in names:
                        reasons.append(f"{filename} column {column} holds a name")
                        break
                    if piece in titles:
                        reasons.append(f"{filename} column {column} holds a title")
                        break
    return reasons


# Columns of the registry and roster tables whose cell is that column's own
# value, so a cell that happens to equal an activity title is not a copied CV
# row: a decision word, a yes/no flag, a count, a date, a programme code (an
# artwork can be titled "no" or "12"), and the recorded F1–F5 sentences, which
# are registry text like access_mode. The list is per file, so a column of the
# same name in another open table is still compared with the titles. A URL in
# any of these files is still compared with the CV URLs.
_OPEN_OWN_VALUE_COLUMNS = {
    "programme_verdicts.csv": frozenset(set(VERDICT_FIELDS) - {"code", "name_ko", "name_en"}),
    "editions.csv": frozenset({"partial", "declared_size", "collected_first", "collected_last"}),
    "programme_overlap.csv": frozenset({"programme_a", "programme_b"}),
    # The roster files, scanned when they are open files ([release] open_roster): an id, a
    # date and a 0/1 flag. Their names are in the name columns the scan already allows.
    "roster_facts.csv": frozenset({"gy_id", "collected_at", "staff"}),
    "roster_names.csv": frozenset({"gy_id"}),
}


def _open_cv_leaks(
    tables: Mapping[str, tuple[list[str], list[dict[str, str]]]],
    secrets: Mapping[str, set[str]],
    roster_urls: set[str],
) -> list[str]:
    """Open files carry no CV row: no ``cv:`` origin, no CV-only URL, no title/origin column.

    An institution name that happens to equal an artwork title is not a CV
    row. The columns that may hold such a string are the venue name and the
    programme's own name and F2 sentence.

    ``roster_urls`` are the URLs that are roster sources: the programme
    pages, and with an open roster each roster row's own ``source_url``. A
    CV URL that is also one of them is that roster source, not a CV row.
    """
    allowed_name_columns = {"name", "aliases", "name_ko", "name_en", "operators", "access_mode", "access_mode_en", "rules", "city"}
    reasons = []
    for filename, (columns, rows) in tables.items():
        own = _OPEN_OWN_VALUE_COLUMNS.get(filename, frozenset())
        forbidden = {"title", "title_norm", "origin", "activity_id", "source_id"} & set(columns)
        if forbidden and filename != "programmes.csv":
            reasons.append(f"open/{filename} has CV-row columns {sorted(forbidden)}")
        for row in rows:
            for column in columns:
                value = row.get(column) or ""
                if CV_ORIGIN_RE.search(value):
                    reasons.append(f"open/{filename} column {column} contains a cv: origin")
                if URL_RE.search(value):
                    for url in secrets["cv_urls"]:
                        if url and url in value and url not in roster_urls:
                            reasons.append(f"open/{filename} column {column} contains a CV URL")
                            break
                if column in allowed_name_columns or column in {
                    "source_url",
                    "frame_code",
                    "programme",
                    "code",
                    "year",
                    "period",
                    "generation",
                    "measure",
                    "activity_kind",
                    "venue_country",
                    "eligibility",
                    "kr_region",
                    "kr_region_en",
                    "years_covered",
                    "n_people",
                    "n_rows",
                    "n_artists",
                    "share",
                    "suppressed",
                    "record_depth",
                    "kind",
                    "country",
                } or column in own:
                    continue
                if _nfc(value) in secrets["titles"]:
                    reasons.append(f"open/{filename} column {column} equals a CV or activity title")
    return reasons


def _hidden_leaks(text: str, privacy: object) -> list[str]:
    """Hidden ledger ids, gy ids and names as exact tokens. A gy id alone is a token here.

    The site publishes a hidden person's gy id as a tombstone. This deposit
    does not: the release is not the site, and the row is left out entirely.
    """
    if privacy.include_hidden:  # type: ignore[attr-defined]
        return ["release was built with hidden people included"]
    reasons = []
    ids = set(privacy.hidden_ids) | set(privacy.hidden_gy)  # type: ignore[attr-defined]
    for token in ids:
        if token and re.search(rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", text):
            reasons.append("a hidden id is in the release")
            break
    for name in privacy.hidden_names:  # type: ignore[attr-defined]
        if name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text):
            reasons.append("a hidden name is in the release")
            break
    return reasons


def _person_id_re(id_prefix: str = "GY") -> re.Pattern[str]:
    """A ``GY-000000`` style id, with ``GY`` or the archive's own prefix."""
    prefixes = "|".join(sorted({re.escape("GY"), re.escape(id_prefix or "GY")}))
    return re.compile(rf"(?<![A-Za-z0-9])(?:{prefixes})-\d{{6}}(?!\d)")


def open_person_level_leaks(
    tables: Mapping[str, Sequence[str]],
    texts: Mapping[str, str],
    *,
    id_prefix: str = "GY",
    open_roster: bool = False,
    ledger_ids: frozenset[str] | set[str] = frozenset(),
) -> list[str]:
    """REL-GEO. Reasons an open file is person-level. Empty means clear.

    ``tables`` maps an open CSV name to its header. A column in
    ``PERSON_LEVEL_COLUMNS`` is a hit, except the programme's own name
    columns on ``programmes.csv``. ``texts`` maps an open file name to its
    full text (CSV files included). A ``GY-000000`` style id, with ``GY`` or
    the archive's own prefix, is a hit anywhere in it.

    ``open_roster`` (the roster layer is deposited): the two files of
    ``ROSTER_FILES``, and only they, may have the columns ``gy_id``,
    ``name_ko`` and ``name_en`` and may contain person ids. Every other open
    file is checked as above. A ``pseudonym`` or ``ledger_id`` column stays a
    hit in the roster files too, and no open file, the roster files included,
    may contain a pseudonym token or a ``LED-`` ledger id: a pseudonym beside
    a ``gy_id`` or a name would undo the code of the request files.
    """
    reasons = []
    for filename, columns in tables.items():
        allowed = _PROGRAMME_NAME_COLUMNS.get(filename, frozenset())
        if open_roster and filename in ROSTER_FILES:
            allowed = _ROSTER_PERSON_COLUMNS
        bad = sorted((set(columns) & PERSON_LEVEL_COLUMNS) - allowed)
        if bad:
            reasons.append(f"open/{filename} has person-level columns {bad}")
    person_id = _person_id_re(id_prefix)
    for filename, text in texts.items():
        if person_id.search(text) and not (open_roster and filename in ROSTER_FILES):
            reasons.append(f"open/{filename} contains a person id")
        # In both modes: the code of the request files and the register's internal id belong in
        # no deposited file. ``ledger_ids`` are the archive's own ids as exact tokens, because not
        # every ledger id has the ``LED-`` shape the pattern knows.
        if PSEUDONYM_TOKEN_RE.search(text):
            reasons.append(f"open/{filename} contains a pseudonym")
        if LEDGER_ID_TOKEN_RE.search(text) or (ledger_ids and ledger_ids & set(_ID_TOKEN_RE.findall(text))):
            reasons.append(f"open/{filename} contains a ledger id")
    return reasons


def _assert_clear(reasons: Sequence[str], what: str) -> None:
    if reasons:
        shown = "; ".join(reasons[:8])
        extra = f" (+{len(reasons) - 8})" if len(reasons) > 8 else ""
        raise ReleaseError(f"{what}: {shown}{extra}")


def _ledger_version(config: Config) -> str:
    """Git hash of the private repository, when this tree has one. Empty when it does not."""
    here = config.root
    for directory in (here, *here.parents):
        git_dir = directory / ".git-private"
        if not git_dir.is_dir():
            continue
        try:
            done = subprocess.run(
                ["git", "--git-dir", str(git_dir), "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            return ""
        return done.stdout.strip()
    return ""


def _git_output(arguments: Sequence[str], cwd: Path) -> str | None:
    """Standard output of one git command run in ``cwd``. None when git fails or is not installed."""
    try:
        done = subprocess.run(
            ["git", "-C", str(cwd), *arguments],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout


def software_state() -> dict[str, object]:
    """Name, version, commit and dirty flag of the software that runs this build.

    Why: the manifest names the ledger version but, until 2026-12-14, not the
    code that read it, so a deposit could not be traced to the rules that
    built it. ``commit`` is the HEAD of the git checkout that contains this
    package, and "" when the package is not in a checkout (an installed
    copy) or git is not available. The package's own ``__init__.py`` has to
    be a tracked file of that checkout: a copy installed inside some other
    repository's directory would otherwise report that repository's commit.
    ``dirty`` is true when a tracked file under the checkout's ``src/`` or ``docs/`` has
    uncommitted changes, so a build from edited code does not pass as the
    commit it names.
    """
    package_root = Path(__file__).resolve().parents[1]
    commit = ""
    dirty = False
    if _git_output(["ls-files", "--error-unmatch", "__init__.py"], package_root) is not None:
        head = (_git_output(["rev-parse", "HEAD"], package_root) or "").strip()
        if re.fullmatch(r"[0-9a-f]{40,64}", head):
            commit = head
            # docs/ as well: the deposit carries copies of the rule documents and says they are
            # the documents of this commit.
            status = _git_output(
                ["status", "--porcelain", "--untracked-files=no", "--", ":/src", ":/docs"], package_root
            )
            dirty = bool((status or "").strip())
    return {"name": "giye", "version": __version__, "commit": commit, "dirty": dirty}


def _json_strings(value: object) -> Iterator[str]:
    """Every key and every string value of a parsed JSON document, at any depth."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _json_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _json_strings(item)


def _read_judgements(path: Path, *, id_prefix: str, ledger_tokens: set[str]) -> dict:
    """The JSON object named by ``[release] judgements_path``, for ``stats.json`` key ``judgements``.

    Why: a data paper reports how many judgements the author made (pairs
    judged the same person, cells of a rule judged, and so on). Those counts
    are made outside the package, so the archive hands them over as one JSON
    object and the deposit carries them next to the other cited counts.

    The object is copied as it is. It is refused (``ReleaseError``) when the
    file is missing, is not JSON, is not an object, or holds in any key or
    string value, at any depth, a ``GY-000000`` style id (the pattern REL-GEO
    uses), a ledger id (the ``LED-`` id ``giye.ledger`` allocates, or an id
    or ``gy_id`` of this ledger as an exact token), or a pseudonym token
    (``ps`` and 32 hex digits). Judgement counts need none of these, and
    ``stats.json`` is an open file.
    """
    if not path.is_file():
        raise ReleaseError(
            f"judgements file not found ({path.name}); [release] judgements_path is relative to the data directory"
        )
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ReleaseError("judgements file is not valid JSON") from None
    if not isinstance(document, dict):
        raise ReleaseError("judgements file must hold a JSON object")
    person_id = _person_id_re(id_prefix)
    for value in _json_strings(document):
        if person_id.search(value):
            raise ReleaseError("judgements file contains a person id")
        if LEDGER_ID_TOKEN_RE.search(value):
            raise ReleaseError("judgements file contains a ledger id")
        if PSEUDONYM_TOKEN_RE.search(value):
            raise ReleaseError("judgements file contains a pseudonym")
        for token in ledger_tokens:
            if token and token in value and re.search(
                rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])", value
            ):
                raise ReleaseError("judgements file contains a ledger id")
    return document


def _evidence_stats(path: Path) -> dict | None:
    """Status counts from ``data/work/evidence/report.md``. The URL list is not copied."""
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    cited = re.search(r"cited URLs (\d+)", text)
    counts = {}
    for status, count in re.findall(r"^\| ([a-z_]+) \| (\d+) \|", text, flags=re.MULTILINE):
        counts[status] = int(count)
    if not counts and not cited:
        return {"parsed": False}
    return {"parsed": True, "cited_urls": int(cited.group(1)) if cited else None, "by_status": counts}


def _declared_stats(path: Path) -> list[dict[str, str]] | None:
    """Accepted programme-stated sizes. The collected count is not copied.

    That count is a group-by of ``roster_facts``. Writing it next to a small
    edition, suppressed or not, restates a margin the roster file already
    shows. The quote and the snapshot path are not copied.
    """
    if not path.is_file():
        return None
    out = []
    for row in read_csv(path):
        if (row.get("status") or "").strip() != "accepted":
            continue
        programme = (row.get("frame") or "").strip()
        edition = (row.get("edition") or "").strip()
        try:
            declared = int(row.get("size") or 0)
        except ValueError:
            continue
        out.append({"programme": programme, "edition": edition, "declared": declared})
    out.sort(key=lambda item: (item["programme"], item["edition"]))
    return out


def _md_table(text: str, heading: str) -> list[dict[str, str]]:
    """The first Markdown table after a heading line. Cells keep their text, pipes stripped."""
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.strip() == heading:
            start = index + 1
            break
    if start is None:
        return []
    table: list[str] = []
    for line in lines[start:]:
        if line.startswith("|"):
            table.append(line)
        elif table:
            break
    if len(table) < 2:
        return []
    header = [part.strip() for part in table[0].strip("|").split("|")]
    rows = []
    for line in table[2:]:
        parts = [part.strip() for part in line.strip("|").split("|")]
        if len(parts) != len(header):
            continue
        rows.append(dict(zip(header, parts, strict=True)))
    return rows


def _disclose_count(value: str, k: int) -> str | int:
    """A count of the research note as the release writes it: under ``k`` suppressed, else rounded to 5 (D1, D4)."""
    try:
        n = int(value)
    except ValueError:
        return SUPPRESSED
    if n < k:
        return SUPPRESSED
    return round_to_5(n)


def _external_coverage(path: Path, k: int, people: int) -> dict | None:
    """Headline figures from the external-coverage note, when it describes this build.

    The block is written only when the note's population equals ``people``,
    the people count of this build. A note with another population describes
    another build of the register, and its counts next to this build's would
    read as shares of the wrong people (mock review of the deposit,
    2026-12-14: a block for an earlier population sat next to the build's
    own count). A note without a population line cannot be checked and is
    left out as well.

    A breakdown count under ``k``, or a complement under ``k``, is suppressed
    so the release does not publish a cell the research note left exact.
    Breakdown and class counts are rounded to 5 like every table count (D4).
    The overall count and the population stay exact. Because the overall
    count is exact, a breakdown in which exactly one ``probable`` cell is
    suppressed would give that cell back by subtraction, so that breakdown
    is withheld as a whole and written as the token ``suppressed`` (D5).
    Wilson intervals are omitted: they recover the exact fraction.
    """
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    population = re.search(
        r"Population: (\d+) published people\. Teams: (\d+)\. Individuals: (\d+)\. "
        r"Korean-named: (\d+)\. First year undated: (\d+)\.",
        text,
    )
    overall = re.search(r"Overall: ([0-9.]+) \[[^\]]+\] \((\d+)/(\d+)\)\.", text)
    if not population or int(population.group(1)) != people:
        return None
    classes: list[dict] | str = []
    for row in _md_table(text, "## Class counts"):
        classes.append({"class": row.get("Class", ""), "people": _disclose_count(row.get("People", ""), k)})
    # The classes add up to the exact population, so one suppressed class
    # would be recoverable from the others. It is withheld like a breakdown.
    if sum(1 for cell in classes if cell["people"] == SUPPRESSED) == 1:
        classes = SUPPRESSED

    # The first column's header differs by table. Read it from the row keys.
    def breakdown_first(heading: str) -> list[dict] | str:
        parsed = []
        for row in _md_table(text, heading):
            keys = list(row)
            if len(keys) < 3:
                continue
            label_key, people_key, probable_key = keys[0], keys[1], keys[2]
            try:
                group_people = int(row[people_key])
                probable = int(row[probable_key])
            except ValueError:
                continue
            complement = group_people - probable
            hide = group_people < k or probable < k or (0 < complement < k)
            parsed.append(
                {
                    "group": row[label_key],
                    "people": SUPPRESSED if group_people < k else round_to_5(group_people),
                    "probable": SUPPRESSED if hide else round_to_5(probable),
                }
            )
        if sum(1 for cell in parsed if cell["probable"] == SUPPRESSED) == 1:
            return SUPPRESSED
        return parsed
    return {
        "parsed": True,
        "population": int(population.group(1)),
        "teams": int(population.group(2)),
        "individuals": int(population.group(3)),
        "korean_named": int(population.group(4)),
        "first_year_undated": int(population.group(5)),
        "probable_overall": (
            {"count": int(overall.group(2)), "of": int(overall.group(3)), "share": float(overall.group(1))}
            if overall
            else None
        ),
        "classes": classes,
        "by_team": breakdown_first("### By team"),
        "by_korean_name": breakdown_first("### By Korean name"),
        "by_programme": breakdown_first("### By programme"),
        "by_first_year": breakdown_first("### By first roster year"),
    }


def _kind_stats(kind_cells: dict[tuple, Cell], by_kind: dict[str, tuple[int, int]], k: int) -> dict[str, dict]:
    """Per-kind totals. A kind is suppressed when its people are under ``k`` or any year cell is unpublished.

    Publishing the exact kind total next to all but one year would recover that year (D5).
    """
    out = {}
    for kind, (people, rows) in sorted(by_kind.items()):
        if kind.startswith("__"):
            continue
        year_cells = [cell for key, cell in kind_cells.items() if key[0] == kind]
        unpublished = [cell for cell in year_cells if cell.status != "publish"]
        # One unpublished year is recoverable from the kind total. Two or more are not.
        if people < k or len(unpublished) == 1:
            out[kind] = {"n_people": SUPPRESSED, "n_rows": SUPPRESSED, "suppressed": "yes"}
            continue
        out[kind] = {
            "n_people": str(round_to_5(people)),
            "n_rows": str(round_to_5(rows)),
            "suppressed": "no",
        }
    return out


def _years_covered(roster: list[dict[str, str]]) -> dict[str, int | None]:
    """Roster edition years only. CV years are not part of the span."""
    years = [int(row["year"]) for row in roster if YEAR_RE.fullmatch(row.get("year") or "")]
    if not years:
        return {"min": None, "max": None}
    return {"min": min(years), "max": max(years)}


def _cv_disclosure_gap(kind_cells: Mapping[tuple, Cell]) -> tuple[int, int]:
    """Unpublished kind × year row mass, and the rounded sum of published cells.

    ``cv_rows`` stays exact. ``cv_rows_suppressed`` is the rows in cells that
    are not published. ``cv_rows_published_rounded`` is what the published
    ``n_rows`` cells add to. Rounding is why the two do not sum to ``cv_rows``.
    """
    suppressed = 0
    rounded = 0
    for cell in kind_cells.values():
        rows = cell.n_rows or 0
        if cell.status == "publish":
            rounded += round_to_5(rows)
        else:
            suppressed += rows
    return suppressed, rounded


def _find_external(config: Config) -> Path | None:
    """The research note is not part of the package. It is read when this archive has it."""
    for base in (config.root, config.root.parent, config.data.parent):
        path = base / "research" / "external-coverage" / "RESULTS.md"
        if path.is_file():
            return path
    return None


def _read_ipw(path: Path) -> dict[str, str]:
    """``ledger_id`` → weight string from the IPW file. The string is copied, not reformatted.

    A missing file, a missing column, a repeated id, or a weight that is not a
    finite non-negative decimal is a ``ReleaseError``. ``p_hat`` and
    ``p_clipped`` are not returned: they stay in the private file.
    """
    if not path.is_file():
        raise ReleaseError(f"ipw file not found ({path.name}); [release] ipw_path is relative to the data directory")
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames or []
        if "ledger_id" not in fields or "weight" not in fields:
            raise ReleaseError("ipw file needs ledger_id and weight columns")
        weights: dict[str, str] = {}
        for row in reader:
            ledger_id = (row.get("ledger_id") or "").strip()
            raw = (row.get("weight") or "").strip()
            if not ledger_id:
                raise ReleaseError("ipw file has a row with an empty ledger_id")
            if ledger_id in weights:
                raise ReleaseError("ipw file repeats a ledger_id")
            if not IPW_WEIGHT_RE.fullmatch(raw):
                raise ReleaseError("ipw file has a weight that is not a finite non-negative decimal")
            value = float(raw)
            if not math.isfinite(value):
                raise ReleaseError("ipw file has a weight that is not a finite non-negative decimal")
            weights[ledger_id] = raw
    return weights


def _cv_ledger_ids(config: Config, population: _Population) -> set[str]:
    """Published people who have a kept CV activity row (``_kept_cv_row``)."""
    found: set[str] = set()
    for row in read_csv(config.processed / "activities.csv"):
        if not _kept_cv_row(row, population.withheld_cv_sources):
            continue
        ledger_id = row.get("ledger_id") or ""
        if ledger_id in population.published:
            found.add(ledger_id)
    return found


def _attach_cv_weights(
    people: list[dict[str, str]],
    pseudonym: Mapping[str, str],
    cv_ids: set[str],
    weights: Mapping[str, str],
) -> int:
    """Write ``cv_weight`` on each person row. Return how many cells are filled.

    The join is ledger id → pseudonym → row. A person with no CV row stays
    empty even when the weight file names them. The ledger id is not stored
    on the row.
    """
    by_token = {token: ledger_id for ledger_id, token in pseudonym.items()}
    filled = 0
    for row in people:
        ledger_id = by_token[row["pseudonym"]]
        weight = weights.get(ledger_id, "") if ledger_id in cv_ids else ""
        row["cv_weight"] = weight
        if weight:
            filled += 1
    return filled


def _stats(
    *,
    population: _Population,
    roster: list[dict[str, str]],
    programmes: list[dict[str, str]],
    depths: dict[str, str],
    depth_rows: list[dict[str, str]],
    by_kind: dict[str, tuple[int, int]],
    kind_cells: dict[tuple, Cell],
    k: int,
    config: Config,
    ipw: dict[str, object] | None = None,
    judgements: dict | None = None,
    withheld: dict[str, object] | None = None,
) -> dict:
    people = len(population.published)
    editions = len({(row["programme"], row["year"]) for row in roster if row.get("year")})
    cv_people, cv_rows = by_kind.get("__cv_people__", (0, 0))
    publish_people = people >= k
    cv_rows_suppressed, cv_rows_published_rounded = _cv_disclosure_gap(kind_cells)
    payload = {
        "people": people if publish_people else SUPPRESSED,
        "editions": editions,
        "programmes": len(programmes),
        "cv_people": cv_people if cv_people >= k else SUPPRESSED,
        "cv_rows": cv_rows if cv_rows >= k else SUPPRESSED,
        "cv_rows_suppressed": cv_rows_suppressed,
        "cv_rows_published_rounded": cv_rows_published_rounded,
        "cv_rows_by_kind": _kind_stats(kind_cells, by_kind, k),
        "years_covered": _years_covered(roster),
        "evidence_archive": _evidence_stats(config.work / "evidence" / "report.md"),
        "declared_roster_sizes": _declared_stats(config.work / "declared_roster_sizes.csv"),
        "record_depth": {row["record_depth"]: {"n_people": row["n_people"], "suppressed": row["suppressed"]} for row in depth_rows},
        "record_depth_levels_present": sorted(set(depths.values())),
    }
    # The note's population is compared with the exact people count, so the block
    # is not written when that count is itself suppressed.
    external_path = _find_external(config)
    external = _external_coverage(external_path, k, people) if external_path and publish_people else None
    if external is not None:
        payload["external_coverage"] = external
    if ipw is not None:
        payload["ipw"] = ipw
    if judgements is not None:
        payload["judgements"] = judgements
    if withheld is not None:
        payload["cv_withheld_robots"] = withheld
    return payload


def _withheld_stats(config: Config, population: _Population, k: int) -> dict[str, object]:
    """ROBOTS-WITHHOLD counts: sources, and the rows and people the rule left out.

    A row counts when the release would otherwise have provided it: channel
    ``activity``, ``publishable`` not ``no``, a published person, and a
    withheld source. Counts below ``k`` read ``suppressed``, as ``cv_rows`` does.
    """
    rows = 0
    people: set[str] = set()
    for row in read_csv(config.processed / "activities.csv"):
        if (row.get("activity_channel") or "") != "activity" or _publishable_dropped(row):
            continue
        ledger_id = row.get("ledger_id") or ""
        if ledger_id in population.published and _withheld_cv_row(row, population.withheld_cv_sources):
            rows += 1
            people.add(ledger_id)
    return {
        "sources": len(population.withheld_cv_sources),
        "rows": rows if rows >= k or rows == 0 else SUPPRESSED,
        "people": len(people) if len(people) >= k or not people else SUPPRESSED,
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def _write_json(path: Path, payload: dict) -> None:
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def _site_host(site_url: str) -> str:
    site = (site_url or "").rstrip("/")
    return site.split("://", 1)[1] if "://" in site else site


def _code_phrase(settings: ReleaseSettings) -> str:
    """How the request files' person code behaves across releases, from ``[release] pseudonym``."""
    if settings.pseudonym == "stable_hmac":
        return "a code that stays the same across releases"
    return "a code that changes with each release"


def _own_paragraph(text: str) -> str:
    """An archive's own statement as a README paragraph of its own, or nothing when it is empty."""
    text = (text or "").strip()
    return f"\n\n{text}" if text else ""


def _rule_documents_sentence(documents: Sequence[str]) -> str:
    """The README sentence about the copied rule documents. Empty when none was copied.

    The copies keep the software's licence: the dataset licence covers the
    author's tables and documentation of the data, not the program's files.
    """
    if not documents:
        return ""
    if len(documents) == 1:
        return (
            f"\n\n{_name_list(documents)} is a copy of one of the software's rule documents at the build commit "
            f"and keeps the software's licence ({SOFTWARE_LICENCE}); the dataset licence does not apply to it."
        )
    return (
        f"\n\n{_name_list(documents)} are copies of the software's rule documents at the build commit "
        f"and keep the software's licence ({SOFTWARE_LICENCE}); the dataset licence does not apply to them."
    )


def _datasheet(
    stats: dict,
    settings: ReleaseSettings,
    version: str,
    ledger_version: str,
    rule_documents: Sequence[str] = (),
) -> str:
    people = stats["people"]
    licence = settings.licence
    commercial = settings.commercial_use
    site = settings.site_url
    host = _site_host(site)
    request = f"{site}/request" if site else ""
    request_page = request or "the site's request page"
    code = _code_phrase(settings)
    commercial_sentence = (
        "Commercial use of the request files is granted by the configured agreement."
        if commercial
        else "Commercial use of the request files is not granted."
    )
    weight_cell = ""
    weight_composition = ""
    if settings.ipw_path:
        weight_cell = " `cv_weight` is the inverse-probability weight for a person with a CV row, empty otherwise."
        weight_composition = (
            " `people.csv` may also carry `cv_weight`. The open record does not carry that weight,"
            " or any other person-level CV weight."
        )
    judgements_sentence = (
        " `stats.json` key `judgements` holds the counts of the author's judgements that the data paper reports."
        if "judgements" in stats
        else ""
    )
    # The passages that depend on where the roster layer is ([release] open_roster). Each
    # pair states the mode that was built; the first of a pair is the request-only roster.
    open_roster = settings.open_roster
    site_name = host or "the public site"
    short = _open_licence(settings).short
    if open_roster:
        roster_clause = " who was on the roster of each edition\nand under which name,"
        record_paragraphs = f"""This folder is the open record, licensed {short} (`{licence}`). It holds
programme and institution tables, the roster files and aggregate tables.
The roster files are `roster_facts.csv` (who was on which programme roster,
with the source) and `roster_names.csv` (the names). Their rows are
person-level. They repeat what the programmes announced and what {site_name}
shows with names.

The career rows under {code} (`people.csv` and `activities.csv`) are not
deposited. They hold CV-derived rows, and they combine many published facts
into career profiles of living people.
Researchers ask for them at {request}. The author reviews each request and
provides the files under the agreement in `DUA.md`."""
        roster_carrier = "`roster_facts.csv`\nin this record carries"
        roster_where = "open"
        editions_count = "the exact number of people on its roster"
        overlap_note = " The counts are exact."
        counts_paragraph = f"""Four tables count rows of `roster_facts.csv`: `editions.csv`,
`programme_overlap.csv`, `edition_year.csv` and `entry_generation.csv`. Their
counts are exact and every cell is written. Anyone can recompute them from
`roster_facts.csv` in this record, and a rounded or withheld cell would
contradict that file. A share in `edition_year.csv` and `entry_generation.csv`
is the whole percent of the programme's entrants. `declared_size` in
`editions.csv` is the organiser's own published number and is exact.
The other tables count CV rows or people's records, which are not deposited:
`activity_kind_year.csv`, `venue_country_period.csv`, `record_depth.csv` and
`institutions.csv`. Their counts are rounded to the nearest 5. In the CV and
record-depth tables a cell under {settings.k} people is the token `suppressed`,
never 0. A share there is a whole percent computed from the rounded counts, so
it does not reveal an exact total, and a group that is at least 90% one value
is `>=90` instead of an exact share. `institutions.csv` lists the institutions
that the records of at least {settings.k} people name.
The totals above and the counts in `stats.json` (register totals and
the author's judgement counts) are exact."""
        request_heading = "How to request the career files"
        request_scope = (
            " The files provided on request are `people.csv` and\n`activities.csv`; the roster files are in this record."
        )
        withdrawal_paragraph = f"""Corrections and withdrawals go to {request}. When a person asks
for withdrawal, {site_name} takes the name and the records down, the person's
rows are left out of the next version of this record, and the author asks the
repository to withdraw the earlier versions. Copies that were already
downloaded cannot be recalled. The `gy_id` is not reused."""
        composition_paragraph = f"""The open record has programme and institution tables, the two roster files
and aggregate tables. `roster_facts.csv` and `roster_names.csv` carry `gy_id`,
and `roster_names.csv` carries the names. The open record does not contain CV
rows, the codes of the request files, or any CV-derived row about one person.
The request files are `people.csv` and `activities.csv`; they carry no names
and no `gy_id`. CV rows that
rule K1 places outside the activity list (education, employment, teaching, press,
scholarship and service) are not in the request activity file.{weight_composition}"""
        recount_sentence = (
            "The roster rows are in\nthis record, so the first-timer and entry-generation tables carry exact"
            "\ncounts and no suppressed cell."
        )
        maintenance_tail = (
            "Published versions are not rewritten. An earlier version is withdrawn only"
            "\nwhen a person asks for withdrawal (see above)."
        )
    else:
        roster_clause = ""
        record_paragraphs = f"""This folder is the open record, licensed {short} (`{licence}`). It holds
programme and institution tables and disclosure-controlled aggregate tables.
It has no person-level rows.

The roster facts (who was on which programme roster, with the source), the
names, and the career rows under {code} are not deposited.
Researchers ask for them at {request}. The author reviews each request and
provides the files under the agreement in `DUA.md`."""
        roster_carrier = "The request\nfiles carry"
        roster_where = "request"
        editions_count = "the people on its roster rounded to 5"
        overlap_note = ""
        counts_paragraph = f"""Cells under {settings.k} people in the CV and record-depth tables are the
token `suppressed`, never 0. Counts of people in the tables are rounded to the
nearest 5. The totals above and the counts in `stats.json` (register totals and
the author's judgement counts) are exact.
A share is a whole percent computed from the rounded counts, so it does not
reveal an exact total.
A group that is at least 90% one value is `>=90` instead of an exact share.
First-timers and entry generation do not use that token: a cell under
{settings.k} is left out, and a larger cell is a rounded integer.
`programme_overlap.csv` follows the same rule: a pair under {settings.k} is left out.
In `editions.csv` an edition with fewer than {settings.k} people keeps its row,
and its `n_people` is `suppressed`. `declared_size` in that file is the
organiser's own published number and is exact."""
        request_heading = "How to request the person-level files"
        request_scope = ""
        withdrawal_paragraph = f"""Corrections and withdrawals go to {request}. A person who is
hidden by request is removed from the next release. The `gy_id` is not
reused. An earlier Zenodo version cannot be edited in place, which is why
no person-level file is deposited."""
        composition_paragraph = f"""The open record has programme, institution and aggregate tables only. It
does not contain roster rows, names, `gy_id` values or CV rows. In the
request files, `people.csv` and `activities.csv` carry no names and no
`gy_id`. `roster_facts.csv` and `roster_names.csv` carry `gy_id`. CV rows that
rule K1 places outside the activity list (education, employment, teaching, press,
scholarship and service) are not in the request activity file.{weight_composition}"""
        recount_sentence = (
            f"The roster is public on\n{host}, so in the first-timer and entry-generation tables a suppressed cell"
            "\nthat anyone could recount from the roster also stops the build."
        )
        maintenance_tail = "Published versions are not rewritten."
    return f"""# Giye dataset {version}

## What this is

This deposit holds the open tables of a register of the people who took part
in Korean media art programmes.
It describes the admitted programmes,{roster_clause} the institutions that the records of
at least {settings.k} people name, and — in aggregate — when people entered
the field and what kinds of activity were published about them. It is for
description and reuse. It does not rank people, recommend anyone, or decide
who should be invited.

Words used here: the register is the whole collection, which the data paper
describes. In these files a row of `programmes.csv` is a programme (the software calls
it a frame), `gy_id` is a person's permanent identifier, `pseudonym` is the
code that changes with each release, and `operators` are a programme's
organisers.

{record_paragraphs}

People in this version: {people}. Editions: {stats["editions"]}. Rows of `programmes.csv`: {stats["programmes"]}.
A programme has more than one row when a strand of it is judged separately or when it lists
its participants on two pages. Editions are counted per row.
CV people: {stats["cv_people"]}. CV rows: {stats["cv_rows"]}.
Roster years covered: {stats["years_covered"]["min"]}–{stats["years_covered"]["max"]}. Years in the CV tables are the years the CVs state, so they start earlier and may run past the last roster year.
Counts a paper cites are in `stats.json`.{judgements_sentence}

## Who is included

A person is counted when {host} publishes them: the person is on the roster
of an admitted programme (verdict `included` or `adjacent`), the roster fact
has a source address and a collection date, and no written rule has set the
entry aside as out of scope. People hidden by request are in no file. There is no cap on how many activities one
person has. The roster is the population. A CV adds detail. It does not
admit anyone.

The roster itself is published on {host}, person by person. The entry of a
person hidden by request keeps its identifier and shows no name. {roster_carrier} the same roster as rows, with the per-person source URL and
collection date.

## How it was collected

No participants were recruited and nobody was contacted. The rows are
published information: roster pages, catalogues, press releases, and CVs
published online by the person or, for some, by a gallery or institution
that presents them. The software checks robots.txt before every request
and sends none that it disallows.{_withheld_sentence(stats)} Platforms whose terms forbid collection are not fetched. A fact
without a source URL and a collection date is not published.

## Files

| File | Where | What a row is |
|---|---|---|
| `programmes.csv` | open | One admitted programme: names, years, how participants are selected (in the language recorded), the verdict, source, organiser credit. |
| `edition_year.csv` | open | First-timers by programme and year. The table does not give the size of an edition; `editions.csv` does. |
| `entry_generation.csv` | open | Field-entry generation by programme. |
| `activity_kind_year.csv` | open | CV activity rows by kind and year. |
| `venue_country_period.csv` | open | Those rows by KR / abroad / unresolved and five-year period. |
| `record_depth.csv` | open | How full each published person's record is. |
| `institutions.csv` | open | Venues and funders that the records of at least {settings.k} people name, on any recorded line (education and employment lines included). The count is rounded to 5. |
| `programme_verdicts.csv` | open | One programme of the registry, admitted or not: names, the recorded decision, the date of the judgement, and the recorded reason against each of the five criteria (F1–F5), with an English translation where the registry holds one. |
| `editions.csv` | open | One roster edition (a programme and a year): {editions_count}, whether the registry marks the roster as partial, the size the organiser announced with the page that states it, and the first and last collection dates. |
| `programme_overlap.csv` | open | Two admitted programmes and the people who entered both (staff rows are not counted). The row with the same programme twice is that programme's own entrants.{overlap_note} |
| `stats.json` | open | Headline counts for a paper. |
| `roster_facts.csv` | {roster_where} | One published person in one admitted roster edition: `gy_id`, programme, year, source URL, collection date, and `staff` (whether the person's role in that edition was a staff role). |
| `roster_names.csv` | {roster_where} | `gy_id`, Korean name, English name, aliases. |
| `people.csv` | request | One person under {code}. No name and no `gy_id`.{weight_cell} |
| `activities.csv` | request | Activity rows (CV rows and roster appearances) under the same code. No title and no source URL. |

CSV files are UTF-8, with a header and no index column. Column names are
snake_case. Dates are `YYYY-MM-DD`. `CODEBOOK.md` defines every column of
both sets. `MANIFEST.json` gives the sha256 and row count of every file in
`open/` and `request/`, the rule ids, `k`, the git commit of the register's
source files, and the version and commit of the software that built the files.{_rule_documents_sentence(rule_documents)}

{counts_paragraph}
A CV row that the register marks as not publishable is in no open table and
not in `request/activities.csv`. A row without that mark is kept in both.

## Rights, licence and credits

{RIGHTS_SCOPE} {_rights_rest(settings)}{request_page}.{_own_paragraph(settings.licence_note)}

## How to cite

Cite this record when you use the tables. The software that built them has
its own licence (AGPL-3.0-only), which does not cover the data.

> {settings.creator_family}, {settings.creator_given}. ({version[:4]}). {settings.title} (version {version}) [Data set]. {_citation_place(settings, site)}

`CITATION.cff` is the same citation in Citation File Format.{_doi_note(settings)} To cite the pipeline, use the software
repository at {settings.repository_url}.

## {request_heading}

Read `DUA.md` before you ask.{request_scope} The author reviews each request and sends the
files to the recipient directly. There is no automatic approval and no
embargo. Use is for research. {commercial_sentence}

Send the request to {request}. Say who you are, your institution and
country, the research question, and that you have read the agreement.

## How to ask for a correction or a withdrawal

{withdrawal_paragraph}

## Further detail

The sections below follow the headings of a datasheet (Gebru et al.,
Datasheets for Datasets, doi:10.1145/3458723).

### Motivation

The register exists so later work can count participation, entry and recorded
activity without assembling the rosters again. It was built for a data paper
about the Korean media art field. It was not collected to train a model.

### Composition

{composition_paragraph}{_own_paragraph(settings.known_limits)}

### Preprocessing

Derived values (institution, country, activity kind, record depth) come from the
software's normalisation step (`giye normalize`).
The build does not change the register's source files. Entry year uses the earliest non-staff
roster year (R1–R2), in five-year bins anchored at 2000. Staff are counted on
their roster rows and stay out of the entry tables. `roster_facts.csv` marks
those rows in its `staff` column.

A quantile is not published. If a suppressed cell in the CV or record-depth
tables could be recovered by subtraction, further cells are suppressed until
it cannot. If it still can, the build stops. {recount_sentence}

### Distribution

The open record is {short}. The request files are not deposited and
not redistributed. The author provides them to one recipient under
`DUA.md`. The pseudonym key is in neither set.{_own_paragraph(settings.custody)}

Version (git commit) of the register's source files recorded on this build: `{ledger_version or "not recorded"}`.

### Maintenance

An edition is collected when the programme publishes it. The maintainer
rebuilds with `giye release`. A new version is published as a new version of
this record. {maintenance_tail}
"""


# English names of the region tags ``KR_REGION`` writes, for the codebook.
_KR_REGION_EN = {
    "서울": "Seoul",
    "경기": "Gyeonggi",
    "인천": "Incheon",
    "부산": "Busan",
    "대구": "Daegu",
    "광주": "Gwangju",
    "대전": "Daejeon",
}
# The tag the gazetteer writes for a Korean place outside the named regions, and its English value.
_KR_REGION_OTHER = "기타"
_KR_REGION_OTHER_EN = "other"


def _region_en(tag: str) -> str:
    """English value of a region tag, for the ``_en`` column beside it.

    The data column keeps the tag the register stores (Korean), and a reader
    without Korean needs the same value in English in the row itself, not only
    in the codebook. An empty tag stays empty. A tag without an English name
    stops the build, the same rule as the codebook's list of values.
    """
    if not tag:
        return ""
    if tag == _KR_REGION_OTHER:
        return _KR_REGION_OTHER_EN
    if tag not in _KR_REGION_EN:
        raise ReleaseError(f"no English name for the region tag {tag}")
    return _KR_REGION_EN[tag]


# The share cell of every summary table, after what the percent is of.
_SHARE_FROM_ROUNDED = "Computed from the rounded counts, so it does not reveal an exact total."


def _region_values() -> str:
    """The region tags with their English names, in ``KR_REGION`` order, then 기타.

    The tags are the gazetteer's (rules G1–G6): seven named regions, and 기타
    for a Korean place in any other region. A tag without an English name
    here stops the build, so a region added to the gazetteer cannot ship
    without its definition.
    """
    parts = []
    for tag in KR_REGION.values():
        if tag not in _KR_REGION_EN:
            raise ReleaseError(f"CODEBOOK.md has no English name for the region tag {tag}")
        parts.append(f"{tag} {_KR_REGION_EN[tag]}")
    parts.append(f"{_KR_REGION_OTHER} other Korean regions")
    return ", ".join(parts)


def _kind_values() -> str:
    """Every K1 kind with its one-phrase meaning, in vocabulary order.

    The text is built from ``KINDS`` and ``KIND_MEANINGS`` (giye.normalize.kinds),
    so the codebook cannot list a kind the software does not write or miss one
    it does. A kind without a meaning stops the build.
    """
    parts = []
    for kind in KINDS:
        if kind not in KIND_MEANINGS:
            raise ReleaseError(f"CODEBOOK.md has no meaning for the activity kind {kind}")
        parts.append(f"{kind} ({KIND_MEANINGS[kind]})")
    return "; ".join(parts)


# P6 (docs/RULES.md), one line per level, for both record_depth columns.
_DEPTH_LEVELS = (
    "One level per published person, the highest the person meets. "
    "1: on a programme roster and nothing more. "
    "2: a trace of the person's practice is recorded (a medium named by at least two of the person's public rows, "
    "or a collected text snippet about the person that describes the work or names a medium). "
    "3: the record has a link that is not a social-media account, or an active CV source, and no extracted CV rows. "
    "4: activity rows extracted from the person's CV are in the record."
)

# What each recorded decision means (giye.collect.frames, docs/RULES.md).
_DECISION_VALUES = (
    "included: admitted; the roster is collected and published. "
    "adjacent: an admitted strand whose listed works do not meet the purpose criterion F1 while the other criteria "
    "are met; it is published, and marked so analyses can treat it separately. "
    "excluded: examined and not admitted. "
    "no_public_roster: the programme publishes no participant list (criterion F4), so there is nothing to collect. "
    "planned: listed for a verdict that has not been made yet. "
    "A programme with any of the last three decisions is not collected and has no published roster."
)
_REASON_RECORD = (
    "The registry's recorded reason against this criterion, in the language it was recorded in. "
    "The software checks that the sentence is there and does not re-decide it."
)
_REASON_TRANSLATION = (
    "English translation of the recorded reason. A translation, not the record: the sentence in the "
    "column without `_en` is the judgement. Empty when the registry holds no translation."
)
_CRITERIA = {
    "f1_purpose": ("F1", "purpose"),
    "f2_cohort": ("F2", "cohort"),
    "f3_korea": ("F3", "territory"),
    "f4_roster": ("F4", "roster"),
    "f5_period": ("F5", "period"),
}


def _verdict_codebook_rows() -> list[tuple[str, str, str, str, str]]:
    name = "open/programme_verdicts.csv"
    rows = [
        (name, "code", "string", "frame code", "Registry code. Every programme of the registry has a row, admitted or not, in registry order."),
        (name, "name_ko", "string", "frames.yml", "Programme name as recorded."),
        (name, "name_en", "string", "frames.yml", "Programme name as recorded."),
        (name, "decision", "string", "F1–F5", f"The recorded eligibility decision. {_DECISION_VALUES}"),
        (name, "judged_at", "string", "F1–F5", "The date the registry records for the judgement, as recorded. Empty when none is recorded."),
    ]
    for column, (rule, word) in _CRITERIA.items():
        rows.append((name, column, "string", rule, f"Criterion {rule} ({word}). {_REASON_RECORD}"))
    for column, (rule, word) in _CRITERIA.items():
        rows.append((name, f"{column}_en", "string", rule, f"Criterion {rule} ({word}). {_REASON_TRANSLATION}"))
    return rows


def _codebook_rows(ipw: bool, open_roster: bool = False) -> list[tuple[str, str, str, str, str]]:
    """Every column of every CSV the build writes, for the mode that was built.

    ``open_roster`` moves the two roster files to ``open/`` and defines the
    count columns of the four roster-derived tables as exact (the rule above
    ``_open_file_names``). The other definitions are the same in both modes.
    """
    regions = _region_values()
    kinds = _kind_values()
    facts = "open/roster_facts.csv" if open_roster else "request/roster_facts.csv"
    names = "open/roster_names.csv" if open_roster else "request/roster_names.csv"
    if open_roster:
        recount = (
            "Exact because the count can be recomputed from open/roster_facts.csv (the rows with staff 0), "
            "so a rounded or omitted cell would contradict that file."
        )
        first_n = ("REL-GEO", f"Exact count of people. Every cell with at least one person is written, also a cell under k. {recount}")
        first_share = ("REL-GEO", "Integer percent of the programme's entrants, from the exact counts. Never a bound and never suppressed.")
        first_flag = ("REL-GEO", "Always no: every cell is written with its exact count.")
        gen_n = ("REL-GEO", f"Distinct people, exact. Every cell with at least one person is written, also a cell under k. {recount}")
        gen_share = ("REL-GEO", "Integer percent of that programme's entrants, from the exact counts. Never a bound and never suppressed.")
        gen_flag = ("REL-GEO", "Always no. Same rule as edition_year.csv.")
        edition_n = (
            "REL-GEO",
            (
                "Distinct published people on the roster of that edition, in any role (staff rows are counted). Exact, never "
                "rounded and never suppressed: it is the number of distinct gy_id values of that programme and year in "
                "open/roster_facts.csv, so a rounded or suppressed cell would contradict that file."
            ),
        )
        overlap_n = (
            "R1, REL-GEO",
            (
                "Distinct published people with a non-staff roster row in both programmes, exact. Staff rows (the role test "
                f"of R1) are not counted. Every pair that shares at least one person is written. {recount} Not additive: a "
                "person in three programmes is in three pairs, and the rows of a programme do not sum to its own count."
            ),
        )
        name_ko = "Korean name as recorded."
    else:
        first_n = ("D4, D5", "Rounded to 5. A cell under k is omitted, so this is never suppressed and never 0.")
        first_share = ("D3, D4", f"Integer percent of the programme's entrants, including omitted cells, or >=90. {_SHARE_FROM_ROUNDED} Never suppressed.")
        first_flag = ("D5", "no. A suppressed staff-adjusted cell would equal a roster_facts group-by, which fails the build.")
        gen_n = ("D4, D5", "Distinct people, rounded to 5. A cell under k is omitted.")
        gen_share = ("D3, D4", f"Integer percent of that programme's entrants, including omitted cells, or >=90. {_SHARE_FROM_ROUNDED} Never suppressed.")
        gen_flag = ("D5", "no. Same staff-adjusted rule as edition_year.csv.")
        edition_n = (
            "D1, D4",
            "Distinct published people on the roster of that edition, in any role (staff rows are counted), rounded to 5. The token suppressed when the count is under k; the row is kept because its other columns describe the edition.",
        )
        overlap_n = (
            "R1, D1, D4",
            "Distinct published people with a non-staff roster row in both programmes, rounded to 5. Staff rows (the role test of R1) are not counted. A pair under k is omitted, so this is never suppressed and never 0. Not additive: a person in three programmes is in three pairs, and the rows of a programme do not sum to its own count.",
        )
        name_ko = "Korean name as recorded. Names are never in the open record."
    rows = [
        ("open/programmes.csv", "code", "string", "frame code", "Admitted frames only. Excluded, planned and no_public_roster are absent here; programme_verdicts.csv lists every programme."),
        ("open/programmes.csv", "name_ko", "string", "frames.yml", "Programme name as recorded."),
        ("open/programmes.csv", "name_en", "string", "frames.yml", "Programme name as recorded."),
        ("open/programmes.csv", "years_covered", "string", "frames.yml", "The frame's years_covered text, not a computed min–max."),
        ("open/programmes.csv", "access_mode", "string", "F2", "The recorded f2_cohort sentence, kept in the language it was recorded in. Not reclassified into a code."),
        ("open/programmes.csv", "access_mode_en", "string", "F2", "English translation of access_mode. A translation, not the record. Empty when the registry holds no translation."),
        (
            "open/programmes.csv",
            "eligibility",
            "string",
            "F1–F5",
            (
                "included or adjacent. adjacent is an admitted strand whose listed works do not meet the purpose "
                "criterion F1 while the other criteria are met. It is published, and marked so analyses can treat it separately."
            ),
        ),
        ("open/programmes.csv", "source_url", "string", "frames.yml", "The programme's source page."),
        ("open/programmes.csv", "operators", "string", "G13", "name / role / source, joined by ` | `. Empty when the registry records no operator. Quote and snapshot path are not included."),
        ("open/edition_year.csv", "programme", "string", "F1–F5", "Registry code."),
        ("open/edition_year.csv", "year", "string", "R1", "Edition year, or undated."),
        ("open/edition_year.csv", "measure", "string", "D1", "first_timers only (first non-staff year in that programme). edition_size is not written."),
        ("open/edition_year.csv", "n_people", "string", *first_n),
        ("open/edition_year.csv", "share", "string", *first_share),
        ("open/edition_year.csv", "suppressed", "string", *first_flag),
        ("open/entry_generation.csv", "programme", "string", "F1–F5", "A programme the person entered (non-staff edition)."),
        ("open/entry_generation.csv", "generation", "string", "R2", "GEN-<year> or GEN-UNDATED. Five-year bins anchored at 2000, from the field entry year."),
        ("open/entry_generation.csv", "n_people", "string", *gen_n),
        ("open/entry_generation.csv", "share", "string", *gen_share),
        ("open/entry_generation.csv", "suppressed", "string", *gen_flag),
        ("open/activity_kind_year.csv", "activity_kind", "string", "K1", f"Kind of a CV-origin activity row, or unresolved (the row has no kind). Values: {kinds}. publishable no is dropped. A missing publishable is kept, as in request/activities.csv."),
        ("open/activity_kind_year.csv", "year", "string", "K1", "Year of the CV row, or undated."),
        ("open/activity_kind_year.csv", "n_people", "string", "D1, D4", "Distinct people with such a row. The cell is suppressed when this is under k, even if n_rows is large."),
        ("open/activity_kind_year.csv", "n_rows", "string", "D4", "CV rows. Additive across kinds and years. Rounded, or suppressed with the cell."),
        ("open/activity_kind_year.csv", "share", "string", "D3, D4", f"Integer percent of the CV rows in that year, >=90, or suppressed. It is suppressed whenever any cell of that year is unpublished, also on a row whose own count is published. {_SHARE_FROM_ROUNDED}"),
        ("open/activity_kind_year.csv", "suppressed", "string", "D1, D5", "yes, no, or bound (the share is given as the bound >=90)."),
        ("open/venue_country_period.csv", "venue_country", "string", "V1", "KR, abroad (a country other than KR), or unresolved (no country)."),
        ("open/venue_country_period.csv", "period", "string", "R2", "Five-year period anchored at 2000, for example 2020-2024, or undated."),
        ("open/venue_country_period.csv", "n_people", "string", "D1, D4", "Distinct people. Not additive across groups."),
        ("open/venue_country_period.csv", "n_rows", "string", "D4", "CV rows. Additive across the three groups and, with kind × year, across a period."),
        ("open/venue_country_period.csv", "share", "string", "D3, D4", f"Integer percent of the CV rows in that period, >=90, or suppressed. It is suppressed whenever any cell of that period is unpublished, also on a row whose own count is published. {_SHARE_FROM_ROUNDED}"),
        ("open/venue_country_period.csv", "suppressed", "string", "D1, D5", "yes, no, or bound (the share is given as the bound >=90)."),
        ("open/record_depth.csv", "record_depth", "string", "P6", _DEPTH_LEVELS),
        ("open/record_depth.csv", "n_people", "string", "D1, D4", "The levels partition published people."),
        ("open/record_depth.csv", "share", "string", "D3, D4", f"Integer percent of published people, >=90, or suppressed. {_SHARE_FROM_ROUNDED}"),
        ("open/record_depth.csv", "suppressed", "string", "D1, D5", "yes, no, or bound (the share is given as the bound >=90). The people total is a published margin, so a single suppressed level forces another level to be suppressed."),
        ("open/institutions.csv", "venue_id", "string", "P3", "Kept only when unrounded n_artists is at least k."),
        ("open/institutions.csv", "name", "string", "P3", "Display name of the venue entity."),
        ("open/institutions.csv", "aliases", "string", "P3", "Pipe-separated aliases from venues.csv."),
        ("open/institutions.csv", "kind", "string", "P3", "institution, funder, or another venue kind."),
        ("open/institutions.csv", "city", "string", "V1", "City, when the entity has one."),
        ("open/institutions.csv", "country", "string", "V1", "Country code, when the entity has one."),
        ("open/institutions.csv", "kr_region", "string", "G1–G6", f"Korean region of the entity. Empty when it has none or is outside Korea. Values: {regions}."),
        ("open/institutions.csv", "kr_region_en", "string", "G1–G6", f"The value of kr_region in English: the English name of the region, or {_KR_REGION_OTHER_EN} for other Korean regions. Empty when kr_region is empty."),
        ("open/institutions.csv", "n_artists", "string", "D4", "Distinct people with any recorded line that names the institution, whether or not the line is released (education and employment lines count), rounded to 5. The threshold uses the unrounded count."),
        ("open/institutions.csv", "rules", "string", "V1–V12, G7–G13", "Rule ids that built the entity, as venues.csv records them."),
        *_verdict_codebook_rows(),
        ("open/editions.csv", "programme", "string", "F1–F5", "Registry code of the programme."),
        ("open/editions.csv", "year", "string", "R1", "Edition year from the membership code, or undated for the roster rows of a programme whose code carries no year. One row per programme and year that has at least one published person on its roster."),
        ("open/editions.csv", "n_people", "string", *edition_n),
        ("open/editions.csv", "partial", "string", "F4", "yes when the registry marks the roster of that edition as partial: it was collected from a source that names only some of the participants. Otherwise no."),
        ("open/editions.csv", "declared_size", "string", "F4", "The number the organiser announced for that edition, exact, as the registry records it. It may count teams or works rather than people. Empty when the registry records none."),
        ("open/editions.csv", "declared_size_source", "string", "F4", "The page that states declared_size. Empty when there is none."),
        ("open/editions.csv", "collected_first", "string", "published_ids", "Earliest collection date (YYYY-MM-DD) among that edition's roster rows. Empty when no row has a date in that form."),
        ("open/editions.csv", "collected_last", "string", "published_ids", "Latest collection date (YYYY-MM-DD) among that edition's roster rows. Empty when no row has a date in that form."),
        ("open/programme_overlap.csv", "programme_a", "string", "F1–F5", "Registry code of an admitted programme. Each pair is written once, with programme_a before or equal to programme_b in code order."),
        ("open/programme_overlap.csv", "programme_b", "string", "F1–F5", "Registry code of an admitted programme. On a row where it equals programme_a, n_people is that programme's own entrants."),
        ("open/programme_overlap.csv", "n_people", "string", *overlap_n),
        (facts, "gy_id", "string", "published id", "The person's permanent id, as on the site. Absent from people.csv and activities.csv."),
        (facts, "frame_code", "string", "roster edition", "Membership code, usually PROGRAMME-YYYY."),
        (facts, "programme", "string", "F1–F5", "Registry code of an admitted frame (included or adjacent)."),
        (facts, "year", "string", "R1", "Edition year from the membership code. Empty when the code has none."),
        (facts, "source_url", "string", "published_ids", "The membership row's http(s) source, else the frame page."),
        (facts, "collected_at", "string", "published_ids", "The membership row's collection date, else the person's."),
        (facts, "staff", "string", "R1", "1 when the person's role on that edition is a staff role, such as organiser, curator, juror, mentor or adviser (the role test of R1), else 0. The open entry tables count the first non-staff year, so they are rebuilt from the rows with 0."),
        (names, "gy_id", "string", "published id", "The id on roster_facts.csv. One row per published person. Hidden people are absent."),
        (names, "name_ko", "string", "artists.csv", name_ko),
        (names, "name_en", "string", "artists.csv", "English name as recorded."),
        (names, "aliases", "string", "artists.csv", "Pipe-separated aliases. No pseudonym column."),
        ("request/people.csv", "pseudonym", "string", "release.pseudonym", "ps plus 32 hex characters. Random per release, or HMAC-SHA256 of the ledger id when stable_hmac."),
        ("request/people.csv", "entry_year", "string", "R1", "Earliest non-staff roster year. Empty when none is dated. No name, no gy_id."),
        ("request/people.csv", "entry_generation", "string", "R2", "GEN-<year> or GEN-UNDATED."),
        ("request/people.csv", "record_depth", "string", "P6", f"1–4. {_DEPTH_LEVELS}"),
        ("request/people.csv", "programmes", "string", "F1–F5", "Admitted programme codes, sorted, joined by `|`."),
        ("request/people.csv", "team", "string", "T1", "1 when the roster row is a team or group, else 0. A team that a roster lists under one name is one entry."),
    ]
    if ipw:
        # The method note in _codebook_text is the long description. This cell
        # only says who receives the number.
        rows.append(
            (
                "request/people.csv",
                "cv_weight",
                "string",
                "IPW",
                (
                    "Stabilised inverse-probability weight for a person with a CV activity row. "
                    "Empty when the person has no such row. Joined on the private ledger id, which is not a column."
                ),
            )
        )
    rows.extend(
        [
        ("request/activities.csv", "pseudonym", "string", "release.pseudonym", "Same token as people.csv."),
        ("request/activities.csv", "year", "string", "K1", "Four-digit year, or empty."),
        ("request/activities.csv", "activity_kind", "string", "K1", f"Kind of the row. Values: {kinds}. The file has only channel activity, so education, employment and the other off-list kinds appear only when K1 left them on that channel."),
        ("request/activities.csv", "activity_channel", "string", "K1", "Always activity. Background, hidden, and publishable no are not written. A missing publishable is kept."),
        ("request/activities.csv", "venue_id", "string", "P3, D1", "Empty unless the venue is in institutions.csv."),
        ("request/activities.csv", "venue_country", "string", "V1", "Country code, or empty."),
        ("request/activities.csv", "venue_region", "string", "G1–G6", f"Korean region of the venue, or empty. Values: {regions}."),
        ("request/activities.csv", "venue_region_en", "string", "G1–G6", f"The value of venue_region in English: the English name of the region, or {_KR_REGION_OTHER_EN} for other Korean regions. Empty when venue_region is empty."),
        ("request/activities.csv", "venue_kind", "string", "P3", "What the venue text of the line names (rule V3): institution, funder, online, place_only (only a place), title_only (only a work title), unclassified (text the rules could not classify) or empty (no venue text)."),
        ("request/activities.csv", "funder_id", "string", "P3, D1", "Empty unless that funder entity is in institutions.csv."),
        ("request/activities.csv", "event_link", "string", "P4", "Frame or edition code, or empty. Not a URL."),
        ("request/activities.csv", "origin_type", "string", "K1", "cv or roster. The source id inside a cv: origin is not copied."),
        ]
    )
    return rows


def _ipw_codebook_note(method: str) -> list[str]:
    """How ``cv_weight`` was made: the instance's own method text (``[release] ipw_method``).

    The package does not know the model that produced the weight file, so the
    description and its balance figures come from the configuration of the
    archive that made them.
    """
    return [
        "",
        "`cv_weight` on `request/people.csv` is the stabilised inverse-probability",
        "weight for a person who has a CV activity row (`origin` starting with `cv:`,",
        "channel `activity`, `publishable` not `no`), and empty otherwise. The weight",
        "file is joined on the private ledger id and written on the pseudonym. The",
        "ledger id is not in any release file. The open record has no person-level weight.",
        "`stats.json` key `ipw` holds `people_weighted` (how many people received a",
        "weight).",
        "",
        method or "The weight file's own documentation describes how the weights were made.",
    ]


# What each copied rule document defines, for the codebook's pointer.
_RULE_DOCUMENT_SCOPE = {
    "RULES.md": "the rule ids",
    "CAREER.md": "D1–D5",
    "EXPLORE.md": "R1–R2",
    "RELEASE.md": "REL-GEO and the CV weight, IPW",
    "EVALUATION.md": "how the automatic steps were checked",
}


def _rule_copies_pointer(documents: Sequence[str]) -> str:
    """The sentence that names the rule documents copied into ``open/``. Empty when none was."""
    named = [f"`{name}` ({_RULE_DOCUMENT_SCOPE[name]})" for name in documents if name in _RULE_DOCUMENT_SCOPE]
    if not named:
        return ""
    listed = named[0] if len(named) == 1 else ", ".join(named[:-1]) + " and " + named[-1]
    return f"The open record holds copies of the software's rule documents, where the rule ids are defined: {listed}. "


def _rules_pointer(repository_url: str = "", commit: str = "", documents: Sequence[str] = ()) -> str:
    """The codebook sentence that says where the rule ids are defined.

    When rule documents were copied into ``open/`` (``documents``), they are
    named first: a reader of the deposit has them at hand, and they do not
    depend on the repository staying where it is. The permalink follows.

    With a repository URL and the commit of this build, the sentence is the
    permalink of docs/RULES.md at that commit, so a reader gets the rules as
    they were when the files were built. Without a commit it names the
    repository. Without a repository URL it names the path only.
    """
    return _rule_copies_pointer(documents) + _repository_pointer(repository_url, commit)


def _repository_pointer(repository_url: str, commit: str) -> str:
    repository = (repository_url or "").rstrip("/")
    # D1–D5 are defined in docs/CAREER.md and R1–R2 in docs/EXPLORE.md; the
    # sentence named CAREER.md for both until a reader of the deposit looked.
    if repository and commit:
        return (
            f"Rule ids point at {repository}/blob/{commit}/docs/RULES.md, "
            "and beside it at docs/CAREER.md for D1–D5 and docs/EXPLORE.md for R1–R2 and docs/RELEASE.md for REL-GEO and the CV weight (IPW)."
        )
    if repository:
        return (
            f"Rule ids point at docs/RULES.md in the software repository ({repository}), "
            "and there at docs/CAREER.md for D1–D5 and docs/EXPLORE.md for R1–R2 and docs/RELEASE.md for REL-GEO and the CV weight (IPW)."
        )
    return "Rule ids point at docs/RULES.md, and at docs/CAREER.md for D1–D5 and docs/EXPLORE.md for R1–R2 and docs/RELEASE.md for REL-GEO and the CV weight (IPW)."


def _codebook_text(
    rows: Sequence[tuple[str, str, str, str, str]],
    preamble: str,
    *,
    ipw: bool,
    ipw_method: str = "",
    rules_pointer: str = "",
    open_roster: bool = False,
) -> str:
    # With an open roster the edition cell is an exact number, so it leaves this sentence.
    string_cells = (
        [
            "Types are the types of the cells. A count cell is a string because a CV",
            "or record-depth cell may be `suppressed` or `>=90` rather than a number.",
        ]
        if open_roster
        else [
            "Types are the types of the cells. A count cell is a string because a CV,",
            "record-depth or edition cell may be `suppressed` or `>=90` rather than a number.",
        ]
    )
    lines = [
        "# Codebook",
        "",
        preamble.rstrip(),
        "",
        *string_cells,
        rules_pointer or _rules_pointer(),
        "",
        "The register marks some CV rows as not publishable. Such a row is in neither",
        "open CV table (`activity_kind_year.csv`, `venue_country_period.csv`) and not in",
        "`request/activities.csv`. A row without that mark is kept in all three.",
    ]
    if ipw:
        lines.extend(_ipw_codebook_note(ipw_method))
    lines.extend(
        [
        "",
        "| File | Column | Type | Rule | Meaning |",
        "|---|---|---|---|---|",
        ]
    )
    for file, column, kind, rule, meaning in rows:
        lines.append(f"| `{file}` | `{column}` | {kind} | {rule} | {meaning} |")
    lines.append("")
    lines.append("D2 is not a column. No table publishes a quantile, a minimum or a maximum.")
    lines.append("A quantile would be written only when `quantile_allowed` is true ")
    lines.append("(at least k people on each side; the median needs 20 people at k = 10).")
    lines.append("")
    return "\n".join(lines)


def _codebook(ipw: bool, ipw_method: str = "", rules_pointer: str = "", *, open_roster: bool = False) -> str:
    return _codebook_text(
        _codebook_rows(ipw, open_roster),
        "Every column written by `giye release`. Files under `open/` are the deposit. "
        "Files under `request/` are not deposited; the author provides them on request.",
        ipw=ipw,
        ipw_method=ipw_method,
        rules_pointer=rules_pointer,
        open_roster=open_roster,
    )


def _request_codebook(ipw: bool, ipw_method: str = "", rules_pointer: str = "", *, open_roster: bool = False) -> str:
    rows = [row for row in _codebook_rows(ipw, open_roster) if row[0].startswith("request/")]
    return _codebook_text(
        rows,
        "Column definitions for the open record are in that record's `CODEBOOK.md`. "
        "This file repeats the columns of the request files.",
        ipw=ipw,
        ipw_method=ipw_method,
        rules_pointer=rules_pointer,
        open_roster=open_roster,
    )


def _dua(settings: ReleaseSettings) -> str:
    commercial = settings.commercial_use
    host = _site_host(settings.site_url)
    provider = f"{settings.creator_given} {settings.creator_family}".strip()
    commercial_clause = (
        "Commercial use is allowed under this agreement."
        if commercial
        else "Commercial use is not allowed."
    )
    # What the agreement covers follows [release] open_roster. With an open roster the two
    # roster files are in the deposit, so the agreement covers people.csv and activities.csv
    # only, clause 2 names the open roster files as something the codes must not be linked
    # to, and the sentence that allowed linking the names file to an authority file leaves
    # clause 3: that file is open and needs no permission from this agreement.
    if settings.open_roster:
        covered = """This agreement covers the request files (`request/`): `people.csv` and
`activities.csv`. They are not deposited. A requester reads this agreement
before asking. It becomes binding when the author accepts the request and the
recipient receives the files."""
        open_record = (
            f"The open record is the Zenodo deposit. It is licensed {_open_licence(settings).short}. "
            "The roster files (`roster_facts.csv` and `roster_names.csv`) are part of the open record, "
            "and this agreement does not cover them."
        )
        no_reidentification = (
            "You will not try to find out who a pseudonym in `people.csv` or `activities.csv` is, and you will not "
            "link the codes of `people.csv` or `activities.csv` to a `gy_id`, to a name or to rows of the open "
            "roster files (`roster_facts.csv` and `roster_names.csv`)."
        )
        names_linkage = ""
        why = f"""The request files hold career profiles of living people under a code, assembled from many
published facts. That is why they are not deposited and are provided under this agreement.
The roster files repeat what the programmes announced and what {host or "the public site"} shows with names,
so they are in the open record. No participants were recruited and nobody was contacted. The information was published by programmes, by the people themselves or, for some CVs, by a gallery or institution that presents them."""
    else:
        covered = """This agreement covers the request files (`request/`): `roster_facts.csv`,
`roster_names.csv`, `people.csv` and `activities.csv`. They are not
deposited. A requester reads this agreement before asking. It becomes binding
when the author accepts the request and the recipient receives the files."""
        open_record = f"The open record is the Zenodo deposit. It is licensed {_open_licence(settings).short}."
        no_reidentification = (
            "You will not try to find out who a pseudonym in `people.csv` or `activities.csv` is, and you will not "
            "try to link those rows back to a person or to a `gy_id`."
        )
        names_linkage = (
            " Linking the names in `roster_names.csv` to an authority file or to Wikidata is allowed when the "
            "accepted request names that linkage."
        )
        why = """The request files contain names and career profiles of living people, assembled from many
published facts. That is why they are not deposited. No participants were recruited and
nobody was contacted. The information was published by programmes, by the people themselves or, for some CVs, by a gallery or institution that presents them."""
    return f"""# Data-use agreement

{covered}

{open_record}

By receiving the request files you agree:

1. Research use. You will use the files for the research you named in the request, and for work that reports that research.
2. No re-identification. {no_reidentification}
3. No linkage to identify people. You will not join these files to another dataset in order to identify a person.{names_linkage} Joining to the open institution list on `venue_id` or `funder_id`, and to the open programme list on a programme code, is the use those columns were built for and is not identification of a person.
4. No redistribution. You will not publish the files, share them, or deposit them. You may publish aggregates that themselves satisfy the disclosure rules in the codebook (k = {settings.k}, no cell under k, counts rounded to 5).
5. Citation. You will cite the dataset in the form given in `CITATION.cff` of the open record, and the data paper that describes it.
6. Deletion on request. If the provider asks you to delete the files, or a person asks through {host}/request and the provider passes that on, you will delete your copies, including backups you control.
7. Contact. Requests and questions go to {host}/request.
8. Security. You will store the files on an access-controlled device or an institutional server. You will not share them through a public cloud sharing link.
9. Term. You will delete the files when the research ends or three years after you receive them, whichever comes first, and you will confirm the deletion to the provider in writing.
10. Parties. The provider is {provider}, the person named in `CITATION.cff`. The recipient is the person named in the accepted request, with their institution and country.

{commercial_clause}

{why}

The author reviews every request. There is no automatic approval and no embargo.
"""


def _column_index(ipw: bool, open_roster: bool = False) -> dict[str, set[str]]:
    """Columns the codebook claims, so a new field cannot ship undocumented."""
    found: dict[str, set[str]] = defaultdict(set)
    for line in _codebook(ipw, open_roster=open_roster).splitlines():
        if not line.startswith("| `"):
            continue
        parts = [part.strip(" `") for part in line.strip("|").split("|")]
        if len(parts) >= 2 and parts[0].endswith(".csv"):
            found[parts[0]].add(parts[1])
    return found


def _check_codebook(written: Mapping[str, list[str]], *, ipw: bool, open_roster: bool = False) -> None:
    documented = _column_index(ipw, open_roster)
    for name, fields in written.items():
        missing = [field_name for field_name in fields if field_name not in documented.get(name, set())]
        if missing:
            raise ReleaseError(f"CODEBOOK.md does not document {name}: {', '.join(missing)}")


def _count_rows(path: Path) -> int:
    with path.open(encoding="utf-8", newline="") as handle:
        return max(sum(1 for _ in csv.reader(handle)) - 1, 0)


# REL-RIGHTS (legal debate C08, 2026-12-14): what the open licence covers and what it
# does not. CC licences exclude privacy and personality rights from the grant (CC 4.0
# s. 2(b)(1)) and facts carry no copyright, so the notice says so plainly; GeoNames
# (CC BY 4.0) requires attribution for the place data used in normalisation.
RIGHTS_SCOPE = (
    "The licence covers the author's rights in these tables (the selection of programmes "
    "under written rules, identifiers, derived and aggregate tables, and any database "
    "producer's right) and in the documentation. The author claims no rights in the "
    "underlying facts or in the programmes' pages."
)
RIGHTS_REST = (
    "The licence grants no permission under data-protection, privacy or personality-rights "
    "law; anyone who identifies, profiles or contacts people named on the cited pages needs "
    "their own legal basis. Place names and administrative units in institutions.csv were "
    "normalised with data from GeoNames (geonames.org), CC BY 4.0; values were selected and "
    "modified. Programme facts come from the pages named in programmes.csv, with operators "
    "credited there. Rows can contain transcription or identity errors; report them at "
)


def _rights_rest(settings: ReleaseSettings) -> str:
    """``RIGHTS_REST`` for the mode built: with an open roster the deposit itself names people."""
    if not settings.open_roster:
        return RIGHTS_REST
    named = "people named on the cited pages"
    if named not in RIGHTS_REST:
        raise ReleaseError("the rights text no longer has the sentence the open-roster wording replaces")
    return RIGHTS_REST.replace(named, "people named in these files or on the cited pages")


def _license_notice(version: str, settings: ReleaseSettings) -> str:
    """Short licence notice. The legal code stays at the URL; it is not copied here.

    The first line names the dataset by ``[release] title``, the one title the
    citation, ``CITATION.cff`` and the Zenodo metadata also use.
    """
    who = f"{settings.creator_given} {settings.creator_family}".strip()
    licence = _open_licence(settings)
    return (
        f"{settings.title}, version {version}, by {who}.\n"
        "\n"
        f"This work is {licence.verb} the {licence.title}.\n"
        "\n"
        f"To view a copy of this license, visit {licence.legalcode}\n"
        "\n"
        f"{RIGHTS_SCOPE} {_rights_rest(settings).split(';')[0]}.\n"
    )


def _cff_plain(value: str) -> str:
    """An unquoted Citation File Format scalar when the value is a single token."""
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", value or ""):
        return value
    return json.dumps(value, ensure_ascii=False)


def _citation_place(settings: ReleaseSettings, site: str) -> str:
    """Where the citation points: the DOI link when ``[release] doi`` is set, else the site.

    A Zenodo DOI names its publisher, as APA asks for a data set in a repository.
    """
    if not settings.doi:
        return site
    publisher = "Zenodo. " if settings.doi.startswith("10.5281/zenodo.") else ""
    return f"{publisher}https://doi.org/{settings.doi}"


def _doi_note(settings: ReleaseSettings) -> str:
    """README sentence for a deposit whose DOI is not configured yet."""
    return "" if settings.doi else " Add the DOI when the record has one."


def _citation_cff(version: str, settings: ReleaseSettings) -> str:
    """Citation File Format for the open record. An empty ORCID is omitted."""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", version):
        released = version
    else:
        released = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    orcid = f'\n    orcid: "{settings.creator_orcid}"' if settings.creator_orcid else ""
    doi = f'\ndoi: "{settings.doi}"' if settings.doi else ""
    return f"""cff-version: 1.2.0
message: "If you use this dataset, please cite it as below."
type: dataset
title: {json.dumps(settings.title, ensure_ascii=False)}
version: "{version}"{doi}
date-released: {released}
license: {settings.licence}
url: "{settings.site_url}"
repository-code: "{settings.repository_url}"
authors:
  - family-names: {_cff_plain(settings.creator_family)}
    given-names: {_cff_plain(settings.creator_given)}
    affiliation: {_cff_plain(settings.creator_affiliation)}{orcid}
keywords:
  - Korean media art
  - register
  - cultural programmes
  - provenance
"""


def _request_readme(version: str, settings: ReleaseSettings) -> str:
    request = f"{settings.site_url}/request" if settings.site_url else ""
    code = _code_phrase(settings)
    weight_line = ""
    if settings.ipw_path:
        weight_line = (
            " `cv_weight` is the inverse-probability weight for a person with a CV row, and is empty otherwise."
        )
    commercial = (
        "Commercial use is allowed under the agreement."
        if settings.commercial_use
        else "Commercial use is not allowed."
    )
    # With an open roster the two roster files are in the open record, so this folder lists
    # people.csv and activities.csv only and says where the roster files are.
    if settings.open_roster:
        intro = """These files hold the career rows of the Giye register: one row per person and
one row per activity, under a code. They are not deposited on Zenodo or
anywhere else. The author provides them directly to a recipient whose request
was reviewed and accepted. The roster files (`roster_facts.csv` and
`roster_names.csv`) are in the open record and not in this folder."""
        roster_items = ""
    else:
        intro = """These files hold the person-level rows of the Giye register. They are not
deposited on Zenodo or anywhere else. The author provides them directly to a
recipient whose request was reviewed and accepted."""
        roster_items = """- `roster_facts.csv` — one row per published person and admitted roster edition: `gy_id`, `frame_code`, `programme`, `year`, the per-person `source_url` (the programme page when the person's row has no http(s) source), `collected_at`, and `staff` (`1` when the person's role in that edition was a staff role such as organiser, curator, jury or mentor, else `0`; the open entry tables count the first non-staff year).
- `roster_names.csv` — `gy_id`, `name_ko`, `name_en` and aliases for published people. People hidden by request are not listed.
"""
    return f"""# Giye request files {version}

{intro}

{roster_items}- `people.csv` — one row per published person under {code}, with entry year, entry generation, record depth, programme codes and a team flag. No names and no `gy_id`.{weight_line}
- `activities.csv` — activity-channel rows under the same code: year, kind, institution ids when the institution is in the open list, and whether the row came from a CV or a roster. No titles and no source URLs.

A row whose `publishable` is `no` is omitted from `activities.csv`. A missing `publishable` is kept. The open CV tables use that same rule.

The data-use agreement in the open record (`DUA.md`) governs these files. Use is for research. {commercial} Requests go to {request}.

`CODEBOOK.md` in this folder repeats the request columns. The open record's codebook covers both sets. `MANIFEST.json` is the same file as in the open record.
"""


def _zenodo_record(version: str, settings: ReleaseSettings) -> dict:
    """Deposit metadata for the one Zenodo record (``open/``). The DOI is Zenodo's to assign.

    An empty ``creator_orcid`` is written as ``TODO``, the same placeholder the
    deposit used before an identifier is configured. The description is
    written for the repository. A data paper has to paraphrase it; copying
    the text into the paper is not allowed.
    """
    creators = [
        {
            "name": f"{settings.creator_family}, {settings.creator_given}",
            "affiliation": settings.creator_affiliation,
            "orcid": settings.creator_orcid or "TODO",
        }
    ]
    software = {
        "identifier": settings.repository_url,
        "relation": "isCompiledBy",  # DataCite: the dataset is compiled by this software
        "scheme": "url",
        "resource_type": "software",
    }
    site = {"identifier": settings.site_url, "relation": "isDocumentedBy", "scheme": "url"}
    request = f"{settings.site_url}/request" if settings.site_url else "the site's request page"
    # What the record holds follows [release] open_roster: the deposit that was built.
    if settings.open_roster:
        holds = (
            "Programme, institution, roster and summary tables for programmes in the Korean media-art "
            "field. The roster files list who took part in which edition of an admitted programme and under "
            "which name, with the source page and the collection date, as the programmes announced it. "
            "Summary tables cover first entry, activity kind, country of activity and how "
            "complete each record is. Counts taken from the roster files are exact. In the tables that count "
            f"CV rows or records, a count of fewer than {settings.k} people is replaced by the word 'suppressed' and "
            "counts are rounded to five. "
            f"Institutions that the records of at least {settings.k} people name are included. The record also lists every programme "
            "that was examined, with the recorded decision and the reasons against the five eligibility criteria, each "
            "roster edition with its size, and how many people entered two programmes. "
            "Career rows derived from CVs, which combine many published facts into profiles of living people, "
            f"are not deposited; researchers request them at {request}. "
        )
    else:
        holds = (
            "Programme, institution and summary tables for programmes in the Korean media-art "
            "field. Summary tables cover first entry, activity kind, country of activity and how "
            "complete each record is. A count of fewer than 10 people is replaced by the word 'suppressed' and "
            "counts are rounded to five. "
            "Institutions that the records of at least 10 people name are included. The record also lists every programme "
            "that was examined, with the recorded decision and the reasons against the five eligibility criteria, each "
            "roster edition with its rounded size, and how many people entered two programmes. "
            "Person-level files (roster rows, names "
            f"and career rows) are not deposited; researchers request them at {request}. "
        )
    record = {
        "upload_type": "dataset",
        "publication_date": version if re.fullmatch(r"\d{4}-\d{2}-\d{2}", version) else "",
        # One title for the dataset ([release] title): the README citation, CITATION.cff
        # and the LICENSE line use the same string, so the record is cited under one name.
        "title": settings.title,
        "creators": creators,
        "description": (
            holds
            + RIGHTS_SCOPE
            + " "
            + _rights_rest(settings).split(";")[0]
            + ". CV lines were read into dated activity rows by a large language model "
            "(Claude, Anthropic). AI agents recomputed the effect of each normalisation rule on the "
            "register, and the author judged the output before the rule was used."
        ),
        "keywords": ["Korean media art", "register", "cultural programmes", "provenance"],
        "license": _open_licence(settings).zenodo,
        "access_right": "open",
        "language": "eng",
        "version": version,
        "related_identifiers": [software, site],
        # Zenodo shows notes on the public record, so they hold only facts about the data.
        "notes": (
            "Dataset languages: eng/kor (English column names and documentation; Korean programme, "
            "institution and personal names)."
            if settings.open_roster
            else "Dataset languages: eng/kor (English column names and documentation; Korean programme "
            "and institution names)."
        ),
    }
    if not record["publication_date"]:
        del record["publication_date"]
    return record


def _manifest_note(copied: Sequence[str], missing: Sequence[str], open_roster: bool = False) -> str:
    """The manifest's note: what the digests cover, where the roster files are when they are open, and which rule documents were or were not copied."""
    note = "sha256 covers every file in open/ and request/ except the two copies of this manifest."
    if open_roster:
        note += (
            " open_roster is true: roster_facts.csv and roster_names.csv are in open/, the counts of editions.csv,"
            " programme_overlap.csv, edition_year.csv and entry_generation.csv are exact, and request/ holds"
            " people.csv and activities.csv."
        )
    if copied:
        note += (
            f" Copied from the software's docs/ into open/, bytes unchanged, under its licence ({SOFTWARE_LICENCE}): "
            + ", ".join(copied)
            + "."
        )
    if missing:
        note += (
            " Not copied, because the build did not run from a checkout that has the document: "
            + ", ".join(f"docs/{name}" for name in missing)
            + "."
        )
    return note


# ---------------------------------------------------------------------------------------------
# Deposit texts for a first-time reader ([release] plain_texts).
#
# Why: a reviewer of the data reads the deposit alone. Rule ids (K1, REL-GEO, D1–D5 and the
# rest) and the software's own words (frame, registry, ledger) are defined only in the
# software's documents. With plain_texts the README, codebook, stats.json, MANIFEST.json and
# deposit metadata state the same facts in words, the rule documents are not copied, and
# institutions.csv has no column of rule ids. The default texts above are unchanged for the
# software's users.
# ---------------------------------------------------------------------------------------------

# The five admission criteria in words. The ids F1–F5 are kept because the column names of
# programme_verdicts.csv (f1_purpose …) and the reasons recorded there use them.
PLAIN_CRITERIA = (
    ("F1", "purpose", ("the programme's own public description states an art-and-technology, art-and-science, "
     "media art, new media or digital art purpose")),
    ("F2", "selection", "participants are chosen by an open call, a jury, a selection, an award or a residency"),
    ("F3", "Korea", "the programme is held in Korea"),
    ("F4", "roster", ("the list of participants can be checked in a public record: an official page, a catalogue "
     "or a press release")),
    ("F5", "period", ("the programme has had editions since 2010 and has run at least twice, or it ran once and "
     "represented the field that year")),
)

# CV kinds that the request activity file and the open CV tables can hold. Lines under
# education, employment, teaching and service headings are not activity rows.
_PLAIN_KINDS_LEFT_OUT = ("education", "employment", "teaching", "service")


def _plain_kind_values() -> str:
    parts = []
    for kind in KINDS:
        if kind in _PLAIN_KINDS_LEFT_OUT:
            continue
        if kind not in KIND_MEANINGS:
            raise ReleaseError(f"CODEBOOK.md has no meaning for the activity kind {kind}")
        parts.append(f"{kind} ({KIND_MEANINGS[kind]})")
    return "; ".join(parts)


_PLAIN_DEPTH = (
    "How much is recorded about the person; each person has the highest level they meet. "
    "1: on a programme roster and nothing more. "
    "2: a trace of the person's practice is recorded (a medium named by at least two of the person's public rows, "
    "or a short text about the person that describes the work or names a medium). "
    "3: the record has a link to the person's own pages (social-media accounts do not count) or a CV address, "
    "and no activity rows taken from a CV. "
    "4: activity rows taken from the person's CV are in the record."
)

_PLAIN_DECISION = (
    "included: admitted; its roster is collected and published. "
    "adjacent: a section of a programme that meets every criterion except F1, because its listed works are not "
    "described as media art; it is admitted as a row of its own and marked so analyses can treat it separately. "
    "excluded: examined and not admitted. "
    "no_public_roster: the programme publishes no participant list (F4), so nothing is collected. "
    "planned: not judged yet. "
    "Programmes with any of the last three decisions have no published roster."
)

_PLAIN_EXACT = (
    "Exact. Every cell with at least one person is written. The count can be recomputed from "
    "`roster_facts.csv` (rows with `staff` = 0)."
)


def _plain_meanings(k: int, pseudonym_mode: str) -> dict[tuple[str, str], str]:
    """The codebook meaning of every column whose default text uses an id or an internal word."""
    code = (
        "the same for a person in every release"
        if pseudonym_mode == "stable_hmac"
        else "drawn at random for each release, so codes of two releases cannot be matched"
    )
    years = "GEN-2000 (2000–2004), GEN-2005 (2005–2009) and so on, or GEN-UNDATED when no year is known"
    meanings = {
        ("open/programmes.csv", "code"): "Programme code. Only admitted programmes (decision `included` or `adjacent`) are listed; `programme_verdicts.csv` lists every programme examined.",
        ("open/programmes.csv", "years_covered"): "The years the programme has run, as recorded (text).",
        ("open/programmes.csv", "access_mode"): "How participants are selected (the reason recorded for F2), in the language it was recorded in.",
        ("open/programmes.csv", "access_mode_en"): "English translation of `access_mode`. Empty when there is none.",
        ("open/programmes.csv", "eligibility"): "`included`, or `adjacent`: a section of a programme that meets every criterion except F1 and is marked so analyses can treat it separately.",
        ("open/programmes.csv", "operators"): "Organisers of the programme as `name / role / source page`, several separated by a vertical bar. Empty when none is recorded.",
        ("open/edition_year.csv", "programme"): "Programme code.",
        ("open/edition_year.csv", "measure"): "Always `first_timers`: people whose first year as a participant (not as staff) in that programme is this year.",
        ("open/edition_year.csv", "n_people"): f"Number of people. {_PLAIN_EXACT}",
        ("open/entry_generation.csv", "programme"): "Programme code. A person is counted in every programme they entered as a participant (not as staff).",
        ("open/entry_generation.csv", "generation"): f"Five-year period of the person's first year as a participant in any admitted programme: {years}.",
        ("open/entry_generation.csv", "n_people"): f"Number of people. {_PLAIN_EXACT}",
        ("open/entry_generation.csv", "suppressed"): "Always no: every cell is written with its exact count.",
        ("open/activity_kind_year.csv", "activity_kind"): f"Kind of the CV row: {_plain_kind_values()}.",
        ("open/activity_kind_year.csv", "n_people"): f"Number of people with such a row, rounded to the nearest 5. The cell reads `suppressed` when fewer than {k} people have such a row, even if `n_rows` is large.",
        ("open/record_depth.csv", "record_depth"): _PLAIN_DEPTH,
        ("open/record_depth.csv", "suppressed"): "yes, no, or bound (the share is given as `>=90`). The total of people is published, so when one level is suppressed another one is too.",
        ("open/institutions.csv", "venue_id"): f"Identifier of the institution. Listed only when the records of at least {k} people name it.",
        ("open/institutions.csv", "name"): "Name of the institution.",
        ("open/institutions.csv", "aliases"): "Other spellings of the name found in the records, separated by a vertical bar.",
        ("open/institutions.csv", "kind"): "`institution` (a venue such as a museum, gallery or festival) or `funder`.",
        ("open/institutions.csv", "city"): "City, when known.",
        ("open/institutions.csv", "country"): "Country code (ISO 3166-1 alpha-2), when known.",
        ("open/institutions.csv", "n_artists"): f"Number of people with any recorded line that names the institution, including lines that are not released (education and employment), rounded to 5. The threshold of {k} uses the unrounded count.",
        ("open/programme_verdicts.csv", "code"): "Programme code. Every programme the author examined has a row, admitted or not.",
        ("open/programme_verdicts.csv", "decision"): f"The decision. {_PLAIN_DECISION}",
        ("open/programme_verdicts.csv", "judged_at"): "Date of the decision. Empty when none is recorded.",
        ("open/editions.csv", "programme"): "Programme code.",
        ("open/editions.csv", "year"): "Year of the edition, or `undated` for roster rows of a programme that gives no year. One row per programme and year with at least one published person.",
        ("open/editions.csv", "n_people"): "People on the roster of that edition in any role (staff included). Exact: the number of distinct `gy_id` values for that programme and year in `roster_facts.csv`.",
        ("open/editions.csv", "partial"): "yes when the only public source names some of the participants; otherwise no.",
        ("open/editions.csv", "declared_size"): "The number of participants the organiser announced for that edition. It may count teams or works. Empty when none was announced.",
        ("open/programme_overlap.csv", "programme_a"): "Programme code. Each pair is written once, with `programme_a` before or equal to `programme_b` in code order.",
        ("open/programme_overlap.csv", "programme_b"): "Programme code. When it equals `programme_a`, `n_people` is the number of people who entered that programme.",
        ("open/programme_overlap.csv", "n_people"): f"People who entered both programmes as participants (staff rows are not counted). {_PLAIN_EXACT} A person in three programmes is in three pairs, so the rows of a programme do not add up to its own count.",
        ("open/roster_facts.csv", "gy_id"): "The person's permanent identifier, as on giye.org. Not in the request files.",
        ("open/roster_facts.csv", "frame_code"): "Edition code: the programme code and, for a dated edition, the year (for example `PROGRAMME-2023`).",
        ("open/roster_facts.csv", "programme"): "Programme code of an admitted programme.",
        ("open/roster_facts.csv", "year"): "Year of the edition. Empty when the edition has no year.",
        ("open/roster_facts.csv", "source_url"): "Address of the page that lists the person for that edition, or the programme's page when no page is recorded for the row.",
        ("open/roster_facts.csv", "collected_at"): "Date the row was collected (the person's collection date when the row has none).",
        ("open/roster_facts.csv", "staff"): "1 when the person's role in that edition is a staff role, such as organiser, curator, juror, mentor or adviser; else 0. The entry tables count only rows with 0.",
        ("open/roster_names.csv", "aliases"): "Other published spellings of the name, separated by a vertical bar.",
        ("request/people.csv", "pseudonym"): f"The person's code in the request files: `ps` and 32 hexadecimal characters, {code}.",
        ("request/people.csv", "entry_year"): "First year the person took part in an admitted programme as a participant (not as staff). Empty when no year is known.",
        ("request/people.csv", "entry_generation"): f"Five-year period of `entry_year`: {years}.",
        ("request/people.csv", "record_depth"): f"1–4. {_PLAIN_DEPTH}",
        ("request/people.csv", "cv_weight"): "Inverse-probability weight for a person with CV rows (see the note above). Empty otherwise.",
        ("request/activities.csv", "pseudonym"): "Same code as in `people.csv`.",
        ("request/activities.csv", "activity_kind"): f"Kind of the row: {_plain_kind_values()}. Roster rows have the kind of the programme.",
        ("request/activities.csv", "activity_channel"): "Always `activity`.",
        ("request/activities.csv", "venue_kind"): "What the venue text of the line names: institution, funder, online, place_only (only a place), title_only (only a work title), unclassified (text that could not be classified) or empty (no venue text).",
        ("request/activities.csv", "event_link"): "Edition code (as `frame_code` in `roster_facts.csv`) of the programme edition the row refers to, or empty. Set on roster rows and on CV rows that name an edition.",
        ("request/activities.csv", "origin_type"): "`cv` (taken from the person's CV) or `roster` (an appearance on a programme roster).",
    }
    for rule, word, text in PLAIN_CRITERIA:
        column = {"F1": "f1_purpose", "F2": "f2_cohort", "F3": "f3_korea", "F4": "f4_roster", "F5": "f5_period"}[rule]
        meanings[("open/programme_verdicts.csv", column)] = (
            f"Reason recorded for criterion {rule} ({word}: {text}), in the language it was recorded in."
        )
        meanings[("open/programme_verdicts.csv", f"{column}_en")] = (
            f"English translation of `{column}`. Empty when there is none."
        )
    return meanings


# Columns a plain deposit does not write: their values are rule ids.
PLAIN_DROPPED_COLUMNS = {"open/institutions.csv": ("rules",)}

# Words that mark a text written for the software's users. A plain text that holds one stops the build.
_PLAIN_FORBIDDEN_RE = re.compile(
    r"\b(?:REL-GEO|D[1-5]|K1[a-z]?|R[12]|P[3-6][a-z]?|V\d+[a-z]?|G\d+|T1|IPW|frames?\.yml|registry|ledger|"
    r"frame(?!_code)|published_ids|venues\.csv|artists\.csv|stable_hmac|HMAC|publishable|mock review|manuscript)\b"
)


def plain_text_problems(texts: Mapping[str, str]) -> list[str]:
    """Rule ids or internal words left in a plain deposit text, as ``file: word`` lines."""
    problems = []
    for name, text in texts.items():
        for match in sorted({m.group(0) for m in _PLAIN_FORBIDDEN_RE.finditer(text)}):
            problems.append(f"{name}: {match}")
    return problems


def _plain_codebook_rows(ipw: bool, k: int, pseudonym_mode: str) -> list[tuple[str, str, str, str]]:
    meanings = _plain_meanings(k, pseudonym_mode)
    rows = []
    for file, column, kind, _rule, meaning in _codebook_rows(ipw, True):
        if column in PLAIN_DROPPED_COLUMNS.get(file, ()):
            continue
        rows.append((file, column, kind, meanings.get((file, column), meaning)))
    return rows


_PLAIN_STATS_KEYS = (
    ("people", "people in the register (published people)"),
    ("editions", "dated editions with at least one published person"),
    ("programmes", "rows of `programmes.csv`"),
    ("cv_people, cv_rows", "people with CV rows in `activities.csv`, and those rows"),
    ("cv_rows_by_kind", "CV rows and people per activity kind, rounded to 5 as in the CV tables"),
    ("cv_rows_suppressed, cv_rows_published_rounded", "CV rows in suppressed cells of `activity_kind_year.csv`, and the sum of its published rounded cells"),
    ("years_covered", "first and last roster year"),
    ("evidence_archive", ("addresses cited by the register (`cited_urls`) and how a copy of each was kept (`by_status`): "
     "`collector_or_cv_snapshot` stored when the page was collected, `fetched` stored later, `archive_org` an Internet Archive copy, "
     "`archive_link_only` the address of an Internet Archive copy only (the site's robots.txt disallows a copy), "
     "`platform_excluded` a platform whose terms forbid collection, `unavailable` no copy")),
    ("declared_roster_sizes", "editions for which the organiser announced a number of participants"),
    ("record_depth", "people per level of `record_depth.csv`"),
    ("ipw", "`people_weighted`: people in `people.csv` with a `cv_weight`"),
    ("judgements", "counts of the author's checks of automatic steps: for each step, how many cases were checked and how many were right"),
    ("cv_withheld_robots", "stored CV copies whose address robots.txt now disallows (`sources`), and the CV rows and people left out because of them (`rows`, `people`)"),
)


def _plain_codebook(ipw: bool, settings: ReleaseSettings, *, request_only: bool = False) -> str:
    k = settings.k
    rows = _plain_codebook_rows(ipw, k, settings.pseudonym)
    if request_only:
        rows = [row for row in rows if row[0].startswith("request/")]
        preamble = "Columns of the request files. The open record's `CODEBOOK.md` covers both sets."
    else:
        preamble = (
            "Every column of the open files (`open/`, the deposit) and of the request files (`request/`, "
            "provided by the author on request and not deposited)."
        )
    lines = [
        "# Codebook",
        "",
        preamble,
        "",
        ("A programme is a festival, residency, award or support scheme that selects people. An edition is one "
        "dated run of a programme. A roster is the published list of people an edition selected. Programme "
        "codes are the codes of `programmes.csv` and `programme_verdicts.csv`."),
        "",
        ("A count cell is a string. In the tables counted from CV rows or from people's records "
        f"(`activity_kind_year.csv`, `venue_country_period.csv`, `record_depth.csv`), a cell of fewer than {k} "
        "people reads `suppressed`, other counts are rounded to the nearest 5, and a group that is at least 90% "
        "one value has the share `>=90`. Tables counted from `roster_facts.csv` are exact."),
        "",
        "Rows that the author marked as not for publication are in no table and not in `request/activities.csv`.",
    ]
    if ipw:
        lines += [
            "",
            ("`cv_weight` in `request/people.csv` is the stabilised inverse-probability weight of a person who has a CV "
            "row in `request/activities.csv`, and empty otherwise. People who take part in several programmes publish "
            "CVs more often, and the weight corrects for this. The open record has no person-level weight."),
        ]
        if settings.ipw_method:
            lines += ["", settings.ipw_method]
    lines += ["", "| File | Column | Type | Meaning |", "|---|---|---|---|"]
    for file, column, kind, meaning in rows:
        lines.append(f"| `{file}` | `{column}` | {kind} | {meaning} |")
    if not request_only:
        lines += ["", "## Keys of `stats.json`", ""]
        lines += [f"- `{key}`: {text}." for key, text in _PLAIN_STATS_KEYS]
    lines.append("")
    return "\n".join(lines)


def _plain_stats(stats: dict) -> dict:
    """``stats.json`` without rule ids: the ``rules`` key of each judgement is left out."""
    out = json.loads(json.dumps(stats))
    judgements = out.get("judgements")
    if isinstance(judgements, dict):
        for value in judgements.values():
            if isinstance(value, dict):
                value.pop("rules", None)
    return out


def _n(value: object) -> str:
    """A count with thousands separators; a token such as ``suppressed`` as it is."""
    return f"{value:,}" if isinstance(value, int) and not isinstance(value, bool) else str(value)


def _withheld_sentence(stats: Mapping) -> str:
    """README sentence for ROBOTS-WITHHOLD, empty when the rule is off or left nothing out."""
    withheld = stats.get("cv_withheld_robots")
    if not withheld or not withheld.get("sources"):
        return ""
    rows, people = withheld["rows"], withheld["people"]
    rows_text = f"{rows:,}" if isinstance(rows, int) else "a suppressed number of"
    people_text = f"{people:,}" if isinstance(people, int) else "a suppressed number of"
    return (
        f" CV rows read from {withheld['sources']:,} stored CV copies whose address the host's robots.txt now"
        f" disallows are left out of this version: {rows_text} rows of {people_text} people."
    )


def _plain_readme(stats: dict, settings: ReleaseSettings, version: str, ledger_version: str, editions_rows: int) -> str:
    k = settings.k
    site = settings.site_url
    host = _site_host(site) or "the public site"
    request = f"{site}/request" if site else "the site's request page"
    short = _open_licence(settings).short
    code = _code_phrase(settings)
    criteria = "\n".join(f"- {rule} ({word}): {text}." for rule, word, text in PLAIN_CRITERIA)
    undated = editions_rows - int(stats["editions"])
    undated_note = (
        f" `editions.csv` has {editions_rows} rows: {undated} more for roster rows of a programme that gives no year."
        if undated > 0
        else ""
    )
    weight_cell = (
        " `cv_weight` is an inverse-probability weight for a person with CV rows."
        if settings.ipw_path
        else ""
    )
    commercial = "Commercial use is not allowed." if not settings.commercial_use else "Commercial use is allowed under the agreement."
    return f"""# Giye dataset {version}

## What this is

This deposit holds the open files of Giye, a register of the people who took part in Korean media art
programmes from {stats["years_covered"]["min"]} to {stats["years_covered"]["max"]}. A programme is a festival,
residency, award or support scheme that selects artists who work with electronic and digital technology. An
edition is one dated run of a programme, and its roster is the published list of the people it selected.

The deposit lists the admitted programmes, who was on the roster of each edition and under which name, with
the address of the source page and the date it was collected, and the institutions that the records of at
least {k} people name. Summary tables give when people first entered a programme and, from CVs the people
published, the kinds of activity, the countries where they took place and how much is recorded about each
person. Every programme that was examined is listed with the decision and the reasons. The register describes
the field. It does not rank people.

In this version: {_n(stats["people"])} people and teams, {_n(stats["programmes"])} rows of `programmes.csv`,
{_n(stats["editions"])} dated editions.{undated_note} CV rows: {_n(stats["cv_rows"])} of {_n(stats["cv_people"])} people.
Years of CV rows are the years the CVs state, so they start earlier and may run past the last roster year.

Words used in the files: `gy_id` is a person's permanent identifier, as on {host}. `pseudonym` is the code of a
person in the request files, {code}. A staff role is a role such as organiser, curator, juror, mentor or
adviser. `operators` are a programme's organisers.

## Which programmes are admitted

A programme is admitted when it meets five criteria:

{criteria}

A section of a programme that meets every criterion except F1 is admitted as a row of its own with the
decision `adjacent` and marked so analyses can treat it separately.

## Who is included

Everyone on the roster of an admitted programme is included, whatever their nationality or residence, when the
roster row has a source address and a collection date, and no written rule sets the entry aside as out of
scope. A team listed under one name is one entry. People who
asked to be hidden are in no file. A CV adds activity rows and does not decide who is included.

## How it was collected

No participants were recruited and nobody was contacted. The rows are published information: programme pages,
catalogues, press releases, and CVs published online by the person or, for some, by a gallery or institution
that presents them. Since 4 October 2026 the software checks robots.txt before every request and sends none that
it disallows; copies stored before that day are described under Known limits.{_withheld_sentence(stats)} Platforms whose terms forbid
collection are not fetched. A large language model read CV lines into dated activity rows. Written rules
decide when two entries are the same person and merge the spellings of a venue or a funder. The author checked
the output of the rules listed in `stats.json` under `judgements`.

## Files

| File | What a row is |
|---|---|
| `roster_facts.csv` | One person in one edition: `gy_id`, programme, year, source address, collection date, and whether the role was a staff role. |
| `roster_names.csv` | One person: `gy_id`, Korean name, English name, other spellings. |
| `programmes.csv` | One admitted programme: names, years, how participants are selected, decision, source page, organisers. |
| `programme_verdicts.csv` | One programme examined, admitted or not: the decision, its date, and the reason recorded for each criterion, with an English translation. |
| `editions.csv` | One edition: people on its roster, whether the roster is partial, the number the organiser announced with its source, collection dates. |
| `programme_overlap.csv` | Two programmes and the number of people who entered both. A row naming one programme twice gives that programme's own number. |
| `edition_year.csv` | First-time participants by programme and year. |
| `entry_generation.csv` | Participants by programme and five-year period of first entry. |
| `activity_kind_year.csv` | CV rows by activity kind and year. |
| `venue_country_period.csv` | CV rows by country of the venue (Korea, abroad, unknown) and five-year period. |
| `record_depth.csv` | People by how much is recorded about them (four levels). |
| `institutions.csv` | Venues and funders that the records of at least {k} people name, with other spellings, city and country. |
| `stats.json` | Totals of this version and the counts of the author's checks. |
| `people.csv` | Request file. One person under a code, with entry year, programmes and team mark; no name and no `gy_id`.{weight_cell} |
| `activities.csv` | Request file. Activity rows (CV rows and roster appearances) under the same code; no title and no source address. |

`CODEBOOK.md` defines every column and the keys of `stats.json`. `DUA.md` is the agreement for the request files.
`MANIFEST.json` gives the SHA-256 checksum and row count of every open and request file. CSV files are UTF-8 with
a header row. Dates are `YYYY-MM-DD`.

Tables counted from `roster_facts.csv` (`editions.csv`, `programme_overlap.csv`, `edition_year.csv`,
`entry_generation.csv`) are exact and can be recomputed from it. Tables counted from CV rows or from people's
records (`activity_kind_year.csv`, `venue_country_period.csv`, `record_depth.csv`) round counts to the nearest 5
and replace a count of fewer than {k} people with `suppressed`; if a suppressed count could be worked out from
other cells, more cells are suppressed. `institutions.csv` rounds its counts to 5.

## Rights, licence and credits

{RIGHTS_SCOPE} {_rights_rest(settings)}{request}.{_own_paragraph(settings.licence_note)}

## How to cite

> {settings.creator_family}, {settings.creator_given}. ({version[:4]}). {settings.title} (version {version}) [Data set]. {_citation_place(settings, site)}

`CITATION.cff` is the same citation in Citation File Format.{_doi_note(settings)} The software that built the
files is at {settings.repository_url} under its own licence (AGPL-3.0-only), which does not cover the data.

## How to request the career files

`people.csv` and `activities.csv` are not deposited. They combine many published facts into career profiles of
living people. Read `DUA.md`, then send a request to {request} with your name, institution, country and research
question. The author reviews each request and sends the files directly. Use is for research. {commercial}

## How to ask for a correction or a withdrawal

Corrections and withdrawals go to {request}. When a person asks for withdrawal, {host} takes the name and the
records down, the person's rows are left out of the next version of this record, and the author asks the
repository to withdraw the earlier versions. Copies that were already downloaded cannot be recalled. A `gy_id`
is never reused.

## Further detail

The sections below follow the headings of a datasheet (Gebru et al., Datasheets for Datasets,
doi:10.1145/3458723).

### Motivation

The register lets later work count participation, entry and recorded activity in the field without assembling
the rosters again.

### Composition

The open record holds the programme, institution and summary tables and the two roster files. It holds no CV
row about one person and no code of the request files. The request files carry no names and no `gy_id`. CV
lines under education, employment, teaching, press coverage, scholarship and service headings are not activity
rows.{_own_paragraph(settings.known_limits)}

### Distribution

The open record is {short}. The request files are not deposited and are provided to one recipient at a time under
`DUA.md`. No file of either set holds the key between codes and permanent identifiers.{_own_paragraph(settings.custody)}

### Maintenance

An edition is collected when the programme publishes it. A new version is published as a new version of this
record, and published versions are not changed. An earlier version is withdrawn only when a person asks for
withdrawal.
"""


def _plain_request_readme(version: str, settings: ReleaseSettings) -> str:
    request = f"{settings.site_url}/request" if settings.site_url else "the site's request page"
    code = _code_phrase(settings)
    weight = " `cv_weight` is an inverse-probability weight for a person with CV rows." if settings.ipw_path else ""
    return f"""# Giye request files {version}

These files hold the career rows of the Giye register under {code}. They are not deposited anywhere. The author
provides them to a recipient whose request was accepted, under the data use agreement (`DUA.md`) of the open
record. The roster files and the names are in the open record.

- `people.csv`: one row per person, with entry year, five-year period of entry, record depth, programme codes
  and a team mark. No names and no `gy_id`.{weight}
- `activities.csv`: one row per activity (CV rows and roster appearances), with year, kind, venue country and
  region, and the identifier of the venue or funder when it is in the open `institutions.csv`. No titles and no
  source addresses.

`CODEBOOK.md` defines the columns. `MANIFEST.json` is the same file as in the open record and gives the
SHA-256 checksum of each file, so you can check the files you received. Use is for research. Requests and
questions go to {request}.
"""


def _plain_zenodo_description(stats: dict, settings: ReleaseSettings) -> str:
    k = settings.k
    request = f"{settings.site_url}/request" if settings.site_url else "the site's request page"
    paragraphs = [
        (f"Giye is a register of the people who took part in Korean media art programmes (festivals, residencies, "
        f"awards and support schemes that select artists working with electronic and digital technology) from "
        f"{stats['years_covered']['min']} to {stats['years_covered']['max']}. This record holds the rosters of the "
        f"admitted programmes ({_n(stats['programmes'])} rows, some programmes having a section of their own): "
        f"{_n(stats['people'])} people and teams in {_n(stats['editions'])} dated editions, each roster row with the address of its source page and the date it was collected, and the "
        "names the programmes published."),
        ("Further tables list every programme examined with the decision and the reasons against five admission "
        "criteria, the size of each edition and the number the organiser announced, the people shared by each "
        "pair of programmes, first-time participants by programme and year, and the venues and funders that the "
        f"records of at least {k} people name. Summary tables count the activities in CVs that "
        f"{_n(stats['cv_people'])} of the people published online (kind of activity, country, period); in these, a "
        f"count of fewer than {k} people reads 'suppressed' and counts are rounded to five."),
        ("The CV rows of single people are not deposited, because they combine many published facts into career "
        f"profiles of living people. Researchers can request them at {request} under the data use agreement "
        "included here."),
        RIGHTS_SCOPE + " " + _rights_rest(settings).split(";")[0] + ".",
        ("A large language model (Claude, Anthropic) read CV lines into dated activity rows. The author checked "
        "the output of the rules that merge and classify records listed in stats.json under judgements."),
    ]
    return "".join(f"<p>{html.escape(p, quote=False)}</p>" for p in paragraphs)


@dataclass
class ReleaseResult:
    """Paths and the stats object of one successful build."""

    output: Path
    key_path: Path
    stats: dict
    files: list[tuple[str, int | None]] = field(default_factory=list)


def build_release(
    config: Config,
    version: str,
    *,
    rng: random.Random | None = None,
) -> ReleaseResult:
    """Write ``<data>/release/<version>/`` and the private key map.

    ``rng`` is for tests. Without it, ``per_release`` draws from ``secrets`` and
    two builds do not reuse pseudonyms. Aggregates do not use the pseudonym, so
    they stay the same. The build writes into a temporary directory and keeps
    it only after the checks pass, REL-GEO last.

    ``[release] open_roster`` is the one switch between the two tier layouts.
    It decides where ``ROSTER_FILES`` are written, puts the roster-derived
    builders in their ``exact`` mode, and is passed to the guards and to every
    text the build writes, so no file is special-cased anywhere else.
    """
    if not VERSION_RE.fullmatch(version or ""):
        raise ReleaseError("version must be a short token of letters, digits, '.', '_' or '-'")
    settings = config.release
    _open_licence(settings)  # an unknown licence stops the build before anything is written
    if settings.open_names:
        # REL-GEO: this switch never opens names. The roster layer (facts and names together)
        # is opened by open_roster, which also makes the roster-derived tables exact.
        raise ReleaseError(
            "[release] open_names = true is not allowed: under this switch names are request-only (REL-GEO) and "
            "go to request/roster_names.csv. Set open_names = false or remove it. To deposit the roster layer "
            "(roster_facts.csv and roster_names.csv) in open/, set [release] open_roster = true."
        )
    open_roster = settings.open_roster
    plain = settings.plain_texts
    if plain and not open_roster:
        raise ReleaseError("[release] plain_texts needs open_roster = true: the plain texts describe that layout")
    output = (config.data / "release" / version).resolve()
    key_path = (config.work / "release" / f"{version}_key.csv").resolve()
    if _is_inside(key_path, output):
        raise ReleaseError("the pseudonym key would be written inside the release directory")
    if not (config.processed / "activities.csv").is_file():
        raise ReleaseError(f"processed activities not found ({config.processed / 'activities.csv'}); run giye normalize")

    population, privacy = _load_population(config)
    if settings.withhold_robots_refused_cv:
        population.withheld_cv_sources = _robots_refused_cv_sources(config)
    k = settings.k
    publish_people_total = len(population.published) >= k
    depths = _depths(config, population)
    if set(depths) != population.published:
        raise ReleaseError("record depth does not cover every published person")
    roster_fields, roster = _roster_facts(population)
    programme_fields, programmes = _programmes(population, config)
    # The entrant tables are checked against the roster facts (D5): the site
    # publishes that roster, so it is the attacker's auxiliary data even when
    # roster_facts.csv is only in request/. With an open roster the four
    # roster-derived tables are exact (the rule above ``_open_file_names``).
    edition_rows, generation_rows = _entrant_tables(population, k, exact=open_roster)
    # Registry and roster tables added after the mock journal review (2026-12-14): what
    # was examined and why, how large each edition is, and how programmes share people.
    verdict_rows = _programme_verdicts(population)
    roster_edition_rows = _editions(population, roster, k, exact=open_roster)
    overlap_rows = _programme_overlap(population, k, exact=open_roster)
    # A plain deposit carries no copies of the software's rule documents (see plain_texts above).
    rule_documents, missing_documents = ({}, []) if plain else _rule_documents()
    kind_rows, country_rows, kind_cells, _country_cells, by_kind = _cv_tables(config, population, k)
    depth_rows, _depth_cells = _depth_table(depths, k, publish_total=publish_people_total)
    institution_fields, institutions, institution_ids = _institutions(config, k)
    if plain:
        dropped = PLAIN_DROPPED_COLUMNS["open/institutions.csv"]
        institution_fields = [name for name in institution_fields if name not in dropped]
        institutions = [{key: value for key, value in row.items() if key not in dropped} for row in institutions]
    pseudonym = _pseudonyms(
        sorted(population.published),
        mode=settings.pseudonym,
        secret=settings.pseudonym_secret,
        output=output,
        rng=rng,
    )
    people = _request_people(population, pseudonym, depths, config)
    ipw_on = bool(settings.ipw_path)
    ipw_stats: dict[str, object] | None = None
    if ipw_on:
        weights = _read_ipw(config.data / settings.ipw_path)
        weighted = _attach_cv_weights(people, pseudonym, _cv_ledger_ids(config, population), weights)
        # The weight-file path is an instance path and is not written.
        ipw_stats = {"people_weighted": weighted}
    activities = _request_activities(config, population, pseudonym, institution_ids)
    roster_names = _request_roster_names(population)
    _check_roster_names(roster_names, population)

    edition_fields = ["programme", "year", "measure", "n_people", "share", "suppressed"]
    generation_fields = ["programme", "generation", "n_people", "share", "suppressed"]
    kind_fields = ["activity_kind", "year", "n_people", "n_rows", "share", "suppressed"]
    country_fields = ["venue_country", "period", "n_people", "n_rows", "share", "suppressed"]
    depth_fields = ["record_depth", "n_people", "share", "suppressed"]
    people_fields = ["pseudonym", "entry_year", "entry_generation", "record_depth", "programmes", "team"]
    if ipw_on:
        people_fields.append("cv_weight")
    activity_fields = [
        "pseudonym",
        "year",
        "activity_kind",
        "activity_channel",
        "venue_id",
        "venue_country",
        "venue_region",
        "venue_region_en",
        "venue_kind",
        "funder_id",
        "event_link",
        "origin_type",
    ]
    for fields in (
        edition_fields,
        generation_fields,
        kind_fields,
        country_fields,
        depth_fields,
        EDITION_FIELDS,
        OVERLAP_FIELDS,
    ):
        bad = AGGREGATE_FORBIDDEN & set(fields)
        if bad:
            raise ReleaseError(f"D5: an aggregate column could hold an identifier: {', '.join(sorted(bad))}")

    secrets = _ledger_secrets(config)
    frame_codes = set(population.admitted_codes)
    for row in roster:
        if row.get("frame_code"):
            frame_codes.add(row["frame_code"])
        if row.get("programme"):
            frame_codes.add(row["programme"])
    regions = {row["venue_region"] for row in activities if row.get("venue_region")}
    _assert_clear(
        restricted_leaks(
            {
                "people.csv": (people_fields, people),
                "activities.csv": (activity_fields, activities),
            },
            secrets,
            frame_codes=frame_codes,
            venue_ids=institution_ids,
            regions=regions,
        ),
        "request tier",
    )
    # A CV URL that is also a programme page is that page, not a CV row.
    programme_urls = {row["source_url"] for row in programmes if row.get("source_url")}
    open_tables = {
        "programmes.csv": (programme_fields, programmes),
        "edition_year.csv": (edition_fields, edition_rows),
        "entry_generation.csv": (generation_fields, generation_rows),
        "activity_kind_year.csv": (kind_fields, kind_rows),
        "venue_country_period.csv": (country_fields, country_rows),
        "record_depth.csv": (depth_fields, depth_rows),
        "institutions.csv": (institution_fields, institutions),
        "programme_verdicts.csv": (VERDICT_FIELDS, verdict_rows),
        "editions.csv": (EDITION_FIELDS, roster_edition_rows),
        "programme_overlap.csv": (OVERLAP_FIELDS, overlap_rows),
    }
    roster_tables = {
        "roster_facts.csv": (roster_fields, roster),
        "roster_names.csv": (ROSTER_NAME_FIELDS, roster_names),
    }
    if set(roster_tables) != set(ROSTER_FILES):
        raise ReleaseError("the roster tables written are not the tables ROSTER_FILES names")
    career_tables = {
        "people.csv": (people_fields, people),
        "activities.csv": (activity_fields, activities),
    }
    # The one place the roster layer is assigned to a tier.
    if open_roster:
        open_tables.update(roster_tables)
        request_tables = career_tables
    else:
        request_tables = {**roster_tables, **career_tables}
    if set(open_tables) != _open_file_names(open_roster):
        raise ReleaseError("the open tables written are not the tables OPEN_FILES names")
    # A roster row's own source is a roster source like the programme page: a CV URL that
    # equals one is that source, not a CV row. It matters only when those rows are open.
    roster_sources = set(programme_urls)
    if open_roster:
        roster_sources |= {row["source_url"] for row in roster if row.get("source_url")}
    _assert_clear(_open_cv_leaks(open_tables, secrets, roster_sources), "open tier")
    _check_codebook(
        {
            **{f"open/{name}": fields for name, (fields, _rows) in open_tables.items()},
            **{f"request/{name}": fields for name, (fields, _rows) in request_tables.items()},
        },
        ipw=ipw_on,
        open_roster=open_roster,
    )
    judgements: dict | None = None
    if settings.judgements_path:
        judgements = _read_judgements(
            config.data / settings.judgements_path,
            id_prefix=config.id_prefix,
            ledger_tokens=secrets["ledger_ids"] | secrets["gy_ids"],
        )
    stats = _stats(
        population=population,
        roster=roster,
        programmes=programmes,
        depths=depths,
        depth_rows=depth_rows,
        by_kind=by_kind,
        kind_cells=kind_cells,
        k=k,
        config=config,
        ipw=ipw_stats,
        judgements=judgements,
        withheld=_withheld_stats(config, population, k) if settings.withhold_robots_refused_cv else None,
    )
    if plain:
        stats = _plain_stats(stats)
    ledger_version = _ledger_version(config)
    software = software_state()
    rules_pointer = _rules_pointer(settings.repository_url, str(software["commit"]), list(rule_documents))
    open_texts = {
        "README.md": _datasheet(stats, settings, version, ledger_version, list(rule_documents)),
        "LICENSE": _license_notice(version, settings),
        "CITATION.cff": _citation_cff(version, settings),
        "CODEBOOK.md": _codebook(ipw_on, settings.ipw_method, rules_pointer, open_roster=open_roster),
        "DUA.md": _dua(settings),
    }
    request_texts = {
        "README.md": _request_readme(version, settings),
        "CODEBOOK.md": _request_codebook(ipw_on, settings.ipw_method, rules_pointer, open_roster=open_roster),
    }
    open_zenodo = _zenodo_record(version, settings)
    manifest_note = _manifest_note(list(rule_documents), missing_documents, open_roster)
    if plain:
        open_texts["README.md"] = _plain_readme(stats, settings, version, ledger_version, len(roster_edition_rows))
        open_texts["CODEBOOK.md"] = _plain_codebook(ipw_on, settings)
        request_texts = {
            "README.md": _plain_request_readme(version, settings),
            "CODEBOOK.md": _plain_codebook(ipw_on, settings, request_only=True),
        }
        open_zenodo["description"] = _plain_zenodo_description(stats, settings)
        manifest_note = (
            "sha256 covers every file in open/ and request/ except the two copies of this manifest. open/ is the "
            "deposit; request/ holds people.csv and activities.csv, which the author provides on request."
        )
        _assert_clear(
            plain_text_problems(
                {
                    **{f"open/{name}": text for name, text in open_texts.items()},
                    **{f"request/{name}": text for name, text in request_texts.items()},
                    "open/stats.json": json.dumps(stats, ensure_ascii=False),
                    "MANIFEST.json note": manifest_note,
                    "zenodo description": open_zenodo["description"],
                }
            ),
            "plain texts",
        )
    published_name_tokens: set[str] = set()
    for ledger_id in population.published:
        published_name_tokens |= _person_name_tokens(population.artists[ledger_id])
    _assert_clear(
        open_name_leaks(
            # The roster files are not read here when they are open files: published names are
            # their content. Every other open table and text is scanned as before.
            {name: table for name, table in open_tables.items() if name not in ROSTER_FILES},
            # The copied rule documents are not read here. They are the software's own published
            # text, not derived from the register, and their ordinary words (a model's name, column
            # words) equal name tokens. The identifier and hidden-person scans still read them.
            {**open_texts, "stats.json": json.dumps(stats, ensure_ascii=False)},
            published_name_tokens,
            creator_given=settings.creator_given,
            creator_family=settings.creator_family,
            repository_url=settings.repository_url,
        ),
        "open names",
    )
    blob = "\n".join(open_texts.values()) + "\n".join(request_texts.values())
    blob += json.dumps(stats, ensure_ascii=False)
    blob += json.dumps(open_zenodo, ensure_ascii=False)
    for fields, rows in open_tables.values():
        blob += "\n".join(",".join(row.get(column, "") for column in fields) for row in rows)
    blob += "\n".join(",".join(row.get(column, "") for column in roster_fields) for row in roster)
    blob += "\n".join(",".join(row.get(column, "") for column in people_fields) for row in people)
    blob += "\n".join(",".join(row.get(column, "") for column in ROSTER_NAME_FIELDS) for row in roster_names)
    # Activities are large. Scan them from the row objects, not one giant string, for hidden tokens.
    _assert_clear(_hidden_leaks(blob, privacy), "release text")
    # Chunk so a large activity table is still scanned for hidden tokens.
    hidden_buf: list[str] = []
    for row in activities:
        hidden_buf.append(",".join(row.get(column, "") for column in activity_fields))
        if len(hidden_buf) >= 5000:
            _assert_clear(_hidden_leaks("\n".join(hidden_buf), privacy), "request activities")
            hidden_buf = []
    if hidden_buf:
        _assert_clear(_hidden_leaks("\n".join(hidden_buf), privacy), "request activities")

    tmp = output.parent / f".{version}.tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    try:
        (tmp / "open").mkdir()
        (tmp / "request").mkdir()
        (tmp / "zenodo").mkdir()
        for tier, tables in (("open", open_tables), ("request", request_tables)):
            for name, (fields, rows) in tables.items():
                write_csv(path=tmp / tier / name, fields=fields, rows=rows)
        for name, text in open_texts.items():
            write_text_atomic(tmp / "open" / name, text)
        for name, text in request_texts.items():
            write_text_atomic(tmp / "request" / name, text)
        # Bytes unchanged: the copy has to be the document the commit holds, not a re-encoded text.
        for name, content in rule_documents.items():
            (tmp / "open" / name).write_bytes(content)
        # The paper's number source lives in the open record so the deposit carries it.
        _write_json(tmp / "open" / "stats.json", stats)
        _write_json(tmp / "zenodo" / "open.zenodo.json", open_zenodo)
        manifest_files = {}
        for path in sorted(tmp.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(tmp).as_posix()
            # zenodo/ is deposit metadata, not a file of either tier.
            if relative.startswith("zenodo/"):
                continue
            entry: dict[str, object] = {"sha256": _sha256(path)}
            if path.suffix == ".csv":
                entry["rows"] = _count_rows(path)
            manifest_files[relative] = entry
        manifest = {
            "version": version,
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "ledger_version": ledger_version,
            # Which code built the files: name, version, commit, and whether src/ had uncommitted changes.
            "software": software,
            **({} if plain else {"rule_ids": list(RULE_IDS)}),
            "k": k,
            "licence": settings.licence,
            # ``open_names`` is not written: it is always false (true stops the build), and beside
            # ``open_roster: true`` it read as if the name file were withheld.
            "open_roster": open_roster,
            "pseudonym": settings.pseudonym,
            "commercial_use": settings.commercial_use,
            "tiers": {"open": "zenodo", "request": REQUEST_TIER},
            "note": manifest_note,
            "counts": {name: manifest_files[name]["rows"] for name in manifest_files if name.endswith(".csv")},
            "files": manifest_files,
        }
        manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        write_text_atomic(tmp / "open" / "MANIFEST.json", manifest_text)
        write_text_atomic(tmp / "request" / "MANIFEST.json", manifest_text)
        release_text = "\n".join(
            path.read_text(encoding="utf-8", errors="replace")
            for path in sorted(tmp.rglob("*"))
            if path.is_file() and path.suffix != ".csv"
        )
        _assert_clear(_hidden_leaks(release_text, privacy), "release documents")
        # REL-GEO on the bytes as written: every file in open/ and the deposit metadata.
        deposited = sorted(path for path in (tmp / "open").rglob("*") if path.is_file())
        deposited.append(tmp / "zenodo" / "open.zenodo.json")
        headers: dict[str, list[str]] = {}
        deposited_texts: dict[str, str] = {}
        for path in deposited:
            label = path.relative_to(tmp / "open").as_posix() if path.parent == tmp / "open" else "../zenodo/open.zenodo.json"
            deposited_texts[label] = path.read_text(encoding="utf-8", errors="replace")
            if path.suffix == ".csv":
                with path.open(encoding="utf-8", newline="") as handle:
                    headers[label] = next(csv.reader(handle), [])
        _assert_clear(
            open_person_level_leaks(
                headers,
                deposited_texts,
                id_prefix=config.id_prefix,
                open_roster=open_roster,
                ledger_ids=secrets["ledger_ids"],
            ),
            "REL-GEO",
        )
        if output.exists():
            shutil.rmtree(output)
        tmp.rename(output)
    except Exception:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        raise
    key_rows = [
        {"ledger_id": ledger_id, "gy_id": population.artists[ledger_id].get("gy_id") or "", "pseudonym": pseudonym[ledger_id]}
        for ledger_id in sorted(population.published)
    ]
    write_csv(path=key_path, fields=["ledger_id", "gy_id", "pseudonym"], rows=key_rows)
    if _is_inside(key_path, output):
        raise ReleaseError("the pseudonym key was written inside the release directory")
    files = []
    for path in sorted(output.rglob("*")):
        if path.is_file():
            rows_n = _count_rows(path) if path.suffix == ".csv" else None
            files.append((path.relative_to(output).as_posix(), rows_n))
    return ReleaseResult(output=output, key_path=key_path, stats=stats, files=files)
