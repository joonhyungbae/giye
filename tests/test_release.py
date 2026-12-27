# SPDX-License-Identifier: AGPL-3.0-only
"""Dataset release on fictitious rows. No real people and no network."""

from __future__ import annotations

import csv
import hashlib
import json
import random
import warnings
from pathlib import Path
from urllib.parse import quote

import pytest

import giye
from giye.collect.frames import load_frames
from giye.config import ConfigWarning, ReleaseSettings, load
from giye.export import release
from giye.export.release import (
    Cell,
    ReleaseError,
    apply_disclosure,
    build_release,
    name_tokens,
    open_name_leaks,
    open_person_level_leaks,
    quantile_allowed,
    restricted_leaks,
    round_to_5,
    rounded_share,
    software_state,
)
from giye.ledger.io import write_csv
from giye.ledger.schemas import (
    ACTIVITIES_FIELDS,
    ARTISTS_FIELDS,
    CV_SOURCES_FIELDS,
    LINKS_FIELDS,
    MEMBERSHIP_FIELDS,
    REVIEW_FIELDS,
    SCOPE_FIELDS,
    empty_row,
)
from giye.normalize.gazetteer import KR_REGION
from giye.normalize.kinds import KIND_MEANINGS, KINDS

ROOT = Path(__file__).resolve().parents[1]

# deploy/giye.production.toml points at the maintainer's private copy of the field file (data/ is
# not in the public repository), so the tests that load it run only where that file exists.
needs_production_field = pytest.mark.skipif(
    not (ROOT / "data" / "field" / "field.toml").exists(),
    reason="the production config needs the private field file",
)
_REAL_GIT_OUTPUT = release._git_output


@pytest.fixture(autouse=True)
def _no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Builds in this file see no git checkout, so no test depends on the state of this repository."""
    monkeypatch.setattr(release, "_git_output", lambda arguments, cwd: None)


@pytest.fixture(autouse=True)
def _no_docs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Builds in this file copy no rule document unless a test names a docs directory.

    Like ``_no_git``: a test about a table must not depend on what the
    documents of this repository happen to say.
    """
    monkeypatch.setattr(release, "_source_checkout_docs", lambda: None)


TITLE = "Untitled Example Work"
CV_URL = "https://cv.example.org/secret-page"
HIDDEN_EN = "Hidden Example"
HIDDEN_KO = "숨은예시사람"
OUTSIDE = "Outside Example"
SKIPPED = "Skipped Example"

FRAMES = """
version: 1
frames:
  - code: EXAMPLE-ALPHA
    name_en: Example Alpha
    name_ko: 예시 알파
    source_url: https://example.org/alpha
    years_covered: "2020-2021"
    operators:
      - name_ko: ""
        name_en: Example Institute
        role: organiser
        source_url: https://example.org/alpha
        snapshot_path: data/raw/example/page.html
        quote: Organised by Example Institute
    eligibility:
      decision: included
      f1_purpose: The page states the field.
      f2_cohort: Residents are selected by an open call and a jury.
      f3_territory: Held in the configured territory.
      f4_roster: The alumni page lists participants.
      f5_period: Editions in 2020 and 2021.
  - code: EXAMPLE-BETA
    name_en: Example Beta
    name_ko: 예시 베타
    source_url: https://example.org/beta
    years_covered: "2022"
    eligibility:
      decision: adjacent
      f1_purpose: The page does not state the field.
      f2_cohort: Fellows are selected by a jury.
      f3_territory: Held in the configured territory.
      f4_roster: The fellows page is public.
      f5_period: An edition in 2022.
      note: Adjacent because F1 is not met.
  - code: EXAMPLE-SKIP
    name_en: Example Skip
    name_ko: 예시 제외
    source_url: https://example.org/skip
    years_covered: "2019"
    eligibility:
      decision: excluded
      f1_purpose: The notice states the field.
      f2_cohort: No cohort is selected.
      f3_territory: Held in the configured territory.
      f4_roster: No participant list is published.
      f5_period: A single notice.
      note: Excluded because F2 and F4 fail.
"""


def _config(tmp_path: Path, release: str = "") -> Path:
    if not release:
        release = """
open_names = false
pseudonym = "per_release"
licence = "CC-BY-4.0"
commercial_use = false
k = 10
"""
    path = tmp_path / "giye.toml"
    path.write_text(
        f"""
[archive]
name = "Synthetic media-art field"
id_prefix = "GY"
territory = "KR"
languages = ["en"]

[paths]
data = "{(tmp_path / "data").as_posix()}"
frames = "frames.yml"

[release]
{release}
""",
        encoding="utf-8",
    )
    (tmp_path / "frames.yml").write_text(FRAMES, encoding="utf-8")
    return path


def _person(number: int, **extra: str) -> dict[str, str]:
    row = empty_row(
        ARTISTS_FIELDS,
        ledger_id=f"LED-{number:04d}",
        gy_id=f"GY-{number:06d}",
        name_ko=f"예시인물{number:02d}",
        name_en=f"Example Person {number:02d}",
        source_url="https://example.org/alpha",
        collected_at="2020-06-01",
    )
    row.update(extra)
    return row


def _write_ledger(tmp_path: Path) -> None:
    artists = [_person(number, reviewer_note="members=a|b" if number == 1 else "") for number in range(1, 16)]
    artists.append(
        _person(99, name_ko=HIDDEN_KO, name_en=HIDDEN_EN, status="HIDDEN_BY_REQUEST", gy_id="GY-000099")
    )
    artists.append(_person(88, name_ko="", name_en=OUTSIDE, gy_id="GY-000088"))
    artists.append(_person(77, name_ko="", name_en=SKIPPED, gy_id="GY-000077"))
    membership = []
    for number in range(1, 13):
        membership.append(
            empty_row(
                MEMBERSHIP_FIELDS,
                ledger_id=f"LED-{number:04d}",
                frame_code="EXAMPLE-ALPHA-2020",
                source_url="https://example.org/alpha/2020",
                collected_at="2020-06-01",
            )
        )
    for number in range(13, 16):
        membership.append(
            empty_row(
                MEMBERSHIP_FIELDS,
                ledger_id=f"LED-{number:04d}",
                frame_code="EXAMPLE-ALPHA-2021",
                source_url="https://example.org/alpha/2021",
                collected_at="2021-06-01",
            )
        )
    membership.append(
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id="LED-0099",
            frame_code="EXAMPLE-ALPHA-2020",
            source_url="https://example.org/alpha/2020",
            collected_at="2020-06-01",
        )
    )
    membership.append(
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id="LED-0088",
            frame_code="EXAMPLE-ALPHA-2020",
            source_url="https://example.org/alpha/2020",
            collected_at="2020-06-01",
        )
    )
    membership.append(
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id="LED-0077",
            frame_code="EXAMPLE-SKIP-2019",
            source_url="https://example.org/skip",
            collected_at="2019-06-01",
        )
    )
    activities = []
    for number in range(1, 16):
        activities.append(
            empty_row(
                ACTIVITIES_FIELDS,
                activity_id=f"act-{number}",
                ledger_id=f"LED-{number:04d}",
                title=TITLE if number == 1 else f"Example Work {number}",
                year="2020",
                activity_type="group_exhibition",
                origin="cv:CV-DEMO",
                source_url=CV_URL,
                publishable="yes",
            )
        )
    activities.append(
        empty_row(
            ACTIVITIES_FIELDS,
            activity_id="act-roster",
            ledger_id="LED-0001",
            title="Roster Only Title",
            year="2020",
            activity_type="other",
            origin="EXAMPLE-ALPHA-2020",
            role="participant",
            publishable="yes",
        )
    )
    activities.append(
        empty_row(
            ACTIVITIES_FIELDS,
            activity_id="act-edu",
            ledger_id="LED-0001",
            title="Hidden Education Title",
            year="2010",
            activity_type="other",
            origin="cv:CV-DEMO",
            publishable="no",
        )
    )
    ledger = tmp_path / "data" / "ledger"
    write_csv(path=ledger / "artists.csv", fields=ARTISTS_FIELDS, rows=artists)
    write_csv(path=ledger / "frame_membership.csv", fields=MEMBERSHIP_FIELDS, rows=membership)
    write_csv(path=ledger / "activities.csv", fields=ACTIVITIES_FIELDS, rows=activities)
    write_csv(
        path=ledger / "links.csv",
        fields=LINKS_FIELDS,
        rows=[empty_row(LINKS_FIELDS, link_id="L1", ledger_id="LED-0001", url=CV_URL, link_type="cv")],
    )
    write_csv(
        path=ledger / "cv_sources.csv",
        fields=CV_SOURCES_FIELDS,
        rows=[empty_row(CV_SOURCES_FIELDS, source_id="CV-DEMO", ledger_id="LED-0001", url=CV_URL, active="true")],
    )
    write_csv(
        path=ledger / "scope.csv",
        fields=SCOPE_FIELDS,
        rows=[empty_row(SCOPE_FIELDS, ledger_id="LED-0088", scope="out", criterion="F1")],
    )
    processed = tmp_path / "data" / "processed"
    cv_rows = []
    for number in range(1, 16):
        cv_rows.append(
            {
                "ledger_id": f"LED-{number:04d}",
                "year": "2020",
                "origin": "cv:CV-DEMO",
                "activity_kind": "group_exhibition",
                "activity_channel": "activity",
                "venue_id": "VEN-BIG",
                "funder_id": "VEN-BIG",
                "venue_country": "KR",
                "venue_region": "서울",
                "venue_kind": "institution",
                "event_link": "EXAMPLE-ALPHA-2020",
                "publishable": "yes",
            }
        )
    cv_rows.append(
        {
            "ledger_id": "LED-0001",
            "year": "2020",
            "origin": "EXAMPLE-ALPHA-2020",
            "activity_kind": "other",
            "activity_channel": "activity",
            "venue_id": "VEN-SMALL",
            "funder_id": "VEN-SMALL",
            "venue_country": "US",
            "venue_region": "",
            "venue_kind": "institution",
            "event_link": "EXAMPLE-ALPHA-2020",
            "publishable": "yes",
        }
    )
    cv_rows.append(
        {
            "ledger_id": "LED-0001",
            "year": "2010",
            "origin": "cv:CV-DEMO",
            "activity_kind": "education",
            "activity_channel": "background",
            "venue_id": "VEN-BIG",
            "funder_id": "",
            "venue_country": "KR",
            "venue_region": "",
            "venue_kind": "institution",
            "event_link": "",
            "publishable": "no",
        }
    )
    # Activity-channel row the open CV tables and the request activities file both drop.
    cv_rows.append(
        {
            "ledger_id": "LED-0001",
            "year": "1999",
            "origin": "cv:CV-DEMO",
            "activity_kind": "award",
            "activity_channel": "activity",
            "venue_id": "VEN-BIG",
            "funder_id": "",
            "venue_country": "KR",
            "venue_region": "",
            "venue_kind": "institution",
            "event_link": "",
            "publishable": "no",
        }
    )
    write_csv(
        path=processed / "activities.csv",
        fields=list(cv_rows[0]),
        rows=cv_rows,
    )
    write_csv(
        path=processed / "venues.csv",
        fields=["venue_id", "name", "aliases", "kind", "city", "country", "kr_region", "n_rows", "n_artists", "rules"],
        rows=[
            {
                "venue_id": "VEN-BIG",
                "name": "Example Museum",
                "aliases": "EM",
                "kind": "institution",
                "city": "Seoul",
                "country": "KR",
                "kr_region": "서울",
                "n_rows": "20",
                "n_artists": "12",
                "rules": "V4",
            },
            {
                "venue_id": "VEN-SMALL",
                "name": "Example Room",
                "aliases": "",
                "kind": "institution",
                "city": "Busan",
                "country": "KR",
                "kr_region": "부산",
                "n_rows": "4",
                "n_artists": "4",
                "rules": "V1",
            },
        ],
    )
    write_csv(
        path=processed / "artist_attributes.csv",
        fields=["ledger_id", "field", "value", "rule", "evidence", "evidence_url"],
        rows=[
            {
                "ledger_id": f"LED-{number:04d}",
                "field": "record_depth",
                "value": "1",
                "rule": "P6 record depth",
                "evidence": "",
                "evidence_url": "",
            }
            for number in range(1, 16)
        ],
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _text(root: Path) -> str:
    parts = []
    for path in sorted(root.rglob("*")):
        if path.is_file():
            parts.append(path.read_text(encoding="utf-8"))
    return "\n".join(parts)


def test_fictitious_release_suppresses_small_cells_and_keeps_identifiers_out(tmp_path: Path):
    _write_ledger(tmp_path)
    result = build_release(load(_config(tmp_path)), "v1", rng=random.Random(1))
    output = result.output
    assert not (output / "open" / "roster_facts.csv").exists()
    roster = _rows(output / "request" / "roster_facts.csv")
    assert list(roster[0]) == ["gy_id", "frame_code", "programme", "year", "source_url", "collected_at", "staff"]
    assert {row["staff"] for row in roster} == {"0"}
    assert len(roster) == 15
    assert {row["programme"] for row in roster} == {"EXAMPLE-ALPHA"}
    assert sum(row["year"] == "2020" for row in roster) == 12
    assert HIDDEN_EN not in _text(output) and HIDDEN_KO not in _text(output)
    assert OUTSIDE not in _text(output) and SKIPPED not in _text(output)
    assert "GY-000099" not in _text(output) and "GY-000088" not in _text(output)
    assert CV_URL not in _text(output)
    assert TITLE not in _text(output)
    assert "cv:CV-DEMO" not in _text(output)
    assert "data/raw/example/page.html" not in (output / "open" / "programmes.csv").read_text(encoding="utf-8")

    programmes = _rows(output / "open" / "programmes.csv")
    assert {row["code"] for row in programmes} == {"EXAMPLE-ALPHA", "EXAMPLE-BETA"}
    alpha = next(row for row in programmes if row["code"] == "EXAMPLE-ALPHA")
    assert alpha["eligibility"] == "included"
    assert "open call" in alpha["access_mode"]
    # No translation in this registry: the English cell is there and empty.
    assert alpha["access_mode_en"] == ""
    assert "Example Institute" in alpha["operators"]
    assert "organiser" in alpha["operators"]

    edition = _rows(output / "open" / "edition_year.csv")
    assert edition
    assert all(row["measure"] == "first_timers" for row in edition)
    assert all(row["measure"] != "edition_size" for row in edition)
    first_2020 = next(row for row in edition if row["year"] == "2020")
    assert first_2020["n_people"] == "10" and first_2020["suppressed"] == "no"
    # 12 of 15 entrants: the share is the rounded 10 over the rounded 15, not 80.
    assert first_2020["share"] == "67"
    assert all(row["year"] != "2021" for row in edition)
    assert all(row["suppressed"] == "no" for row in edition)
    assert all(row["n_people"] != "suppressed" and row["share"] != "suppressed" for row in edition)

    institutions = _rows(output / "open" / "institutions.csv")
    assert [row["venue_id"] for row in institutions] == ["VEN-BIG"]
    assert institutions[0]["n_artists"] == "10"
    # The region tag is kept as stored and repeated in English beside it.
    assert (institutions[0]["kr_region"], institutions[0]["kr_region_en"]) == ("서울", "Seoul")

    people = _rows(output / "request" / "people.csv")
    activities = _rows(output / "request" / "activities.csv")
    assert list(people[0]) == [
        "pseudonym",
        "entry_year",
        "entry_generation",
        "record_depth",
        "programmes",
        "team",
    ]
    assert "cv_weight" not in _text(output)
    assert len(people) == 15
    assert all(row["pseudonym"].startswith("ps") for row in people)
    assert {row["team"] for row in people} == {"0", "1"}
    assert all(row["activity_channel"] == "activity" for row in activities)
    assert {(row["venue_region"], row["venue_region_en"]) for row in activities} == {("서울", "Seoul"), ("", "")}
    assert "education" not in {row["activity_kind"] for row in activities}
    assert "VEN-SMALL" not in {row["venue_id"] for row in activities}
    assert "VEN-SMALL" not in {row["funder_id"] for row in activities}
    assert "VEN-BIG" in {row["venue_id"] for row in activities}
    assert {row["origin_type"] for row in activities} == {"cv", "roster"}
    assert all(row["year"] != "1999" for row in activities)
    assert "award" not in {row["activity_kind"] for row in activities}
    names = _rows(output / "request" / "roster_names.csv")
    assert list(names[0]) == ["gy_id", "name_ko", "name_en", "aliases"]
    assert len(names) == 15
    assert not (output / "open" / "roster_names.csv").exists()
    assert not (output / "docs").exists()
    assert sorted(path.name for path in (output / "request").iterdir()) == [
        "CODEBOOK.md",
        "MANIFEST.json",
        "README.md",
        "activities.csv",
        "people.csv",
        "roster_facts.csv",
        "roster_names.csv",
    ]
    assert not result.key_path.is_relative_to(output)
    key = _rows(result.key_path)
    assert {row["pseudonym"] for row in key} == {row["pseudonym"] for row in people}
    assert "GY-000001" in {row["gy_id"] for row in key}

    manifest = json.loads((output / "open" / "MANIFEST.json").read_text(encoding="utf-8"))
    assert (output / "request" / "MANIFEST.json").read_bytes() == (output / "open" / "MANIFEST.json").read_bytes()
    digest = hashlib.sha256((output / "request" / "roster_facts.csv").read_bytes()).hexdigest()
    assert manifest["files"]["request/roster_facts.csv"]["sha256"] == digest
    assert manifest["files"]["request/roster_facts.csv"]["rows"] == 15
    assert manifest["files"]["request/roster_names.csv"]["rows"] == 15
    assert manifest["files"]["open/programmes.csv"]["rows"] == 2
    assert "open/roster_facts.csv" not in manifest["files"]
    assert "open/MANIFEST.json" not in manifest["files"]
    assert not any(name.startswith(("restricted/", "zenodo/")) for name in manifest["files"])
    assert manifest["tiers"] == {"open": "zenodo", "request": "provided by the author on request; not deposited"}
    assert "REL-GEO" in manifest["rule_ids"] and "REL-URL" not in manifest["rule_ids"]
    assert manifest["k"] == 10
    assert "D1" in manifest["rule_ids"]
    assert manifest["software"] == {"name": "giye", "version": giye.__version__, "commit": "", "dirty": False}
    dua = (output / "open" / "DUA.md").read_text(encoding="utf-8")
    assert "TODO" not in dua
    assert "CC BY 4.0" in dua
    assert "Commercial use is not allowed." in dua
    assert "request files" in dua and "restricted record" not in dua
    assert "8. Security." in dua and "9. Term." in dua and "10. Parties." in dua
    assert "The provider is Archive Example, the person named in `CITATION.cff`." in dua
    for text in (dua, _text(output / "open"), _text(output / "request")):
        for word in ("exempt", "anonymous", "anonymised"):
            assert word not in text.lower()
    readme = (output / "open" / "README.md").read_text(encoding="utf-8")
    assert "It has no person-level rows." in readme
    assert "career rows under a code that changes with each release are not deposited" in readme
    license_text = (output / "open" / "LICENSE").read_text(encoding="utf-8")
    assert "https://creativecommons.org/licenses/by/4.0/legalcode" in license_text
    assert "by Archive Example." in license_text
    citation = (output / "open" / "CITATION.cff").read_text(encoding="utf-8")
    assert "family-names: Example" in citation and "given-names: Archive" in citation
    assert "orcid:" not in citation
    stats = json.loads((output / "open" / "stats.json").read_text(encoding="utf-8"))
    assert stats["people"] == 15
    assert "ipw" not in stats
    assert "judgements" not in stats and "judgements" not in readme
    assert "external_coverage" not in stats
    assert stats["programmes"] == 2
    open_zenodo = json.loads((output / "zenodo" / "open.zenodo.json").read_text(encoding="utf-8"))
    assert open_zenodo["upload_type"] == "dataset" and open_zenodo["license"] == "cc-by-4.0"
    assert open_zenodo["access_right"] == "open"
    assert "not deposited" in open_zenodo["description"]
    assert all(item["scheme"] != "doi" for item in open_zenodo["related_identifiers"])
    assert open_zenodo["creators"][0]["orcid"] == "TODO"


def test_noncommercial_licence_reaches_every_open_text(tmp_path: Path):
    _write_ledger(tmp_path)
    path = _config(
        tmp_path,
        """
open_names = false
pseudonym = "per_release"
licence = "CC-BY-NC-4.0"
commercial_use = false
k = 10
""",
    )
    output = build_release(load(path), "nc", rng=random.Random(1)).output
    readme = (output / "open" / "README.md").read_text(encoding="utf-8")
    # "CC BY 4.0" also appears in the GeoNames credit, which is GeoNames' own licence.
    assert "licensed CC BY-NC 4.0" in readme and "licensed CC BY 4.0" not in readme
    assert "licensed CC BY-NC 4.0" in (output / "open" / "DUA.md").read_text(encoding="utf-8")
    license_text = (output / "open" / "LICENSE").read_text(encoding="utf-8")
    assert "Attribution-NonCommercial 4.0 International License" in license_text
    assert "https://creativecommons.org/licenses/by-nc/4.0/legalcode" in license_text
    assert "license: CC-BY-NC-4.0" in (output / "open" / "CITATION.cff").read_text(encoding="utf-8")
    open_zenodo = json.loads((output / "zenodo" / "open.zenodo.json").read_text(encoding="utf-8"))
    assert open_zenodo["license"] == "cc-by-nc-4.0"


def test_unknown_licence_stops_the_build_before_writing(tmp_path: Path):
    _write_ledger(tmp_path)
    path = _config(
        tmp_path,
        """
licence = "CC-BY-SA-4.0"
""",
    )
    config = load(path)
    with pytest.raises(ReleaseError, match="CC-BY-SA-4.0"):
        build_release(config, "sa", rng=random.Random(1))
    assert not (config.data / "release" / "sa").exists()


def test_names_stay_out_of_open_and_out_of_the_request_roster(tmp_path: Path):
    _write_ledger(tmp_path)
    result = build_release(load(_config(tmp_path)), "nonames", rng=random.Random(1))
    header = (result.output / "request" / "roster_facts.csv").read_text(encoding="utf-8").splitlines()[0]
    assert "name_ko" not in header and "name_en" not in header
    assert "예시인물" not in _text(result.output / "open")
    assert "Example Person" not in _text(result.output / "open")
    assert "예시인물01" in (result.output / "request" / "roster_names.csv").read_text(encoding="utf-8")


def test_open_names_true_stops_the_build(tmp_path: Path):
    """REL-GEO: names are request-only, so the switch that put them in open/ is refused."""
    _write_ledger(tmp_path)
    config = load(
        _config(
            tmp_path,
            """
open_names = true
pseudonym = "per_release"
licence = "CC-BY-4.0"
commercial_use = false
k = 10
""",
        )
    )
    with pytest.raises(ReleaseError, match="request-only"):
        build_release(config, "names", rng=random.Random(1))
    assert not (config.data / "release" / "names").exists()
    assert not (config.data / "release" / ".names.tmp").exists()


def test_no_restricted_directory_and_no_restricted_deposit_metadata(tmp_path: Path):
    _write_ledger(tmp_path)
    output = build_release(load(_config(tmp_path)), "tiers", rng=random.Random(1)).output
    assert sorted(path.name for path in output.iterdir()) == ["open", "request", "zenodo"]
    assert not (output / "restricted").exists()
    assert [path.name for path in (output / "zenodo").iterdir()] == ["open.zenodo.json"]
    assert not (output / "zenodo" / "restricted.zenodo.json").exists()
    assert "restricted" not in _text(output / "open").lower()
    assert "TODO-restricted" not in (output / "zenodo" / "open.zenodo.json").read_text(encoding="utf-8")


def test_open_files_have_no_person_column_and_no_person_id(tmp_path: Path):
    """REL-GEO on a real build: no gy_id-like column in an open CSV, no GY- id in any open file."""
    _write_ledger(tmp_path)
    output = build_release(load(_config(tmp_path)), "geo", rng=random.Random(1)).output
    person_columns = {"gy_id", "pseudonym", "ledger_id", "name_ko", "name_en"}
    for path in sorted((output / "open").iterdir()):
        text = path.read_text(encoding="utf-8")
        assert "GY-0" not in text, path.name
        if path.suffix == ".csv":
            header = set(text.splitlines()[0].split(","))
            # The programme's own name, on the two programme tables only.
            programme_tables = {"programmes.csv", "programme_verdicts.csv"}
            allowed = {"name_ko", "name_en"} if path.name in programme_tables else set()
            assert not (header & person_columns) - allowed, path.name
    assert "GY-0" not in (output / "zenodo" / "open.zenodo.json").read_text(encoding="utf-8")
    assert "GY-000001" in (output / "request" / "roster_facts.csv").read_text(encoding="utf-8")


def test_rel_geo_rejects_a_person_column_or_a_person_id():
    assert open_person_level_leaks({"programmes.csv": ["code", "name_ko", "name_en"]}, {}) == []
    assert open_person_level_leaks({"edition_year.csv": ["gy_id", "year"]}, {}) == [
        "open/edition_year.csv has person-level columns ['gy_id']"
    ]
    assert open_person_level_leaks({"institutions.csv": ["name_en", "pseudonym"]}, {}) == [
        "open/institutions.csv has person-level columns ['name_en', 'pseudonym']"
    ]
    assert open_person_level_leaks({}, {"README.md": "See GY-000042 for an example."}) == [
        "open/README.md contains a person id"
    ]
    assert open_person_level_leaks({}, {"README.md": "XX-000042"}, id_prefix="XX") == [
        "open/README.md contains a person id"
    ]
    assert open_person_level_leaks({}, {"README.md": "gy_id, GY-12, EXAMPLE-ALPHA-2020"}) == []


def test_rel_geo_stops_a_build_whose_open_text_carries_a_person_id(tmp_path: Path):
    _write_ledger(tmp_path)
    frames = tmp_path / "frames.yml"
    config_path = _config(tmp_path)
    frames.write_text(
        frames.read_text(encoding="utf-8").replace(
            "Residents are selected by an open call and a jury.",
            "Residents such as GY-000003 are selected by an open call and a jury.",
        ),
        encoding="utf-8",
    )
    config = load(config_path)
    with pytest.raises(ReleaseError, match="REL-GEO"):
        build_release(config, "geo-id", rng=random.Random(1))
    assert not (config.data / "release" / "geo-id").exists()


def test_stable_hmac_repeats_and_per_release_follows_the_rng(tmp_path: Path):
    _write_ledger(tmp_path)
    secret = tmp_path / "pseudonym.key"
    secret.write_text("test-secret\n", encoding="utf-8")
    config = load(
        _config(
            tmp_path,
            f"""
open_names = false
pseudonym = "stable_hmac"
pseudonym_secret = "{secret.as_posix()}"
licence = "CC-BY-4.0"
commercial_use = false
k = 10
""",
        )
    )
    first = build_release(config, "h1")
    second = build_release(config, "h2")
    assert _rows(first.key_path) == _rows(second.key_path)
    per = load(_config(tmp_path))
    again = build_release(per, "p1", rng=random.Random(1))
    same = build_release(per, "p2", rng=random.Random(1))
    other = build_release(per, "p3", rng=random.Random(2))
    assert _rows(again.key_path) == _rows(same.key_path)
    assert _rows(again.key_path) != _rows(other.key_path)


def test_quantile_allowed_thresholds():
    assert quantile_allowed(100, 0.9, 10)
    assert quantile_allowed(100, 0.1, 10)
    assert quantile_allowed(20, 0.5, 10)
    assert quantile_allowed(99, 0.9, 10) is False
    assert quantile_allowed(19, 0.5, 10) is False


def test_quantile_rule_and_secondary_suppression():
    assert quantile_allowed(19, 0.5, 10) is False
    assert quantile_allowed(20, 0.5, 10) is True
    assert quantile_allowed(39, 0.25, 10) is False
    assert quantile_allowed(40, 0.25, 10) is True
    assert quantile_allowed(99, 0.1, 10) is False
    assert quantile_allowed(100, 0.1, 10) is True
    assert quantile_allowed(1000, 0.0, 10) is False
    cells = {("small",): Cell(3), ("large",): Cell(12)}
    apply_disclosure(cells, [], [], [( [("small",), ("large",)], "people")], 10)
    assert cells[("small",)].status == "suppress"
    assert cells[("large",)].status == "suppress"
    only = {("only",): Cell(3)}
    apply_disclosure(only, [], [], [([("only",)], "people")], 10)
    assert only[("only",)].status == "suppress"


def test_restricted_scan_rejects_a_copied_title():
    secrets = {
        "names": {"Example Person 01"},
        "gy_ids": {"GY-000001"},
        "ledger_ids": {"LED-0001"},
        "urls": {"https://cv.example.org/secret-page"},
        "titles": {"Untitled Example Work"},
        "cv_origins": set(),
        "cv_urls": set(),
    }
    reasons = restricted_leaks(
        {"activities.csv": (["pseudonym", "year"], [{"pseudonym": "ps" + "ab" * 16, "year": "Untitled Example Work"}])},
        secrets,
        frame_codes=set(),
        venue_ids=set(),
        regions=set(),
    )
    assert any("title" in reason for reason in reasons)


@needs_production_field
def test_production_config_reads_the_release_table():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConfigWarning)
        config = load(ROOT / "deploy" / "giye.production.toml")
    assert not caught
    assert config.release.open_names is False
    assert config.release.pseudonym == "per_release"
    assert config.release.licence == "CC-BY-NC-4.0"
    assert config.release.commercial_use is False
    assert config.release.k == 10
    assert config.release.ipw_path == "work/record_depth/ipw.csv"
    assert config.release.title == "Giye: A Source-Linked Register of the People of Korean Media Art, 2000–2026"
    # Author decision 2026-12-14 (evening): the roster files are deposited openly.
    assert config.release.open_roster is True


def _append(path: Path, extra: list[dict[str, str]]) -> None:
    rows = _rows(path)
    write_csv(path=path, fields=list(rows[0]), rows=[*rows, *extra])


def test_staff_adjusted_cells_and_publishable_are_symmetric(tmp_path: Path):
    """Under-k roster cells are absent. A staff-adjusted count at or above k is rounded.

    A CV kind × year cell under k stays suppressed. publishable no is absent
    from the open CV table and from request activities. A missing
    publishable is kept in both.
    """
    _write_ledger(tmp_path)
    config_path = _config(
        tmp_path,
        """
open_names = false
pseudonym = "per_release"
licence = "CC-BY-4.0"
commercial_use = false
k = 10
""",
    )
    frames = tmp_path / "frames.yml"
    frames.write_text(
        frames.read_text(encoding="utf-8").replace(
            "    source_url: https://example.org/beta\n",
            "    source_url: ''\n    collector: transcribed\n",
            1,
        ),
        encoding="utf-8",
    )
    _append(tmp_path / "data" / "ledger" / "artists.csv", [_person(16)])
    _append(
        tmp_path / "data" / "ledger" / "frame_membership.csv",
        [
            empty_row(
                MEMBERSHIP_FIELDS,
                ledger_id="LED-0016",
                frame_code="EXAMPLE-ALPHA-2010",
                source_url="https://example.org/alpha/2010",
                collected_at="2010-06-01",
            )
        ],
    )
    _append(
        tmp_path / "data" / "ledger" / "activities.csv",
        [
            empty_row(
                ACTIVITIES_FIELDS,
                activity_id="act-staff",
                ledger_id="LED-0012",
                title="Staff Role Title",
                year="2020",
                activity_type="other",
                origin="EXAMPLE-ALPHA-2020",
                role="curator",
                publishable="yes",
            )
        ],
    )
    _append(
        tmp_path / "data" / "processed" / "artist_attributes.csv",
        [
            {
                "ledger_id": "LED-0016",
                "field": "record_depth",
                "value": "1",
                "rule": "P6 record depth",
                "evidence": "",
                "evidence_url": "",
            }
        ],
    )
    _append(
        tmp_path / "data" / "processed" / "activities.csv",
        [
            {
                "ledger_id": "LED-0001",
                "year": "2015",
                "origin": "cv:CV-DEMO",
                "activity_kind": "performance",
                "activity_channel": "activity",
                "venue_id": "",
                "funder_id": "",
                "venue_country": "KR",
                "venue_region": "",
                "venue_kind": "",
                "event_link": "",
                "publishable": "yes",
            },
            {
                "ledger_id": "LED-0002",
                "year": "2012",
                "origin": "cv:CV-DEMO",
                "activity_kind": "residency",
                "activity_channel": "activity",
                "venue_id": "",
                "funder_id": "",
                "venue_country": "KR",
                "venue_region": "",
                "venue_kind": "",
                "event_link": "",
                "publishable": "",
            },
        ],
    )
    write_csv(
        path=tmp_path / "data" / "work" / "declared_roster_sizes.csv",
        fields=["frame", "edition", "size", "unit", "source_url", "quote", "snapshot_path", "status", "reason"],
        rows=[
            {
                "frame": "EXAMPLE-BETA",
                "edition": "2018",
                "size": "1",
                "unit": "people",
                "source_url": "https://example.org/beta-rejected",
                "quote": "Rejected quote",
                "snapshot_path": "data/raw/rejected.html",
                "status": "rejected",
                "reason": "",
            },
            {
                "frame": "EXAMPLE-BETA",
                "edition": "2022",
                "size": "9",
                "unit": "people",
                "source_url": "https://example.org/beta-late",
                "quote": "Late quote names nobody",
                "snapshot_path": "data/raw/late.html",
                "status": "accepted",
                "reason": "",
            },
            {
                "frame": "EXAMPLE-BETA",
                "edition": "2019",
                "size": "4",
                "unit": "people",
                "source_url": "https://example.org/beta-early",
                "quote": "Early quote",
                "snapshot_path": "data/raw/early.html",
                "status": "accepted",
                "reason": "",
            },
        ],
    )
    result = build_release(load(config_path), "staff1", rng=random.Random(1))
    output = result.output
    edition = _rows(output / "open" / "edition_year.csv")
    assert all(row["measure"] != "edition_size" for row in edition)
    assert all(row["year"] not in {"2010", "2021"} for row in edition)
    first_2020 = next(row for row in edition if row["year"] == "2020")
    assert first_2020["n_people"] == "10"
    # 11 of 15 non-staff entrants: the rounded 10 over the rounded 15, not 73.
    assert first_2020["share"] == "67"
    assert first_2020["suppressed"] == "no"
    # The role test's result is on the request roster, so the entry tables can be rebuilt (R1).
    staff_rows = [row for row in _rows(output / "request" / "roster_facts.csv") if row["staff"] == "1"]
    assert [(row["gy_id"], row["frame_code"]) for row in staff_rows] == [("GY-000012", "EXAMPLE-ALPHA-2020")]
    generations = _rows(output / "open" / "entry_generation.csv")
    assert all(row["generation"] != "GEN-2010" for row in generations)
    gen_2020 = next(row for row in generations if row["generation"] == "GEN-2020")
    assert gen_2020["n_people"] == "15" and gen_2020["suppressed"] == "no"
    assert gen_2020["share"] == ">=90"
    assert all("suppressed" not in (row["n_people"], row["share"]) for row in [*edition, *generations])
    kinds = _rows(output / "open" / "activity_kind_year.csv")
    performance = next(row for row in kinds if row["activity_kind"] == "performance")
    assert performance["year"] == "2015"
    assert performance["n_people"] == "suppressed" and performance["suppressed"] == "yes"
    residency = next(row for row in kinds if row["activity_kind"] == "residency")
    assert residency["suppressed"] == "yes"
    assert all(row["activity_kind"] != "award" for row in kinds)
    activities = _rows(output / "request" / "activities.csv")
    assert all(row["year"] != "1999" for row in activities)
    assert any(row["year"] == "2012" and row["activity_kind"] == "residency" for row in activities)
    names = _rows(output / "request" / "roster_names.csv")
    assert list(names[0]) == ["gy_id", "name_ko", "name_en", "aliases"]
    assert len(names) == 16
    assert not (output / "open" / "roster_names.csv").exists()
    assert not (output / "open" / "roster_facts.csv").exists()
    header = (output / "request" / "roster_facts.csv").read_text(encoding="utf-8").splitlines()[0]
    assert "name_ko" not in header
    assert "Example Person" not in _text(output / "open")
    beta = next(row for row in _rows(output / "open" / "programmes.csv") if row["code"] == "EXAMPLE-BETA")
    assert beta["source_url"] == "https://example.org/beta-early"
    assert "data/raw/" not in beta["source_url"]
    assert "Early quote" not in (output / "open" / "programmes.csv").read_text(encoding="utf-8")
    alpha = next(row for row in _rows(output / "open" / "programmes.csv") if row["code"] == "EXAMPLE-ALPHA")
    assert alpha["source_url"] == "https://example.org/alpha"
    stats = json.loads((output / "open" / "stats.json").read_text(encoding="utf-8"))
    assert stats["years_covered"] == {"min": 2010, "max": 2021}
    assert stats["declared_roster_sizes"]
    assert all("collected" not in row for row in stats["declared_roster_sizes"])
    assert {row["edition"] for row in stats["declared_roster_sizes"]} == {"2019", "2022"}


def test_name_tokens_keep_hangul_syllables_and_reversed_latin_parts():
    assert name_tokens("김하늘") == {"김하늘"}
    assert name_tokens("김") == set()
    assert name_tokens("Ann") == set()
    assert name_tokens("Anna") == {"anna"}
    assert name_tokens("Haneul Kim") == {"haneulkim", "kimhaneul"}
    assert name_tokens("TIME+") == {"time"}
    # The programme slug contains the four-letter name. The open-file check does
    # not report it, because the label is the whole slug, not the name.
    assert open_name_leaks(
        {"programmes.csv": (["source_url"], [{"source_url": "https://example.org/apedock/"}])},
        {},
        name_tokens("DOCK"),
    ) == []
    leaks = open_name_leaks(
        {},
        {"LICENSE": "Giye open census tables, version v1, by Example Author.\n", "NOTE.md": "collection time"},
        name_tokens("Example Author") | name_tokens("TIME+"),
        creator_given="Example",
        creator_family="Author",
    )
    assert leaks == []
    prose = open_name_leaks({}, {"NOTE.md": "The artist is Haneul Kim."}, name_tokens("Haneul Kim"))
    assert prose == ["open/NOTE.md contains a published name"]
    dock = open_name_leaks(
        {"programmes.csv": (["source_url"], [{"source_url": "https://example.org/dock"}])},
        {},
        name_tokens("DOCK"),
    )
    assert dock == ["open/programmes.csv column source_url contains a published name"]
    encoded = open_name_leaks(
        {"institutions.csv": (["rules"], [{"rules": "https://example.org/artists/" + quote("김하늘")}])},
        {},
        name_tokens("김하늘"),
    )
    assert encoded == ["open/institutions.csv column rules contains a published name"]
    programme = open_name_leaks(
        {
            "programmes.csv": (
                ["name_en", "source_url"],
                [{"name_en": "Haneul Kim", "source_url": "https://example.org/alpha"}],
            )
        },
        {},
        name_tokens("Haneul Kim"),
    )
    assert programme == []


def test_request_roster_keeps_the_per_person_source_and_open_has_none(tmp_path: Path):
    """request/roster_facts.csv keeps a per-person URL that embeds the person's name.

    The old REL-URL rule withheld such a URL from the open roster. The roster
    is no longer deposited, so the request file keeps it, and no open file
    carries it. A membership without an http(s) source falls back to the
    programme page.
    """
    _write_ledger(tmp_path)
    artists_path = tmp_path / "data" / "ledger" / "artists.csv"
    artists = _rows(artists_path)
    by_id = {row["ledger_id"]: row for row in artists}
    by_id["LED-0005"]["name_en"] = "Haneul Kim"
    write_csv(path=artists_path, fields=ARTISTS_FIELDS, rows=artists)
    membership_path = tmp_path / "data" / "ledger" / "frame_membership.csv"
    membership = _rows(membership_path)
    personal = {
        "LED-0001": "https://example.org/artists/" + quote("예시인물01"),
        "LED-0002": "https://example.org/roster/02-person-example",
        "LED-0005": "https://haneulkim.example.org/shared",
        "LED-0007": "local/roster-note.txt",
    }
    for row in membership:
        if row["ledger_id"] in personal and row["frame_code"] == "EXAMPLE-ALPHA-2020":
            row["source_url"] = personal[row["ledger_id"]]
    write_csv(path=membership_path, fields=MEMBERSHIP_FIELDS, rows=membership)
    output = build_release(load(_config(tmp_path)), "persource", rng=random.Random(1)).output
    roster = {
        row["gy_id"]: row
        for row in _rows(output / "request" / "roster_facts.csv")
        if row["frame_code"] == "EXAMPLE-ALPHA-2020"
    }
    assert roster["GY-000001"]["source_url"] == personal["LED-0001"]
    assert roster["GY-000002"]["source_url"] == personal["LED-0002"]
    assert roster["GY-000005"]["source_url"] == personal["LED-0005"]
    assert roster["GY-000007"]["source_url"] == "https://example.org/alpha"
    assert "source_withheld" not in roster["GY-000001"]
    assert not (output / "request" / "roster_sources_withheld.csv").exists()
    open_text = _text(output / "open")
    assert quote("예시인물01") not in open_text and "예시인물01" not in open_text
    assert "haneulkim" not in open_text.lower()
    assert "02-person-example" not in open_text
    assert "source_withheld" not in open_text
    assert "roster_sources_withheld" not in open_text


def test_open_name_check_rejects_a_name_in_prose(tmp_path: Path):
    _write_ledger(tmp_path)
    config_path = _config(tmp_path)
    frames = tmp_path / "frames.yml"
    frames.write_text(
        frames.read_text(encoding="utf-8").replace(
            "Residents are selected by an open call and a jury.",
            "Example Person 01 is selected by an open call and a jury.",
        ),
        encoding="utf-8",
    )
    try:
        build_release(load(config_path), "names-in-prose", rng=random.Random(1))
    except ReleaseError as exc:
        assert "published name" in str(exc)
    else:
        raise AssertionError("a published name in the programme sentence was accepted")


def test_ipw_weight_joins_through_the_key_and_stays_off_the_open_record(tmp_path: Path):
    """cv_weight is filled only for a person with a CV row.

    The weight file is joined on the private ledger id. That id is not
    written. A person the file names, but who has no CV row, stays empty.
    The open record gets the count, not the weights and not the path of the weight file.
    """
    _write_ledger(tmp_path)
    processed = tmp_path / "data" / "processed" / "activities.csv"
    activities = _rows(processed)
    for row in activities:
        if row["ledger_id"] == "LED-0015" and row["origin"].startswith("cv:"):
            row["origin"] = "EXAMPLE-ALPHA-2021"
    write_csv(path=processed, fields=list(activities[0]), rows=activities)
    ipw_rel = "work/record_depth/ipw.csv"
    write_csv(
        path=tmp_path / "data" / ipw_rel,
        fields=["ledger_id", "weight", "p_hat", "p_clipped"],
        rows=[
            {"ledger_id": "LED-0001", "weight": "1.23451", "p_hat": "0.20", "p_clipped": "0.20"},
            {"ledger_id": "LED-0002", "weight": "2.34562", "p_hat": "0.10", "p_clipped": "0.10"},
            {"ledger_id": "LED-0015", "weight": "8.88881", "p_hat": "0.30", "p_clipped": "0.30"},
            {"ledger_id": "LED-0099", "weight": "9.87653", "p_hat": "0.40", "p_clipped": "0.40"},
        ],
    )
    result = build_release(
        load(
            _config(
                tmp_path,
                f"""
open_names = false
pseudonym = "per_release"
licence = "CC-BY-4.0"
commercial_use = false
k = 10
ipw_path = "{ipw_rel}"
ipw_method = "Example model of having CV rows on programme and cohort; 3 covariates stay unbalanced."
""",
            )
        ),
        "ipw1",
        rng=random.Random(1),
    )
    output = result.output
    people = _rows(output / "request" / "people.csv")
    assert list(people[0]) == [
        "pseudonym",
        "entry_year",
        "entry_generation",
        "record_depth",
        "programmes",
        "team",
        "cv_weight",
    ]
    key = {row["ledger_id"]: row["pseudonym"] for row in _rows(result.key_path)}
    by_pseudo = {row["pseudonym"]: row for row in people}
    assert by_pseudo[key["LED-0001"]]["cv_weight"] == "1.23451"
    assert by_pseudo[key["LED-0002"]]["cv_weight"] == "2.34562"
    assert by_pseudo[key["LED-0015"]]["cv_weight"] == ""
    assert by_pseudo[key["LED-0003"]]["cv_weight"] == ""
    assert "LED-0099" not in key
    assert sum(bool(row["cv_weight"]) for row in people) == 2
    release_text = _text(output)
    assert "ledger_id" not in release_text
    assert "LED-" not in release_text
    assert "p_hat" not in release_text
    assert "9.87653" not in release_text
    assert "8.88881" not in release_text
    open_text = _text(output / "open")
    assert "1.23451" not in open_text
    assert "2.34562" not in open_text
    for name in (
        "programmes.csv",
        "edition_year.csv",
        "entry_generation.csv",
        "activity_kind_year.csv",
        "venue_country_period.csv",
        "record_depth.csv",
        "institutions.csv",
    ):
        header = (output / "open" / name).read_text(encoding="utf-8").splitlines()[0]
        assert "cv_weight" not in header
    activity_header = (output / "request" / "activities.csv").read_text(encoding="utf-8").splitlines()[0]
    assert "cv_weight" not in activity_header
    stats = json.loads((output / "open" / "stats.json").read_text(encoding="utf-8"))
    assert stats["ipw"] == {"people_weighted": 2}
    assert result.stats["ipw"] == stats["ipw"]
    # An instance path is not a fact about the data: no file of the release names the weight file.
    assert ipw_rel not in release_text and "`source`" not in release_text
    # The method text is the instance's own ([release] ipw_method), copied verbatim.
    phrase = "Example model of having CV rows on programme and cohort; 3 covariates stay unbalanced."
    for codebook_path in (output / "open" / "CODEBOOK.md", output / "request" / "CODEBOOK.md"):
        codebook = codebook_path.read_text(encoding="utf-8")
        assert "`cv_weight`" in codebook
        assert phrase in codebook
    readme = (output / "request" / "README.md").read_text(encoding="utf-8")
    assert "cv_weight" in readme
    assert "person-level CV weight" in (output / "open" / "README.md").read_text(encoding="utf-8")


def test_missing_ipw_file_stops_the_release(tmp_path: Path):
    _write_ledger(tmp_path)
    config = load(
        _config(
            tmp_path,
            """
open_names = false
pseudonym = "per_release"
licence = "CC-BY-4.0"
commercial_use = false
k = 10
ipw_path = "work/record_depth/missing.csv"
""",
        )
    )
    try:
        build_release(config, "noipw", rng=random.Random(1))
    except ReleaseError as exc:
        assert "ipw" in str(exc)
    else:
        raise AssertionError("a missing ipw file was accepted")


def test_open_texts_state_the_rights_scope_and_geonames_credit(tmp_path: Path):
    """REL-RIGHTS: README, LICENSE and the Zenodo description say what the licence covers."""
    from giye.export.release import RIGHTS_SCOPE

    _write_ledger(tmp_path)
    output = build_release(load(_config(tmp_path)), "rights", rng=random.Random(1)).output
    open_dir = output / "open"
    readme = (open_dir / "README.md").read_text(encoding="utf-8")
    assert "## Rights, licence and credits" in readme
    assert RIGHTS_SCOPE in readme and "GeoNames" in readme
    assert RIGHTS_SCOPE in (open_dir / "LICENSE").read_text(encoding="utf-8")
    zenodo = json.loads((output / "zenodo" / "open.zenodo.json").read_text(encoding="utf-8"))
    assert RIGHTS_SCOPE in zenodo["description"]
    assert "large language model" in zenodo["description"]


def _write_share_ledger(tmp_path: Path) -> None:
    """38 published people, so every summary table has a group with two published cells.

    Entrants of EXAMPLE-ALPHA by first year: 10 in 2015, 19 in 2020, 9 in 2021.
    CV rows in 2020: 15 group exhibitions in KR, 11 performances abroad.
    Record depth: 15 at level 1, 23 at level 4.
    """
    _write_ledger(tmp_path)
    editions = {**dict.fromkeys(range(16, 26), "2015"), **dict.fromkeys(range(26, 33), "2020"), **dict.fromkeys(range(33, 39), "2021")}
    _append(tmp_path / "data" / "ledger" / "artists.csv", [_person(number) for number in editions])
    _append(
        tmp_path / "data" / "ledger" / "frame_membership.csv",
        [
            empty_row(
                MEMBERSHIP_FIELDS,
                ledger_id=f"LED-{number:04d}",
                frame_code=f"EXAMPLE-ALPHA-{year}",
                source_url=f"https://example.org/alpha/{year}",
                collected_at=f"{year}-06-01",
            )
            for number, year in editions.items()
        ],
    )
    _append(
        tmp_path / "data" / "processed" / "activities.csv",
        [
            {
                "ledger_id": f"LED-{number:04d}",
                "year": "2020",
                "origin": "cv:CV-DEMO",
                "activity_kind": "performance",
                "activity_channel": "activity",
                "venue_id": "",
                "funder_id": "",
                "venue_country": "US",
                "venue_region": "",
                "venue_kind": "",
                "event_link": "",
                "publishable": "yes",
            }
            for number in range(16, 27)
        ],
    )
    _append(
        tmp_path / "data" / "processed" / "artist_attributes.csv",
        [
            {
                "ledger_id": f"LED-{number:04d}",
                "field": "record_depth",
                "value": "4",
                "rule": "P6 record depth",
                "evidence": "",
                "evidence_url": "",
            }
            for number in editions
        ],
    )


def test_every_published_share_is_the_percent_of_the_rounded_counts(tmp_path: Path):
    """D4: share = round_half_up(100 * rounded n / rounded total), in all five summary tables.

    A share of the exact counts fails here. With entrants of 10, 19 and 9 it
    wrote 26 and 50 next to the counts 10 and 20, which gives the exact total
    of 38 and the omitted cell of 9.
    """
    _write_share_ledger(tmp_path)
    output = build_release(load(_config(tmp_path)), "shares", rng=random.Random(1)).output
    # file, count column, key columns, exact count of every published cell, exact group total
    tables = [
        (
            "edition_year.csv",
            "n_people",
            ("programme", "year"),
            {("EXAMPLE-ALPHA", "2015"): 10, ("EXAMPLE-ALPHA", "2020"): 19},
            38,
        ),
        (
            "entry_generation.csv",
            "n_people",
            ("programme", "generation"),
            {("EXAMPLE-ALPHA", "GEN-2015"): 10, ("EXAMPLE-ALPHA", "GEN-2020"): 28},
            38,
        ),
        (
            "activity_kind_year.csv",
            "n_rows",
            ("activity_kind", "year"),
            {("group_exhibition", "2020"): 15, ("performance", "2020"): 11},
            26,
        ),
        (
            "venue_country_period.csv",
            "n_rows",
            ("venue_country", "period"),
            {("KR", "2020-2024"): 15, ("abroad", "2020-2024"): 11},
            26,
        ),
        ("record_depth.csv", "n_people", ("record_depth",), {("1",): 15, ("4",): 23}, 38),
    ]
    for name, count, keys, exact, total in tables:
        rows = {tuple(row[key] for key in keys): row for row in _rows(output / "open" / name)}
        assert set(rows) == set(exact), name
        differs_from_exact = False
        for key, n in exact.items():
            row = rows[key]
            assert row[count] == str(round_to_5(n)), (name, key)
            assert row["share"] == str(release._round_half_up(100 * int(row[count]) / round_to_5(total))), (name, key)
            differs_from_exact |= row["share"] != str(release._round_half_up(100 * n / total))
        # The fixture separates the two rules in every table, so the old rule cannot pass.
        assert differs_from_exact, name
    edition = {row["year"]: row["share"] for row in _rows(output / "open" / "edition_year.csv")}
    assert edition == {"2015": "25", "2020": "50"}
    for name in ("CODEBOOK.md", "README.md"):
        assert "computed from the rounded counts" in (output / "open" / name).read_text(encoding="utf-8").lower()


def test_rounded_share_has_no_percent_of_a_total_that_rounds_to_zero():
    assert rounded_share(10, 38) == "25"
    assert rounded_share(19, 38) == "50"
    assert rounded_share(1, 2) == ""
    assert rounded_share(0, 0) == ""
    # Through the disclosure pass the cell says suppressed; nothing divides by zero.
    cells = {("a",): Cell(1), ("b",): Cell(1)}
    apply_disclosure(cells, [("people", [("a",), ("b",)])], [], [], 1)
    assert {cell.share for cell in cells.values()} == {"suppressed"}
    # The 90% bound is still decided on the exact counts.
    bound = {("a",): Cell(95), ("b",): Cell(5)}
    apply_disclosure(bound, [("people", [("a",), ("b",)])], [], [], 1)
    assert bound[("a",)].share == ">=90" and bound[("b",)].share == "suppressed"


def _coverage_note(population: int) -> str:
    """A fictitious external-coverage note in the layout the builder reads."""
    return f"""# External coverage of the published register

Population: {population} published people. Teams: 40. Individuals: 360. Korean-named: 300. First year undated: 12.

## Class counts

| Class | People | Share | Wilson 95% CI |
|---|---:|---:|---|
| ambiguous | 43 | 0.1075 | [0.0810, 0.1414] |
| no_candidate | 151 | 0.3775 | [0.3314, 0.4259] |
| non_art | 7 | 0.0175 | [0.0085, 0.0357] |
| probable | 199 | 0.4975 | [0.4489, 0.5462] |

## Probable match

Overall: 0.4975 [0.4489, 0.5462] (199/{population}).

### By team

| Kind | People | Probable | Share | Wilson 95% CI |
|---|---:|---:|---:|---|
| individual | 360 | 198 | 0.5500 | [0.4984, 0.6005] |
| team | 40 | 1 | 0.0250 | [0.0044, 0.1288] |

### By Korean name

| Kind | People | Probable | Share | Wilson 95% CI |
|---|---:|---:|---:|---|
| korean_named | 300 | 137 | 0.4567 | [0.4013, 0.5132] |
| not_korean_named | 100 | 62 | 0.6200 | [0.5221, 0.7090] |

### By programme

| Programme | People | Probable | Share | Wilson 95% CI |
|---|---:|---:|---:|---|
| EXAMPLE-ALPHA | 212 | 118 | 0.5566 | [0.4893, 0.6219] |
| EXAMPLE-BETA | 188 | 81 | 0.4309 | [0.3622, 0.5023] |
| EXAMPLE-GAMMA | 9 | 3 | 0.3333 | [0.1206, 0.6458] |
| EXAMPLE-DELTA | 30 | 4 | 0.1333 | [0.0531, 0.2968] |

### By first roster year

| Year | People | Probable | Share | Wilson 95% CI |
|---|---:|---:|---:|---|
| 2020 | 200 | 100 | 0.5000 | [0.4314, 0.5686] |
| 2021 | 188 | 96 | 0.5106 | [0.4398, 0.5810] |
| undated | 12 | 3 | 0.2500 | [0.0890, 0.5323] |
"""


def test_external_coverage_rounds_counts_and_withholds_a_recoverable_breakdown(tmp_path: Path):
    """The overall count is exact, so one suppressed cell of a breakdown is that count minus the rest."""
    note = tmp_path / "RESULTS.md"
    note.write_text(_coverage_note(400), encoding="utf-8")
    block = release._external_coverage(note, 10, 400)
    assert block is not None
    assert "source" not in block
    assert block["population"] == 400
    assert block["probable_overall"] == {"count": 199, "of": 400, "share": 0.4975}
    # One class is under k and the classes add up to the exact population, so the list is withheld.
    assert block["classes"] == "suppressed"
    # One suppressed cell (the team's 1 = 199 - 198): the whole breakdown is withheld.
    assert block["by_team"] == "suppressed"
    assert block["by_first_year"] == "suppressed"
    assert block["by_korean_name"] == [
        {"group": "korean_named", "people": 300, "probable": 135},
        {"group": "not_korean_named", "people": 100, "probable": 60},
    ]
    # Two suppressed cells are not recoverable from the overall count, so the rest stays.
    assert block["by_programme"] == [
        {"group": "EXAMPLE-ALPHA", "people": 210, "probable": 120},
        {"group": "EXAMPLE-BETA", "people": 190, "probable": 80},
        {"group": "EXAMPLE-GAMMA", "people": "suppressed", "probable": "suppressed"},
        {"group": "EXAMPLE-DELTA", "people": 30, "probable": "suppressed"},
    ]
    text = json.dumps(block)
    for exact in ("198", "137", "118", "0.55", "0.025"):
        assert exact not in text
    # A note about another population describes another build.
    assert release._external_coverage(note, 10, 401) is None
    assert release._external_coverage(tmp_path / "missing.md", 10, 400) is None


def test_external_coverage_is_written_only_for_a_note_about_this_build(tmp_path: Path):
    _write_ledger(tmp_path)
    note = tmp_path / "research" / "external-coverage" / "RESULTS.md"
    note.parent.mkdir(parents=True)
    config = load(_config(tmp_path))
    # Only the population line is compared with the build (15 published people).
    note.write_text(_coverage_note(15), encoding="utf-8")
    same = build_release(config, "cov-same", rng=random.Random(1)).output
    stats = json.loads((same / "open" / "stats.json").read_text(encoding="utf-8"))
    assert stats["people"] == 15
    assert stats["external_coverage"]["population"] == 15
    assert "source" not in stats["external_coverage"]
    assert "research/" not in (same / "open" / "stats.json").read_text(encoding="utf-8")
    note.write_text(_coverage_note(16), encoding="utf-8")
    other = build_release(config, "cov-other", rng=random.Random(1)).output
    assert "external_coverage" not in json.loads((other / "open" / "stats.json").read_text(encoding="utf-8"))
    for output in (same, other):
        assert "external_coverage" not in (output / "open" / "README.md").read_text(encoding="utf-8")
        assert "earlier version" not in _text(output / "open")


JUDGEMENTS = {
    "same_person": {"pairs_judged": 120, "same": 80, "different": 40},
    "kind_cells": [{"cell": "award x education", "rows_judged": 64, "verdict": "funding"}],
}
JUDGEMENTS_RELEASE = """
open_names = false
pseudonym = "per_release"
licence = "CC-BY-4.0"
commercial_use = false
k = 10
judgements_path = "work/judgements.json"
"""


def test_judgements_file_is_written_under_the_stats_key(tmp_path: Path):
    _write_ledger(tmp_path)
    path = tmp_path / "data" / "work" / "judgements.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(JUDGEMENTS), encoding="utf-8")
    config = load(_config(tmp_path, JUDGEMENTS_RELEASE))
    assert config.release.judgements_path == "work/judgements.json"
    result = build_release(config, "judged", rng=random.Random(1))
    stats = json.loads((result.output / "open" / "stats.json").read_text(encoding="utf-8"))
    assert stats["judgements"] == JUDGEMENTS
    assert result.stats["judgements"] == JUDGEMENTS
    readme = (result.output / "open" / "README.md").read_text(encoding="utf-8")
    assert (
        "`stats.json` key `judgements` holds the counts of the author's judgements that the data paper reports."
        in readme
    )
    # The path of the file is an instance path and is not written.
    assert "work/judgements.json" not in _text(result.output)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (json.dumps({"GY-000001": 3}), "person id"),
        (json.dumps({"pairs": [{"note": "see GY-000003 and its pair"}]}), "person id"),
        (json.dumps({"pairs": {"first": "LED-0a1b2c3d4e"}}), "ledger id"),
        (json.dumps({"pairs": ["merged into LED-0002"]}), "ledger id"),
        (json.dumps({"people": {"ps" + "ab" * 16: 1}}), "pseudonym"),
        (json.dumps([1, 2, 3]), "JSON object"),
        ("{not json", "not valid JSON"),
        (None, "not found"),
    ],
)
def test_judgements_file_with_an_id_or_a_wrong_shape_stops_the_build(tmp_path: Path, content: str | None, message: str):
    _write_ledger(tmp_path)
    path = tmp_path / "data" / "work" / "judgements.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if content is not None:
        path.write_text(content, encoding="utf-8")
    config = load(_config(tmp_path, JUDGEMENTS_RELEASE))
    with pytest.raises(ReleaseError, match=message):
        build_release(config, "judged-bad", rng=random.Random(1))
    assert not (config.data / "release" / "judged-bad").exists()


def test_release_paths_must_be_relative_and_the_title_not_empty(tmp_path: Path):
    for line in ('judgements_path = "/tmp/judgements.json"', 'ipw_path = "/tmp/ipw.csv"', 'title = "  "'):
        with pytest.raises((TypeError, ValueError)):
            load(_config(tmp_path, line))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConfigWarning)
        config = load(_config(tmp_path, 'title = "Example census tables"\njudgements_path = ""'))
    assert not caught
    assert config.release.title == "Example census tables"
    assert config.release.judgements_path == ""


@pytest.mark.parametrize("title", [ReleaseSettings.title, "Example census tables of example programmes"])
def test_one_title_names_the_dataset_in_all_four_places(tmp_path: Path, title: str):
    _write_ledger(tmp_path)
    config = load(_config(tmp_path, f'title = "{title}"'))
    assert config.release.title == title
    output = build_release(config, "v1", rng=random.Random(1)).output
    zenodo = json.loads((output / "zenodo" / "open.zenodo.json").read_text(encoding="utf-8"))
    assert zenodo["title"] == title
    citation = (output / "open" / "CITATION.cff").read_text(encoding="utf-8")
    assert f'title: "{title}"' in citation
    readme = (output / "open" / "README.md").read_text(encoding="utf-8")
    assert f"> Example, Archive. (v1). {title} (version v1) [Data set]." in readme
    assert (output / "open" / "LICENSE").read_text(encoding="utf-8").startswith(f"{title}, version v1, by Archive Example.\n")
    # No second wording is left in the deposit.
    if title != ReleaseSettings.title:
        deposit = _text(output / "open") + json.dumps(zenodo)
        assert "Giye open census" not in deposit


def test_a_configured_doi_is_cited_in_the_readme_and_the_citation_file(tmp_path: Path):
    _write_ledger(tmp_path)
    output = build_release(load(_config(tmp_path, 'doi = "10.5555/example.123"')), "v1", rng=random.Random(1)).output
    readme = (output / "open" / "README.md").read_text(encoding="utf-8")
    assert "[Data set]. https://doi.org/10.5555/example.123" in readme
    assert "Add the DOI when the record has one" not in readme
    assert 'doi: "10.5555/example.123"' in (output / "open" / "CITATION.cff").read_text(encoding="utf-8")
    # Without the setting the README says the DOI is still to come, and the file has no doi key.
    bare = tmp_path / "bare"
    bare.mkdir()
    _write_ledger(bare)
    output = build_release(load(_config(bare)), "v1", rng=random.Random(1)).output
    assert "Add the DOI when the record has one" in (output / "open" / "README.md").read_text(encoding="utf-8")
    assert "doi:" not in (output / "open" / "CITATION.cff").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="bare DOI"):
        load(_config(tmp_path, 'doi = "https://doi.org/10.5555/example.123"'))


def test_a_rounded_share_of_90_or_more_is_the_bound():
    # 13 of 15 is under the 90% bound, but both round to 15: the percent would read 100.
    assert rounded_share(13, 15) == ">=90"
    assert rounded_share(12, 38) == "25"


def test_default_title_is_used_when_the_table_does_not_set_one(tmp_path: Path):
    config = load(_config(tmp_path))
    assert config.release.title == ReleaseSettings.title == "Giye open census of the Korean media art field"


COMMIT = "0123456789abcdef0123456789abcdef01234567"


def _fake_git(status: str):
    def run(arguments, cwd):
        if arguments[0] == "ls-files":
            return "__init__.py\n"
        if arguments[0] == "rev-parse":
            return COMMIT + "\n"
        if arguments[0] == "status":
            assert "--untracked-files=no" in arguments and arguments[-2:] == [":/src", ":/docs"]
            return status
        raise AssertionError(arguments)

    return run


def test_manifest_names_the_software_and_the_codebook_links_the_rules_at_that_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _write_ledger(tmp_path)
    monkeypatch.setattr(release, "_git_output", _fake_git(" M src/giye/export/release.py\n"))
    config = load(_config(tmp_path, 'repository_url = "https://example.org/archive/"'))
    output = build_release(config, "soft", rng=random.Random(1)).output
    expected = {"name": "giye", "version": giye.__version__, "commit": COMMIT, "dirty": True}
    for tier in ("open", "request"):
        manifest = json.loads((output / tier / "MANIFEST.json").read_text(encoding="utf-8"))
        assert manifest["software"] == expected
        codebook = (output / tier / "CODEBOOK.md").read_text(encoding="utf-8")
        assert f"Rule ids point at https://example.org/archive/blob/{COMMIT}/docs/RULES.md" in codebook
    monkeypatch.setattr(release, "_git_output", _fake_git(""))
    assert software_state() == {**expected, "dirty": False}


def test_software_commit_is_empty_without_git_or_outside_a_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # The package file is not tracked by the enclosing checkout: an installed copy.
    def untracked(arguments, cwd):
        return None if arguments[0] == "ls-files" else COMMIT + "\n"

    monkeypatch.setattr(release, "_git_output", untracked)
    assert software_state() == {"name": "giye", "version": giye.__version__, "commit": "", "dirty": False}

    # git is not installed: the real helper returns None and nothing is raised.
    def no_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(release, "_git_output", _REAL_GIT_OUTPUT)
    monkeypatch.setattr(release.subprocess, "run", no_git)
    assert release._git_output(["rev-parse", "HEAD"], tmp_path) is None
    assert software_state()["commit"] == "" and software_state()["dirty"] is False
    # Without a commit the codebook names the repository; without a repository, the path.
    assert release._rules_pointer("https://example.org/archive", "") == (
        "Rule ids point at docs/RULES.md in the software repository (https://example.org/archive), "
        "and there at docs/CAREER.md for D1–D5 and docs/EXPLORE.md for R1–R2 and docs/RELEASE.md for REL-GEO and the CV weight (IPW)."
    )
    assert "/blob/" not in release._rules_pointer("", COMMIT)
    _write_ledger(tmp_path)
    output = build_release(load(_config(tmp_path)), "nogit", rng=random.Random(1)).output
    manifest = json.loads((output / "open" / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["software"]["commit"] == "" and manifest["software"]["dirty"] is False
    assert "Rule ids point at docs/RULES.md, and" in (output / "open" / "CODEBOOK.md").read_text(encoding="utf-8")


def test_codebook_defines_the_coded_values(tmp_path: Path):
    _write_ledger(tmp_path)
    output = build_release(load(_config(tmp_path)), "codebook", rng=random.Random(1)).output
    lines = {}
    for line in (output / "open" / "CODEBOOK.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("| `"):
            parts = [part.strip(" `") for part in line.strip("|").split(" | ")]
            lines[(parts[0], parts[1])] = line
    eligibility = lines[("open/programmes.csv", "eligibility")]
    assert "do not meet the purpose criterion F1" in eligibility and "treat it separately" in eligibility
    assert "EXAMPLE-" not in eligibility
    regions = ("서울 Seoul", "경기 Gyeonggi", "인천 Incheon", "부산 Busan", "대구 Daegu", "광주 Gwangju", "대전 Daejeon")
    for key in (("open/institutions.csv", "kr_region"), ("request/activities.csv", "venue_region")):
        for value in (*regions, "기타 other Korean regions"):
            assert value in lines[key], (key, value)
        # Every tag the gazetteer writes is defined.
        assert all(tag in lines[key] for tag in KR_REGION.values())
    assert "kept in the language it was recorded in" in lines[("open/programmes.csv", "access_mode")]
    assert "English translation of access_mode" in lines[("open/programmes.csv", "access_mode_en")]
    for key in (("open/institutions.csv", "kr_region_en"), ("request/activities.csv", "venue_region_en")):
        assert "in English" in lines[key] and "other for other Korean regions" in lines[key]
    assert "Empty when the registry records no operator" in lines[("open/programmes.csv", "operators")]
    assert "A team that a roster lists under one name is one entry." in lines[("request/people.csv", "team")]
    staff = lines[("request/roster_facts.csv", "staff")]
    assert "| R1 |" in staff and "first non-staff year" in staff
    # The frame without operators has an empty cell, as the codebook says.
    beta = next(row for row in _rows(output / "open" / "programmes.csv") if row["code"] == "EXAMPLE-BETA")
    assert beta["operators"] == "" and beta["eligibility"] == "adjacent"
    request_codebook = (output / "request" / "CODEBOOK.md").read_text(encoding="utf-8")
    assert "`staff`" in request_codebook and "기타 other Korean regions" in request_codebook
    request_readme = (output / "request" / "README.md").read_text(encoding="utf-8")
    assert "`staff`" in request_readme
    assert "`staff`" in (output / "open" / "README.md").read_text(encoding="utf-8")


# The registry and roster tables (programme_verdicts, editions, programme_overlap).

WORKING_NOTE = "Working remark that stays out of the release."
SIZE_SOURCE = "https://example.org/alpha/2020/announcement"
ALPHA_EN = {
    "f1_purpose_en": "Translated purpose of Alpha.",
    "f2_cohort_en": "Translated   cohort\n        of Alpha.",
    "f3_korea_en": "Translated territory of Alpha.",
    "f4_roster_en": "Translated roster of Alpha.",
    "f5_period_en": "Translated period of Alpha.",
}
GAMMA_FRAME = f"""
  - code: EXAMPLE-GAMMA
    name_en: Example Gamma
    name_ko: 예시 감마
    source_url: https://example.org/gamma
    years_covered: "2015-2018"
    notes: {WORKING_NOTE}
    eligibility:
      decision: included
      judged_at: 2026-09-20
      f1_purpose: The page states the field.
      f2_cohort: Members are selected by a jury.
      f3_territory: Held in the configured territory.
      f4_roster: The members page is public.
      f5_period: Editions from 2015 to 2018.
"""


def _write_registry_ledger(tmp_path: Path) -> Path:
    """The base ledger plus a second and a third programme, one staff role and registry keys.

    EXAMPLE-ALPHA 2020 has 12 people, one row collected later, a declared
    size and English reasons. EXAMPLE-ALPHA 2021 has 3 people and is marked
    partial. EXAMPLE-BETA 2022 has people 1–13, person 1 as a juror.
    EXAMPLE-GAMMA has 4 people on a membership code without a year.
    """
    _write_ledger(tmp_path)
    config_path = _config(tmp_path)
    frames = tmp_path / "frames.yml"
    text = frames.read_text(encoding="utf-8")
    alpha_keys = (
        "    partial_editions: [2021]\n"
        "    roster_size_declared_by_edition:\n"
        f"      2020: {{size: 14, source: {SIZE_SOURCE}}}\n"
    )
    text = text.replace("    years_covered: \"2020-2021\"\n", "    years_covered: \"2020-2021\"\n" + alpha_keys, 1)
    translations = "".join(f"      {key}: \"{value}\"\n" for key, value in ALPHA_EN.items())
    text = text.replace(
        "      f5_period: Editions in 2020 and 2021.\n",
        "      f5_period: Editions in 2020 and 2021.\n      judged_at: \"2026-09-20\"\n" + translations,
        1,
    )
    assert "partial_editions" in text and "f3_korea_en" in text
    frames.write_text(text.rstrip("\n") + GAMMA_FRAME, encoding="utf-8")
    membership = tmp_path / "data" / "ledger" / "frame_membership.csv"
    rows = _rows(membership)
    # One roster row of the 2020 edition was collected later, with a timestamp.
    late = next(row for row in rows if row["ledger_id"] == "LED-0012" and row["frame_code"] == "EXAMPLE-ALPHA-2020")
    late["collected_at"] = "2020-07-15T09:00:00Z"
    for number in range(1, 14):
        rows.append(
            empty_row(
                MEMBERSHIP_FIELDS,
                ledger_id=f"LED-{number:04d}",
                frame_code="EXAMPLE-BETA-2022",
                source_url="https://example.org/beta/2022",
                collected_at="2022-03-01",
            )
        )
    for number in range(1, 5):
        rows.append(
            empty_row(
                MEMBERSHIP_FIELDS,
                ledger_id=f"LED-{number:04d}",
                frame_code="EXAMPLE-GAMMA",
                source_url="https://example.org/gamma",
                collected_at="2018-01-05",
            )
        )
    write_csv(path=membership, fields=MEMBERSHIP_FIELDS, rows=rows)
    _append(
        tmp_path / "data" / "ledger" / "activities.csv",
        [
            empty_row(
                ACTIVITIES_FIELDS,
                activity_id="act-jury",
                ledger_id="LED-0001",
                title="Jury Role Title",
                year="2022",
                activity_type="other",
                origin="EXAMPLE-BETA-2022",
                role="jury",
                publishable="yes",
            )
        ],
    )
    return config_path


def test_region_tags_have_an_english_value_and_an_unknown_tag_stops_the_build():
    # Every tag the gazetteer writes, the fallback tag and the empty cell have an English value.
    assert [release._region_en(tag) for tag in ("서울", "부산", "기타", "")] == ["Seoul", "Busan", "other", ""]
    assert all(release._region_en(tag) for tag in KR_REGION.values())
    with pytest.raises(ReleaseError):
        release._region_en("제주")


def test_programme_verdicts_list_every_registry_entry_with_reasons_and_no_notes(tmp_path: Path):
    config_path = _write_registry_ledger(tmp_path)
    output = build_release(load(config_path), "verdicts", rng=random.Random(1)).output
    verdicts = _rows(output / "open" / "programme_verdicts.csv")
    assert list(verdicts[0]) == [
        "code",
        "name_ko",
        "name_en",
        "decision",
        "judged_at",
        "f1_purpose",
        "f2_cohort",
        "f3_korea",
        "f4_roster",
        "f5_period",
        "f1_purpose_en",
        "f2_cohort_en",
        "f3_korea_en",
        "f4_roster_en",
        "f5_period_en",
    ]
    # Registry order, and the programmes that were not admitted are there too.
    assert [row["code"] for row in verdicts] == ["EXAMPLE-ALPHA", "EXAMPLE-BETA", "EXAMPLE-SKIP", "EXAMPLE-GAMMA"]
    assert [row["decision"] for row in verdicts] == ["included", "adjacent", "excluded", "included"]
    alpha, beta, skip, gamma = verdicts
    assert alpha["name_ko"] == "예시 알파" and alpha["name_en"] == "Example Alpha"
    assert alpha["judged_at"] == "2026-09-20" and gamma["judged_at"] == "2026-09-20" and beta["judged_at"] == ""
    assert alpha["f2_cohort"] == "Residents are selected by an open call and a jury."
    assert alpha["f3_korea"] == "Held in the configured territory."
    assert skip["f4_roster"] == "No participant list is published."
    # The translations are written when the registry holds them, with whitespace collapsed.
    assert alpha["f1_purpose_en"] == "Translated purpose of Alpha."
    assert alpha["f2_cohort_en"] == "Translated cohort of Alpha."
    assert alpha["f3_korea_en"] == "Translated territory of Alpha."
    assert alpha["f5_period_en"] == "Translated period of Alpha."
    # The cohort sentence and its translation are also the programme table's access_mode pair.
    programme = next(row for row in _rows(output / "open" / "programmes.csv") if row["code"] == "EXAMPLE-ALPHA")
    assert programme["access_mode"] == alpha["f2_cohort"]
    assert programme["access_mode_en"] == "Translated cohort of Alpha."
    # A frame without them still loads and has empty cells.
    for row in (beta, skip, gamma):
        assert [row[f"{column}_en"] for column in ("f1_purpose", "f2_cohort", "f3_korea", "f4_roster", "f5_period")] == [""] * 5
    # Working remarks (eligibility.note and the frame's notes) are in no open file.
    open_text = _text(output / "open")
    for remark in ("Adjacent because F1 is not met.", "Excluded because F2 and F4 fail.", WORKING_NOTE):
        assert remark not in open_text
    assert "note" not in verdicts[0] and "notes" not in verdicts[0]
    # programmes.csv still lists the admitted programmes only.
    assert {row["code"] for row in _rows(output / "open" / "programmes.csv")} == {
        "EXAMPLE-ALPHA",
        "EXAMPLE-BETA",
        "EXAMPLE-GAMMA",
    }


def test_editions_round_suppress_and_carry_the_registry_facts(tmp_path: Path):
    config_path = _write_registry_ledger(tmp_path)
    result = build_release(load(config_path), "editions", rng=random.Random(1))
    output = result.output
    editions = _rows(output / "open" / "editions.csv")
    assert list(editions[0]) == [
        "programme",
        "year",
        "n_people",
        "partial",
        "declared_size",
        "declared_size_source",
        "collected_first",
        "collected_last",
    ]
    by_key = {(row["programme"], row["year"]): row for row in editions}
    assert list(by_key) == [
        ("EXAMPLE-ALPHA", "2020"),
        ("EXAMPLE-ALPHA", "2021"),
        ("EXAMPLE-BETA", "2022"),
        ("EXAMPLE-GAMMA", "undated"),
    ]
    # The dated rows are the editions stats.json counts; the undated row is one more.
    assert result.stats["editions"] == 3
    # 12 people, rounded to 5. The declared size is the organiser's own number and is exact.
    assert by_key[("EXAMPLE-ALPHA", "2020")] == {
        "programme": "EXAMPLE-ALPHA",
        "year": "2020",
        "n_people": "10",
        "partial": "no",
        "declared_size": "14",
        "declared_size_source": SIZE_SOURCE,
        "collected_first": "2020-06-01",
        "collected_last": "2020-07-15",
    }
    # 3 people: under k the count is the token and the row stays, with the partial flag.
    assert by_key[("EXAMPLE-ALPHA", "2021")] == {
        "programme": "EXAMPLE-ALPHA",
        "year": "2021",
        "n_people": "suppressed",
        "partial": "yes",
        "declared_size": "",
        "declared_size_source": "",
        "collected_first": "2021-06-01",
        "collected_last": "2021-06-01",
    }
    # Every role is counted: 13 people with the juror, so 15 and not the 10 of the 12 entrants.
    assert by_key[("EXAMPLE-BETA", "2022")]["n_people"] == "15"
    assert by_key[("EXAMPLE-BETA", "2022")]["partial"] == "no"
    undated = by_key[("EXAMPLE-GAMMA", "undated")]
    assert undated["n_people"] == "suppressed" and undated["collected_first"] == "2018-01-05"
    # An edition, not a person: no per-person source and no person column.
    text = (output / "open" / "editions.csv").read_text(encoding="utf-8")
    assert "https://example.org/alpha/2020," not in text and "https://example.org/beta/2022" not in text
    assert all(row["n_people"] in {"suppressed", "10", "15"} for row in editions)
    manifest = json.loads((output / "open" / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["counts"]["open/editions.csv"] == 4
    assert manifest["counts"]["open/programme_verdicts.csv"] == 4
    assert manifest["files"]["open/editions.csv"]["sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
    readme = (output / "open" / "README.md").read_text(encoding="utf-8")
    for name in ("programme_verdicts.csv", "editions.csv", "programme_overlap.csv"):
        assert f"| `{name}` | open |" in readme
        assert name in release.OPEN_FILES
    assert "its `n_people` is `suppressed`" in readme
    description = json.loads((output / "zenodo" / "open.zenodo.json").read_text(encoding="utf-8"))["description"]
    assert "every programme that was examined" in description and "roster edition" in description


def test_programme_overlap_counts_non_staff_people_and_omits_pairs_under_k(tmp_path: Path):
    config_path = _write_registry_ledger(tmp_path)
    output = build_release(load(config_path), "overlap", rng=random.Random(1)).output
    overlap = _rows(output / "open" / "programme_overlap.csv")
    assert list(overlap[0]) == ["programme_a", "programme_b", "n_people"]
    # Alpha has 15 entrants. Beta has 13 roster rows and 12 entrants (the juror is staff): 12 rounds
    # to 10, where the 13 with the juror would round to 15. The two share those 12 entrants.
    assert [(row["programme_a"], row["programme_b"], row["n_people"]) for row in overlap] == [
        ("EXAMPLE-ALPHA", "EXAMPLE-ALPHA", "15"),
        ("EXAMPLE-ALPHA", "EXAMPLE-BETA", "10"),
        ("EXAMPLE-BETA", "EXAMPLE-BETA", "10"),
    ]
    # Gamma has 4 people: its own row and its pairs are under k and are left out, not suppressed.
    text = (output / "open" / "programme_overlap.csv").read_text(encoding="utf-8")
    assert "EXAMPLE-GAMMA" not in text and "suppressed" not in text
    assert all(row["programme_a"] <= row["programme_b"] for row in overlap)
    # The entry tables stay a staff-adjusted group-by without the token (D5).
    for name in ("edition_year.csv", "entry_generation.csv"):
        assert "suppressed" not in {row["n_people"] for row in _rows(output / "open" / name)}
    codebook = (output / "open" / "CODEBOOK.md").read_text(encoding="utf-8")
    line = next(row for row in codebook.splitlines() if row.startswith("| `open/programme_overlap.csv` | `n_people`"))
    assert "Staff rows" in line and "under k is omitted" in line and "Not additive" in line


def test_registry_tables_pass_the_open_checks_and_a_person_id_in_a_reason_stops_the_build(tmp_path: Path):
    """REL-GEO and the name scan read the new tables like every other open file."""
    assert open_person_level_leaks({"programme_verdicts.csv": ["code", "name_ko", "name_en", "decision"]}, {}) == []
    assert open_person_level_leaks({"editions.csv": ["programme", "name_ko"]}, {}) == [
        "open/editions.csv has person-level columns ['name_ko']"
    ]
    assert open_person_level_leaks({"programme_overlap.csv": ["programme_a", "gy_id"]}, {}) == [
        "open/programme_overlap.csv has person-level columns ['gy_id']"
    ]
    config_path = _write_registry_ledger(tmp_path)
    frames = tmp_path / "frames.yml"
    original = frames.read_text(encoding="utf-8")
    # A reason of a programme that was not admitted reaches open/ only through programme_verdicts.csv.
    frames.write_text(
        original.replace("No participant list is published.", "No list is published, see GY-000003."), encoding="utf-8"
    )
    with pytest.raises(ReleaseError, match="REL-GEO: open/programme_verdicts.csv contains a person id"):
        build_release(load(config_path), "verdict-id", rng=random.Random(1))
    frames.write_text(
        original.replace("Translated roster of Alpha.", "Example Person 02 is on the roster of Alpha."), encoding="utf-8"
    )
    # The reasons are registry prose about programmes. They name institutions and use nouns that
    # are also team names, so the name scan does not read them (_OPEN_NAME_SKIP); the identifier
    # scan above still does.
    build_release(load(config_path), "verdict-name", rng=random.Random(1))
    assert not (tmp_path / "data" / "release" / "verdict-id").exists()
    assert (tmp_path / "data" / "release" / "verdict-name" / "open" / "programme_verdicts.csv").is_file()


def test_frame_loader_reads_optional_translations_and_partial_editions(tmp_path: Path):
    config_path = _write_registry_ledger(tmp_path)
    frames = tmp_path / "frames.yml"
    registry = load_frames(frames)
    alpha = registry.by_code("EXAMPLE-ALPHA")
    beta = registry.by_code("EXAMPLE-BETA")
    assert alpha is not None and beta is not None
    assert alpha.partial_editions == ("2021",)
    # f3_korea_en is the alias of f3_territory_en, as f3_korea is of f3_territory.
    assert alpha.eligibility.f3_territory_en == "Translated territory of Alpha."
    assert alpha.eligibility.f1_purpose_en == "Translated purpose of Alpha."
    assert beta.partial_editions == ()
    assert (beta.eligibility.f1_purpose_en, beta.eligibility.f3_territory_en, beta.eligibility.f5_period_en) == ("", "", "")
    original = frames.read_text(encoding="utf-8")
    # Integers and strings are both years; the result is sorted strings without repeats.
    frames.write_text(original.replace("partial_editions: [2021]", 'partial_editions: ["2021", 2020, 2021]'), encoding="utf-8")
    assert load_frames(frames).by_code("EXAMPLE-ALPHA").partial_editions == ("2020", "2021")
    for bad in ("partial_editions: 2021", "partial_editions: {2021: true}", "partial_editions: [21]", "partial_editions: [true]"):
        frames.write_text(original.replace("partial_editions: [2021]", bad), encoding="utf-8")
        with pytest.raises(ValueError, match="EXAMPLE-ALPHA: partial_editions"):
            load_frames(frames)
    assert config_path.is_file()


@needs_production_field
def test_readme_copies_the_custody_and_licence_statements_only_when_set(tmp_path: Path):
    _write_ledger(tmp_path)
    plain = build_release(load(_config(tmp_path)), "plain", rng=random.Random(1)).output
    custody = "The request files are kept by the Example Archive office and are deleted when a person withdraws."
    reason = "The licence is non-commercial because the Example Archive describes living people."
    config = load(
        _config(
            tmp_path,
            f"""
custody = "{custody}"
licence_note = "  {reason}  "
""",
        )
    )
    assert config.release.custody == custody and config.release.licence_note == reason
    readme = (build_release(config, "stated", rng=random.Random(1)).output / "open" / "README.md").read_text(encoding="utf-8")
    plain_readme = (plain / "open" / "README.md").read_text(encoding="utf-8")
    assert load(_config(tmp_path)).release.custody == "" and load(_config(tmp_path)).release.licence_note == ""
    assert custody not in plain_readme and reason not in plain_readme

    def section(text: str, heading: str) -> str:
        return text.split(f"{heading}\n", 1)[1].split("\n#", 1)[0]

    # Each statement is a paragraph of its own in its section, and nowhere else.
    assert f"\n\n{custody}\n\n" in section(readme, "### Distribution")
    assert f"\n\n{reason}\n" in section(readme, "## Rights, licence and credits")
    assert readme.count(custody) == 1 and readme.count(reason) == 1
    # Without the settings the two sections are what they were.
    assert section(readme, "### Distribution").replace(f"\n\n{custody}", "") == section(plain_readme, "### Distribution")
    assert section(readme, "## Rights, licence and credits").replace(f"\n\n{reason}", "") == section(
        plain_readme, "## Rights, licence and credits"
    )
    for line in ("custody = 3", "licence_note = false", "known_limits = 1"):
        with pytest.raises(TypeError):
            load(_config(tmp_path, line))
    # The known limits are a paragraph of their own under "Composition", only when stated.
    limits = "In this version two rows of the example table are a month name."
    limited = build_release(load(_config(tmp_path, f'known_limits = "{limits}"')), "limits", rng=random.Random(1)).output
    limited_readme = (limited / "open" / "README.md").read_text(encoding="utf-8")
    assert f"\n\n{limits}\n" in section(limited_readme, "### Composition") and limited_readme.count(limits) == 1
    assert limits not in plain_readme and load(_config(tmp_path)).release.known_limits == ""
    production = load(ROOT / "deploy" / "giye.production.toml")
    # The reference archive declares both keys; the author writes the text.
    assert isinstance(production.release.custody, str) and isinstance(production.release.licence_note, str)


def test_every_kind_has_a_meaning_and_the_codebook_lists_them(tmp_path: Path):
    # The codebook text is built from the vocabulary, so the two sets have to be the same.
    assert set(KIND_MEANINGS) == set(KINDS)
    assert all(meaning.strip() and "|" not in meaning for meaning in KIND_MEANINGS.values())
    _write_ledger(tmp_path)
    output = build_release(load(_config(tmp_path)), "kinds", rng=random.Random(1)).output
    lines = {}
    for line in (output / "open" / "CODEBOOK.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("| `"):
            parts = [part.strip(" `") for part in line.strip("|").split(" | ")]
            lines[(parts[0], parts[1])] = line
    for key in (("open/activity_kind_year.csv", "activity_kind"), ("request/activities.csv", "activity_kind")):
        for kind in KINDS:
            assert f"{kind} ({KIND_MEANINGS[kind]})" in lines[key], (key, kind)
    assert "unresolved (the row has no kind)" in lines[("open/activity_kind_year.csv", "activity_kind")]
    request_codebook = (output / "request" / "CODEBOOK.md").read_text(encoding="utf-8")
    assert f"talk_workshop ({KIND_MEANINGS['talk_workshop']})" in request_codebook
    # Each record-depth level has its own definition on both columns (P6).
    for key in (("open/record_depth.csv", "record_depth"), ("request/people.csv", "record_depth")):
        for phrase in (
            "1: on a programme roster and nothing more.",
            "2: a trace of the person's practice is recorded",
            "3: the record has a link that is not a social-media account, or an active CV source",
            "4: activity rows extracted from the person's CV are in the record.",
        ):
            assert phrase in lines[key], (key, phrase)
    decision = lines[("open/programme_verdicts.csv", "decision")]
    for word in ("included:", "adjacent:", "excluded:", "no_public_roster", "planned"):
        assert word in decision
    assert "registry's recorded reason" in lines[("open/programme_verdicts.csv", "f1_purpose")]
    assert "| F3 |" in lines[("open/programme_verdicts.csv", "f3_korea")]
    assert "A translation, not the record" in lines[("open/programme_verdicts.csv", "f3_korea_en")]
    editions = {column: lines[("open/editions.csv", column)] for column in ("n_people", "partial", "declared_size")}
    assert "suppressed when the count is under k" in editions["n_people"]
    assert "names only some of the participants" in editions["partial"]
    assert "teams or works" in editions["declared_size"]
    # A kind added to the vocabulary without a meaning stops the build instead of shipping undefined.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(release, "KINDS", (*KINDS, "example_new_kind"))
        with pytest.raises(ReleaseError, match="no meaning for the activity kind example_new_kind"):
            release._kind_values()


FAKE_DOCUMENTS = {
    "RULES.md": "# Rules\n\nExample rule text with a tab\tand no final newline",
    "CAREER.md": "# Career\r\n\r\nD1 to D5, with Windows line ends.\r\n",
    "EXPLORE.md": "# Explore\n\nR1 and R2.\n",
    "RELEASE.md": "# Release\n\nREL-GEO.\n",
    "EVALUATION.md": "# Evaluation\n\n예시 문서.\n",
}


def _fake_docs(tmp_path: Path, names: tuple[str, ...] = tuple(FAKE_DOCUMENTS)) -> Path:
    docs = tmp_path / "checkout" / "docs"
    docs.mkdir(parents=True)
    for name in names:
        (docs / name).write_bytes(FAKE_DOCUMENTS[name].encode("utf-8"))
    return docs


def test_rule_documents_are_copied_unchanged_listed_and_named_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _write_ledger(tmp_path)
    docs = _fake_docs(tmp_path)
    monkeypatch.setattr(release, "_source_checkout_docs", lambda: docs)
    monkeypatch.setattr(release, "_git_output", _fake_git(""))
    config = load(_config(tmp_path, 'repository_url = "https://example.org/archive"'))
    output = build_release(config, "docs", rng=random.Random(1)).output
    manifest = json.loads((output / "open" / "MANIFEST.json").read_text(encoding="utf-8"))
    for name, text in FAKE_DOCUMENTS.items():
        copied = (output / "open" / name).read_bytes()
        assert copied == text.encode("utf-8") == (docs / name).read_bytes()
        assert manifest["files"][f"open/{name}"] == {"sha256": hashlib.sha256(copied).hexdigest()}
        assert not (output / "request" / name).exists()
    assert "RULES.md, CAREER.md, EXPLORE.md, RELEASE.md, EVALUATION.md" in manifest["note"]
    assert "AGPL-3.0-only" in manifest["note"] and "Not copied" not in manifest["note"]
    readme = (output / "open" / "README.md").read_text(encoding="utf-8")
    assert (
        "`RULES.md`, `CAREER.md`, `EXPLORE.md`, `RELEASE.md` and `EVALUATION.md` are copies of the software's "
        "rule documents at the build commit and keep the software's licence (AGPL-3.0-only); the dataset "
        "licence does not apply to them."
    ) in readme
    for tier in ("open", "request"):
        codebook = (output / tier / "CODEBOOK.md").read_text(encoding="utf-8")
        copies = codebook.index("The open record holds copies of the software's rule documents")
        permalink = codebook.index(f"Rule ids point at https://example.org/archive/blob/{COMMIT}/docs/RULES.md")
        # The copies are named first and the commit permalink is kept.
        assert copies < permalink
        assert "`RULES.md` (the rule ids), `CAREER.md` (D1–D5), `EXPLORE.md` (R1–R2)" in codebook
        assert "`RELEASE.md` (REL-GEO and the CV weight, IPW) and `EVALUATION.md`" in codebook
    # Without copies the pointer is the sentence it was.
    assert release._rules_pointer("https://example.org/archive", COMMIT).startswith("Rule ids point at https://")
    assert release._rules_pointer("", "", ["RULES.md"]).startswith(
        "The open record holds copies of the software's rule documents, where the rule ids are defined: "
        "`RULES.md` (the rule ids). Rule ids point at docs/RULES.md"
    )


def test_a_missing_rule_document_is_skipped_and_named_in_the_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _write_ledger(tmp_path)
    # No checkout at all: an installed package. Nothing is copied and the note says so.
    output = build_release(load(_config(tmp_path)), "installed", rng=random.Random(1)).output
    manifest = json.loads((output / "open" / "MANIFEST.json").read_text(encoding="utf-8"))
    assert not any((output / "open" / name).exists() for name in release.RULE_DOCUMENTS)
    assert "Not copied" in manifest["note"]
    assert all(f"docs/{name}" in manifest["note"] for name in release.RULE_DOCUMENTS)
    readme = (output / "open" / "README.md").read_text(encoding="utf-8")
    assert "rule documents" not in readme
    assert "The open record holds copies" not in (output / "open" / "CODEBOOK.md").read_text(encoding="utf-8")
    # A checkout with two of the five: those two are copied and named, the rest are named as missing.
    docs = _fake_docs(tmp_path, ("RULES.md", "EXPLORE.md"))
    monkeypatch.setattr(release, "_source_checkout_docs", lambda: docs)
    output = build_release(load(_config(tmp_path)), "partial-docs", rng=random.Random(1)).output
    manifest = json.loads((output / "open" / "MANIFEST.json").read_text(encoding="utf-8"))
    assert sorted(name for name in release.RULE_DOCUMENTS if (output / "open" / name).exists()) == ["EXPLORE.md", "RULES.md"]
    assert "bytes unchanged, under its licence (AGPL-3.0-only): RULES.md, EXPLORE.md." in manifest["note"]
    assert "docs/CAREER.md, docs/RELEASE.md, docs/EVALUATION.md." in manifest["note"]
    readme = (output / "open" / "README.md").read_text(encoding="utf-8")
    assert "`RULES.md` and `EXPLORE.md` are copies of the software's rule documents" in readme
    assert "`CAREER.md`" not in readme
    codebook = (output / "open" / "CODEBOOK.md").read_text(encoding="utf-8")
    assert "`RULES.md` (the rule ids) and `EXPLORE.md` (R1–R2). Rule ids point at docs/RULES.md" in codebook


def test_a_copied_rule_document_is_scanned_like_every_open_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _write_ledger(tmp_path)
    docs = _fake_docs(tmp_path)
    monkeypatch.setattr(release, "_source_checkout_docs", lambda: docs)
    # The name scan skips a line that names the configured creator (a citation line), and the
    # default family name is "Example", so this build has a creator the test lines do not name.
    config = load(_config(tmp_path, 'creator_family = "Curator"\ncreator_given = "Sample"'))
    (docs / "RELEASE.md").write_text("# Release\n\nAn id such as GY-000000 is refused.\n", encoding="utf-8")
    with pytest.raises(ReleaseError, match="REL-GEO: open/RELEASE.md contains a person id"):
        build_release(config, "doc-id", rng=random.Random(1))
    (docs / "RELEASE.md").write_text(FAKE_DOCUMENTS["RELEASE.md"], encoding="utf-8")
    (docs / "RULES.md").write_text("# Rules\n\nA rule that names Example Person 03.\n", encoding="utf-8")
    # The copies are the software's own published text, not derived from the register, so the
    # name-token scan does not read them. The identifier scan above and the hidden-name scan below do.
    build_release(config, "doc-name", rng=random.Random(1))
    assert (config.data / "release" / "doc-name" / "open" / "RULES.md").is_file()
    (docs / "RULES.md").write_text(f"# Rules\n\nA rule that names {HIDDEN_EN}.\n", encoding="utf-8")
    with pytest.raises(ReleaseError, match="a hidden name is in the release"):
        build_release(config, "doc-hidden", rng=random.Random(1))
    for version in ("doc-id", "doc-hidden"):
        assert not (config.data / "release" / version).exists()


def test_the_rule_documents_of_this_checkout_pass_the_open_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The five documents as they are in this repository can be deposited with a fictitious build.

    docs/RELEASE.md describes the person-id pattern in words for this reason:
    a literal id in it would stop every build that copies it (REL-GEO).
    """
    docs = ROOT / "docs"
    for name in release.RULE_DOCUMENTS:
        assert (docs / name).is_file(), name
    monkeypatch.undo()
    monkeypatch.setattr(release, "_git_output", lambda arguments, cwd: None)
    assert release._source_checkout_docs() == docs
    _write_ledger(tmp_path)
    output = build_release(load(_config(tmp_path)), "real-docs", rng=random.Random(1)).output
    for name in release.RULE_DOCUMENTS:
        assert (output / "open" / name).read_bytes() == (docs / name).read_bytes()
    texts = {name: (docs / name).read_text(encoding="utf-8") for name in release.RULE_DOCUMENTS}
    assert open_person_level_leaks({}, texts) == []


# ---- [release] open_roster: the roster files are open files, the CV-derived files stay on request ----

OPEN_ROSTER = """
open_names = false
open_roster = true
pseudonym = "per_release"
licence = "CC-BY-4.0"
commercial_use = false
k = 10
"""
ROSTER_FILES = ("roster_facts.csv", "roster_names.csv")
PSEUDONYM_TOKEN = "ps" + "0a1b2c3d" * 4


def _open_the_roster(config_path: Path) -> Path:
    """Switch an already written test configuration to ``open_roster = true``."""
    text = config_path.read_text(encoding="utf-8")
    assert text.count("open_names = false\n") == 1
    config_path.write_text(text.replace("open_names = false\n", "open_names = false\nopen_roster = true\n"), encoding="utf-8")
    return config_path


@needs_production_field
def test_open_roster_is_a_boolean_setting_that_defaults_to_false(tmp_path: Path):
    assert ReleaseSettings().open_roster is False
    assert load(_config(tmp_path)).release.open_roster is False
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ConfigWarning)
        assert load(_config(tmp_path, OPEN_ROSTER)).release.open_roster is True
    assert not caught
    with pytest.raises(TypeError, match="open_roster must be true or false"):
        load(_config(tmp_path, 'open_roster = "yes"'))
    # The reference archive deposits the roster layer (author decision, 2026-12-14).
    assert load(ROOT / "deploy" / "giye.production.toml").release.open_roster is True


def test_open_roster_writes_the_roster_files_to_open_and_the_cv_files_to_request(tmp_path: Path):
    _write_ledger(tmp_path)
    result = build_release(load(_config(tmp_path, OPEN_ROSTER)), "roster", rng=random.Random(1))
    output = result.output
    for name in ROSTER_FILES:
        assert (output / "open" / name).is_file() and not (output / "request" / name).exists()
    assert sorted(path.name for path in (output / "request").iterdir()) == [
        "CODEBOOK.md",
        "MANIFEST.json",
        "README.md",
        "activities.csv",
        "people.csv",
    ]
    assert not (output / "open" / "people.csv").exists() and not (output / "open" / "activities.csv").exists()
    roster = _rows(output / "open" / "roster_facts.csv")
    assert list(roster[0]) == ["gy_id", "frame_code", "programme", "year", "source_url", "collected_at", "staff"]
    assert len(roster) == 15 and "GY-000001" in {row["gy_id"] for row in roster}
    names = _rows(output / "open" / "roster_names.csv")
    assert list(names[0]) == ["gy_id", "name_ko", "name_en", "aliases"]
    assert len(names) == 15 and names[0]["name_ko"] == "예시인물01"
    # The same files and rows as the request-only build writes; only the tier differs.
    plain = build_release(load(_config(tmp_path)), "plain", rng=random.Random(1)).output
    for name in ROSTER_FILES:
        assert (output / "open" / name).read_bytes() == (plain / "request" / name).read_bytes()
    assert sorted(path.name for path in (plain / "request").iterdir()) == [
        "CODEBOOK.md",
        "MANIFEST.json",
        "README.md",
        "activities.csv",
        "people.csv",
        "roster_facts.csv",
        "roster_names.csv",
    ]

    # A person hidden by request, a person out of scope and a person of an excluded programme are nowhere.
    everything = _text(output)
    assert HIDDEN_EN not in everything and HIDDEN_KO not in everything and "GY-000099" not in everything
    assert OUTSIDE not in everything and SKIPPED not in everything and "GY-000088" not in everything
    # Names, person ids and the per-person rows are in the two roster files and in no other open file.
    for path in sorted((output / "open").iterdir()):
        if path.name in ROSTER_FILES:
            continue
        text = path.read_text(encoding="utf-8")
        assert "예시인물" not in text and "Example Person" not in text and "GY-0" not in text, path.name
    assert "GY-0" not in (output / "zenodo" / "open.zenodo.json").read_text(encoding="utf-8")
    # The code of the request files, the CV address and the titles are in no open file.
    open_text = _text(output / "open")
    people = _rows(output / "request" / "people.csv")
    assert len(people) == 15 and "pseudonym" in people[0] and "gy_id" not in people[0]
    assert all(row["pseudonym"] not in open_text for row in people)
    assert CV_URL not in everything and TITLE not in everything and "cv:CV-DEMO" not in everything
    assert "GY-0" not in _text(output / "request")
    assert not result.key_path.is_relative_to(output)

    manifest = json.loads((output / "open" / "MANIFEST.json").read_text(encoding="utf-8"))
    assert (output / "request" / "MANIFEST.json").read_bytes() == (output / "open" / "MANIFEST.json").read_bytes()
    assert manifest["open_roster"] is True and "open_names" not in manifest
    assert manifest["files"]["open/roster_facts.csv"]["rows"] == 15
    assert manifest["counts"]["open/roster_names.csv"] == 15
    digest = hashlib.sha256((output / "open" / "roster_facts.csv").read_bytes()).hexdigest()
    assert manifest["files"]["open/roster_facts.csv"]["sha256"] == digest
    assert not any(name.startswith("request/roster_") for name in manifest["files"])
    assert {name for name in manifest["counts"] if name.startswith("request/")} == {
        "request/people.csv",
        "request/activities.csv",
    }
    assert manifest["tiers"] == {"open": "zenodo", "request": "provided by the author on request; not deposited"}
    assert "roster_facts.csv and roster_names.csv are in open/" in manifest["note"]
    plain_manifest = json.loads((plain / "open" / "MANIFEST.json").read_text(encoding="utf-8"))
    assert plain_manifest["open_roster"] is False and "open_roster" not in plain_manifest["note"]
    assert "request/roster_facts.csv" in plain_manifest["files"] and "open/roster_facts.csv" not in plain_manifest["files"]

    # The codebook documents the two files where they are, and the request codebook has the CV files only.
    codebook = (output / "open" / "CODEBOOK.md").read_text(encoding="utf-8")
    assert "| `open/roster_facts.csv` | `gy_id` |" in codebook and "| `open/roster_names.csv` | `name_ko` |" in codebook
    assert "request/roster_" not in codebook
    assert "Names are never in the open record" not in codebook
    request_codebook = (output / "request" / "CODEBOOK.md").read_text(encoding="utf-8")
    assert "roster_facts.csv` |" not in request_codebook and "roster_names.csv` |" not in request_codebook
    assert "| `request/people.csv` | `pseudonym` |" in request_codebook
    assert "| `request/roster_facts.csv` | `gy_id` |" in (plain / "open" / "CODEBOOK.md").read_text(encoding="utf-8")


def test_open_roster_rel_geo_allows_person_columns_in_the_roster_files_only():
    facts = ["gy_id", "frame_code", "programme", "year", "source_url", "collected_at", "staff"]
    names = ["gy_id", "name_ko", "name_en", "aliases"]
    roster_texts = {"roster_facts.csv": "gy_id,frame_code\nGY-000001,EXAMPLE-ALPHA-2020\n", "roster_names.csv": "GY-000001,예시인물01\n"}
    assert open_person_level_leaks({"roster_facts.csv": facts, "roster_names.csv": names}, roster_texts, open_roster=True) == []
    # Without the setting the same files are person-level, as before.
    assert open_person_level_leaks({"roster_facts.csv": facts}, {"roster_facts.csv": roster_texts["roster_facts.csv"]}) == [
        "open/roster_facts.csv has person-level columns ['gy_id']",
        "open/roster_facts.csv contains a person id",
    ]
    # Every other open file is checked as before: a person column, a name column, a person id.
    assert open_person_level_leaks({"editions.csv": ["programme", "gy_id"]}, {}, open_roster=True) == [
        "open/editions.csv has person-level columns ['gy_id']"
    ]
    assert open_person_level_leaks({"institutions.csv": ["name", "name_ko"]}, {}, open_roster=True) == [
        "open/institutions.csv has person-level columns ['name_ko']"
    ]
    assert open_person_level_leaks({"programmes.csv": ["code", "name_ko", "name_en"]}, {}, open_roster=True) == []
    for label in ("README.md", "editions.csv", "MANIFEST.json", "../zenodo/open.zenodo.json"):
        assert open_person_level_leaks({}, {label: "see GY-000042"}, open_roster=True) == [
            f"open/{label} contains a person id"
        ]
    # The code of the request files and the ledger id are refused in the roster files too.
    assert open_person_level_leaks({"roster_names.csv": [*names, "pseudonym"]}, {}, open_roster=True) == [
        "open/roster_names.csv has person-level columns ['pseudonym']"
    ]
    assert open_person_level_leaks({"roster_facts.csv": [*facts, "ledger_id"]}, {}, open_roster=True) == [
        "open/roster_facts.csv has person-level columns ['ledger_id']"
    ]
    assert open_person_level_leaks({}, {"roster_names.csv": f"GY-000001,a,b,{PSEUDONYM_TOKEN}\n"}, open_roster=True) == [
        "open/roster_names.csv contains a pseudonym"
    ]
    assert open_person_level_leaks({}, {"roster_facts.csv": "GY-000001,LED-0123456789\n"}, open_roster=True) == [
        "open/roster_facts.csv contains a ledger id"
    ]
    assert open_person_level_leaks({}, {"README.md": f"the code {PSEUDONYM_TOKEN} is"}, open_roster=True) == [
        "open/README.md contains a pseudonym"
    ]


def test_open_roster_build_stops_on_a_person_id_elsewhere_and_on_a_pseudonym_in_a_roster_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _write_ledger(tmp_path)
    config_path = _config(tmp_path, OPEN_ROSTER)
    frames = tmp_path / "frames.yml"
    original = frames.read_text(encoding="utf-8")
    frames.write_text(
        original.replace(
            "Residents are selected by an open call and a jury.",
            "Residents such as GY-000003 are selected by an open call and a jury.",
        ),
        encoding="utf-8",
    )
    with pytest.raises(ReleaseError, match="REL-GEO: open/programme_verdicts.csv contains a person id; open/programmes.csv"):
        build_release(load(config_path), "id-elsewhere", rng=random.Random(1))
    frames.write_text(original, encoding="utf-8")

    real_names = release._request_roster_names

    def names_with_a_code(population):
        rows = real_names(population)
        rows[0]["aliases"] = PSEUDONYM_TOKEN
        return rows

    monkeypatch.setattr(release, "_request_roster_names", names_with_a_code)
    with pytest.raises(ReleaseError, match="REL-GEO: open/roster_names.csv contains a pseudonym"):
        build_release(load(config_path), "code-in-roster", rng=random.Random(1))
    for version in ("id-elsewhere", "code-in-roster"):
        assert not (tmp_path / "data" / "release" / version).exists()
        assert not (tmp_path / "data" / "release" / f".{version}.tmp").exists()


def test_open_roster_still_stops_on_open_names_a_hidden_person_and_a_name_in_prose(tmp_path: Path):
    _write_ledger(tmp_path)
    with pytest.raises(ReleaseError, match="open_roster = true") as stopped:
        build_release(load(_config(tmp_path, OPEN_ROSTER.replace("open_names = false", "open_names = true"))), "names")
    assert "request-only" in str(stopped.value)
    # A published name in another open file stops the build: the roster files are the only exception.
    config_path = _config(tmp_path, OPEN_ROSTER)
    frames = tmp_path / "frames.yml"
    original = frames.read_text(encoding="utf-8")
    frames.write_text(
        original.replace("Residents are selected by an open call and a jury.", "Example Person 02 was selected by a jury."),
        encoding="utf-8",
    )
    with pytest.raises(ReleaseError, match="open names: open/programmes.csv column access_mode contains a published name"):
        build_release(load(config_path), "name-elsewhere", rng=random.Random(1))
    # A hidden person stops the build wherever the name is, as in the request-only build.
    frames.write_text(
        original.replace("Residents are selected by an open call and a jury.", f"{HIDDEN_EN} was selected by a jury."),
        encoding="utf-8",
    )
    with pytest.raises(ReleaseError, match="a hidden name is in the release"):
        build_release(load(config_path), "hidden", rng=random.Random(1))
    assert not (tmp_path / "data" / "release").exists() or not any((tmp_path / "data" / "release").iterdir())


def test_open_roster_cv_check_reads_the_roster_files_and_takes_a_roster_source_as_one(tmp_path: Path):
    facts = ["gy_id", "frame_code", "programme", "year", "source_url", "collected_at", "staff"]
    secrets = {"cv_urls": {CV_URL}, "titles": {"GY-000001", "2020-06-01", "0", "Example Alias"}}
    row = {
        "gy_id": "GY-000001",
        "frame_code": "EXAMPLE-ALPHA-2020",
        "programme": "EXAMPLE-ALPHA",
        "year": "2020",
        "source_url": CV_URL,
        "collected_at": "2020-06-01",
        "staff": "0",
    }
    tables = {
        "roster_facts.csv": (facts, [row]),
        "roster_names.csv": (["gy_id", "name_ko", "name_en", "aliases"], [{"gy_id": "GY-000001", "aliases": "Example Alias"}]),
    }
    # The row's own source is a roster source. An id, a date or a flag that equals a title is the column's own value.
    assert release._open_cv_leaks(tables, secrets, {CV_URL}) == []
    assert release._open_cv_leaks(tables, secrets, set()) == ["open/roster_facts.csv column source_url contains a CV URL"]
    # Another open table gets no such allowance for the same columns.
    assert release._open_cv_leaks({"editions.csv": (["staff"], [{"staff": "0"}])}, secrets, set()) == [
        "open/editions.csv column staff equals a CV or activity title"
    ]
    assert release._open_cv_leaks({"roster_facts.csv": ([*facts, "origin"], [{**row, "origin": "cv:CV-DEMO"}])}, secrets, {CV_URL}) == [
        "open/roster_facts.csv has CV-row columns ['origin']",
        "open/roster_facts.csv column origin contains a cv: origin",
    ]
    # On a build: a roster row whose source is also a CV address is written; the same address in a
    # request-only build stays in request/ and reaches no open file.
    _write_ledger(tmp_path)
    membership_path = tmp_path / "data" / "ledger" / "frame_membership.csv"
    membership = _rows(membership_path)
    membership[0]["source_url"] = CV_URL
    write_csv(path=membership_path, fields=MEMBERSHIP_FIELDS, rows=membership)
    output = build_release(load(_config(tmp_path, OPEN_ROSTER)), "shared-source", rng=random.Random(1)).output
    assert [row["source_url"] for row in _rows(output / "open" / "roster_facts.csv")].count(CV_URL) == 1
    for path in sorted((output / "open").iterdir()):
        if path.name != "roster_facts.csv":
            assert CV_URL not in path.read_text(encoding="utf-8"), path.name
    plain = build_release(load(_config(tmp_path)), "shared-source-plain", rng=random.Random(1)).output
    assert CV_URL not in _text(plain / "open")


def test_open_roster_makes_the_four_roster_tables_exact_and_leaves_the_cv_tables_alone(tmp_path: Path):
    config_path = _write_registry_ledger(tmp_path)
    plain = build_release(load(config_path), "rounded", rng=random.Random(1)).output
    output = build_release(load(_open_the_roster(config_path)), "exact", rng=random.Random(1)).output
    roster = _rows(output / "open" / "roster_facts.csv")

    # editions.csv: the exact count of every edition, also under k; never the token.
    editions = {(row["programme"], row["year"]): row for row in _rows(output / "open" / "editions.csv")}
    assert {key: row["n_people"] for key, row in editions.items()} == {
        ("EXAMPLE-ALPHA", "2020"): "12",
        ("EXAMPLE-ALPHA", "2021"): "3",
        ("EXAMPLE-BETA", "2022"): "13",
        ("EXAMPLE-GAMMA", "undated"): "4",
    }
    # The other columns are what the request-only build writes.
    rounded_editions = {(row["programme"], row["year"]): row for row in _rows(plain / "open" / "editions.csv")}
    assert rounded_editions[("EXAMPLE-ALPHA", "2021")]["n_people"] == "suppressed"
    for key, row in editions.items():
        assert {**row, "n_people": ""} == {**rounded_editions[key], "n_people": ""}
    # A reader can redo the count from the open roster facts.
    recount: dict[tuple[str, str], set[str]] = {}
    for row in roster:
        recount.setdefault((row["programme"], row["year"] or "undated"), set()).add(row["gy_id"])
    assert {key: str(len(people)) for key, people in recount.items()} == {key: row["n_people"] for key, row in editions.items()}

    # programme_overlap.csv: every pair that shares a person, exact; the same code twice is the entrants.
    overlap = _rows(output / "open" / "programme_overlap.csv")
    assert [(row["programme_a"], row["programme_b"], row["n_people"]) for row in overlap] == [
        ("EXAMPLE-ALPHA", "EXAMPLE-ALPHA", "15"),
        ("EXAMPLE-ALPHA", "EXAMPLE-BETA", "12"),
        ("EXAMPLE-ALPHA", "EXAMPLE-GAMMA", "4"),
        ("EXAMPLE-BETA", "EXAMPLE-BETA", "12"),
        ("EXAMPLE-BETA", "EXAMPLE-GAMMA", "3"),
        ("EXAMPLE-GAMMA", "EXAMPLE-GAMMA", "4"),
    ]
    entrants: dict[str, set[str]] = {}
    for row in roster:
        if row["staff"] == "0":
            entrants.setdefault(row["programme"], set()).add(row["gy_id"])
    for row in overlap:
        assert int(row["n_people"]) == len(entrants[row["programme_a"]] & entrants[row["programme_b"]])

    # edition_year.csv and entry_generation.csv: every cell, exact, plain percent, never a bound.
    first = _rows(output / "open" / "edition_year.csv")
    assert [(row["programme"], row["year"], row["measure"], row["n_people"], row["share"], row["suppressed"]) for row in first] == [
        ("EXAMPLE-ALPHA", "2020", "first_timers", "12", "80", "no"),
        ("EXAMPLE-ALPHA", "2021", "first_timers", "3", "20", "no"),
        ("EXAMPLE-BETA", "2022", "first_timers", "12", "100", "no"),
        ("EXAMPLE-GAMMA", "undated", "first_timers", "4", "100", "no"),
    ]
    generations = _rows(output / "open" / "entry_generation.csv")
    assert [(row["programme"], row["generation"], row["n_people"], row["share"], row["suppressed"]) for row in generations] == [
        ("EXAMPLE-ALPHA", "GEN-2020", "15", "100", "no"),
        ("EXAMPLE-BETA", "GEN-2020", "12", "100", "no"),
        ("EXAMPLE-GAMMA", "GEN-2020", "4", "100", "no"),
    ]
    for name in ("editions.csv", "programme_overlap.csv", "edition_year.csv", "entry_generation.csv"):
        text = (output / "open" / name).read_text(encoding="utf-8")
        assert "suppressed,\n" not in text and ",suppressed," not in text and ">=90" not in text, name
    # The request-only build of the same ledger leaves the cells under k out.
    assert [row["programme"] for row in _rows(plain / "open" / "entry_generation.csv")] == ["EXAMPLE-ALPHA", "EXAMPLE-BETA"]
    assert "EXAMPLE-GAMMA" not in (plain / "open" / "programme_overlap.csv").read_text(encoding="utf-8")

    # The tables that count CV rows or records are the same bytes in both modes (D1–D5).
    for name in ("activity_kind_year.csv", "venue_country_period.csv", "record_depth.csv", "institutions.csv", "stats.json"):
        assert (output / "open" / name).read_bytes() == (plain / "open" / name).read_bytes(), name
    for name in ("programmes.csv", "programme_verdicts.csv"):
        assert (output / "open" / name).read_bytes() == (plain / "open" / name).read_bytes(), name
    kinds = _rows(output / "open" / "activity_kind_year.csv")
    assert all(row["n_people"] in {"suppressed", ">=90"} or int(row["n_people"]) % 5 == 0 for row in kinds)

    # The codebook defines the count columns as exact and says why.
    codebook = (output / "open" / "CODEBOOK.md").read_text(encoding="utf-8")

    def definition(table: str, column: str) -> str:
        return next(line for line in codebook.splitlines() if line.startswith(f"| `open/{table}` | `{column}` |"))

    for table in ("editions.csv", "programme_overlap.csv", "edition_year.csv", "entry_generation.csv"):
        line = definition(table, "n_people")
        assert "xact" in line and "open/roster_facts.csv" in line and "contradict that file" in line, table
        assert "ounded to 5" not in line and "omitted, so" not in line, table
    assert "Every pair that shares at least one person is written" in definition("programme_overlap.csv", "n_people")
    assert "Not additive" in definition("programme_overlap.csv", "n_people")
    assert "from the exact counts" in definition("edition_year.csv", "share")
    assert ">=90" not in definition("entry_generation.csv", "share")
    assert "Always no" in definition("edition_year.csv", "suppressed")
    assert "The cell is suppressed when this is under k" in definition("activity_kind_year.csv", "n_people")
    plain_codebook = (plain / "open" / "CODEBOOK.md").read_text(encoding="utf-8")
    assert "| `open/edition_year.csv` | `n_people` | string | D4, D5 | Rounded to 5." in plain_codebook


def test_open_roster_texts_describe_the_open_roster_and_the_default_texts_are_unchanged(tmp_path: Path):
    _write_ledger(tmp_path)
    plain = build_release(load(_config(tmp_path)), "plain", rng=random.Random(1)).output
    output = build_release(load(_config(tmp_path, OPEN_ROSTER)), "roster", rng=random.Random(1)).output

    readme = (output / "open" / "README.md").read_text(encoding="utf-8")
    assert "| `roster_facts.csv` | open |" in readme and "| `roster_names.csv` | open |" in readme
    assert "| `people.csv` | request |" in readme and "| `activities.csv` | request |" in readme
    assert "It has no person-level rows." not in readme
    assert "The roster files are `roster_facts.csv`" in readme and "Their rows are\nperson-level." in readme
    assert "They repeat what the programmes announced" in readme
    assert "(`people.csv` and `activities.csv`) are not\ndeposited." in readme
    assert "career profiles of living people" in readme
    assert "## How to request the career files" in readme and "## How to request the person-level files" not in readme
    assert "The files provided on request are `people.csv` and\n`activities.csv`" in readme
    assert "Their\ncounts are exact and every cell is written." in readme
    assert "its `n_people` is `suppressed`" not in readme and "a pair under 10 is left out" not in readme
    assert "the exact number of people on its roster" in readme
    assert "The open record does not contain CV\nrows" in readme
    assert "does not contain roster rows" not in readme
    withdrawal = readme.split("## How to ask for a correction or a withdrawal\n", 1)[1].split("\n## ", 1)[0]
    assert "takes the name and the records down" in withdrawal
    assert "rows are left out of the next version of this record" in withdrawal
    assert "asks the\nrepository to withdraw the earlier versions" in withdrawal
    assert "downloaded cannot be recalled" in withdrawal
    assert "no person-level file is deposited" not in withdrawal

    dua = (output / "open" / "DUA.md").read_text(encoding="utf-8")
    assert "covers the request files (`request/`): `people.csv` and\n`activities.csv`." in dua
    assert "this agreement does not cover them" in dua
    assert (
        "you will not link the codes of `people.csv` or `activities.csv` to a `gy_id`, to a name or to rows of the "
        "open roster files (`roster_facts.csv` and `roster_names.csv`)."
    ) in dua
    assert "authority file" not in dua and "Wikidata" not in dua
    assert "Joining to the open institution list on `venue_id` or `funder_id`" in dua
    for clause in ("1. Research use.", "2. No re-identification.", "3. No linkage to identify people.", "4. No redistribution.", "5. Citation.", "6. Deletion on request.", "7. Contact.", "8. Security.", "9. Term.", "10. Parties."):
        assert clause in dua, clause
    assert "Commercial use is not allowed." in dua
    assert "The author reviews every request. There is no automatic approval and no embargo." in dua

    request_readme = (output / "request" / "README.md").read_text(encoding="utf-8")
    assert "- `roster_facts.csv`" not in request_readme and "- `roster_names.csv`" not in request_readme
    assert "- `people.csv`" in request_readme and "- `activities.csv`" in request_readme
    assert "are in the open record and not in this folder" in request_readme
    description = json.loads((output / "zenodo" / "open.zenodo.json").read_text(encoding="utf-8"))["description"]
    assert "The roster files list who took part in which edition" in description
    assert "Counts taken from the roster files are exact." in description
    assert "Career rows derived from CVs" in description and "are not deposited" in description
    assert "Person-level files (roster rows, names" not in description
    for text in (readme, dua, request_readme, description, _text(output / "open"), _text(output / "request")):
        for word in ("exempt", "ethics committee", "unlawful", "anonymous", "anonymised"):
            assert word not in text.lower(), word

    # The request-only build says what it said before the setting existed.
    plain_readme = (plain / "open" / "README.md").read_text(encoding="utf-8")
    assert "It has no person-level rows." in plain_readme
    assert "| `roster_facts.csv` | request |" in plain_readme and "| `roster_names.csv` | request |" in plain_readme
    assert "## How to request the person-level files" in plain_readme
    assert "which is why\nno person-level file is deposited." in plain_readme
    assert "does not contain roster rows, names, `gy_id` values or CV rows" in plain_readme
    plain_dua = (plain / "open" / "DUA.md").read_text(encoding="utf-8")
    assert "`roster_facts.csv`,\n`roster_names.csv`, `people.csv` and `activities.csv`" in plain_dua
    assert "Linking the names in `roster_names.csv` to an authority file or to Wikidata is allowed" in plain_dua
    assert "you will not try to link those rows back to a person or to a `gy_id`." in plain_dua
    assert "- `roster_facts.csv`" in (plain / "request" / "README.md").read_text(encoding="utf-8")
    plain_description = json.loads((plain / "zenodo" / "open.zenodo.json").read_text(encoding="utf-8"))["description"]
    assert "Person-level files (roster rows, names and career rows) are not deposited" in plain_description


def test_open_roster_build_passes_with_the_rule_documents_of_this_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """docs/RELEASE.md describes ids and pseudonym tokens in words, so the copy passes REL-GEO in both modes."""
    monkeypatch.undo()
    monkeypatch.setattr(release, "_git_output", lambda arguments, cwd: None)
    _write_ledger(tmp_path)
    output = build_release(load(_config(tmp_path, OPEN_ROSTER)), "real-docs-roster", rng=random.Random(1)).output
    for name in release.RULE_DOCUMENTS:
        assert (output / "open" / name).read_bytes() == (ROOT / "docs" / name).read_bytes()
    texts = {name: (ROOT / "docs" / name).read_text(encoding="utf-8") for name in release.RULE_DOCUMENTS}
    assert open_person_level_leaks({}, texts, open_roster=True) == []
    assert "open_roster" in texts["RELEASE.md"]


# ---- [release] plain_texts: deposit texts for a reader who has only the deposit ----

PLAIN_TEXTS = OPEN_ROSTER + "plain_texts = true\n"
RULE_DOCUMENT_NAMES = ("RULES.md", "CAREER.md", "EXPLORE.md", "RELEASE.md", "EVALUATION.md")


@needs_production_field
def test_plain_texts_is_a_setting_that_defaults_to_false_and_needs_the_open_roster(tmp_path: Path):
    assert ReleaseSettings().plain_texts is False
    assert load(_config(tmp_path)).release.plain_texts is False
    assert load(ROOT / "deploy" / "giye.production.toml").release.plain_texts is True
    _write_ledger(tmp_path)
    request_only = PLAIN_TEXTS.replace("open_roster = true\n", "")
    with pytest.raises(release.ReleaseError, match="plain_texts needs open_roster"):
        build_release(load(_config(tmp_path, request_only)), "plain", rng=random.Random(1))


def test_plain_text_problems_names_rule_ids_and_internal_words():
    assert release.plain_text_problems({"a": "rule K1 and REL-GEO, frames.yml"}) == [
        "a: K1",
        "a: REL-GEO",
        "a: frames.yml",
    ]
    # A column name that holds the word is not an internal word in a sentence.
    assert release.plain_text_problems({"a": "`frame_code` is the edition code; F1 to F5 are the criteria."}) == []


def test_plain_texts_write_the_deposit_without_rule_ids_or_rule_documents(tmp_path: Path):
    _write_ledger(tmp_path)
    output = build_release(load(_config(tmp_path, PLAIN_TEXTS)), "plain", rng=random.Random(1)).output
    for name in RULE_DOCUMENT_NAMES:
        assert not (output / "open" / name).exists()
    # The institution list has no column of rule ids.
    with (output / "open" / "institutions.csv").open(encoding="utf-8") as handle:
        assert "rules" not in next(csv.reader(handle))
    manifest = json.loads((output / "open" / "MANIFEST.json").read_text(encoding="utf-8"))
    assert "rule_ids" not in manifest
    assert manifest["note"].startswith("sha256 covers every file")
    texts = {
        "open/README.md": (output / "open" / "README.md").read_text(encoding="utf-8"),
        "open/CODEBOOK.md": (output / "open" / "CODEBOOK.md").read_text(encoding="utf-8"),
        "open/stats.json": (output / "open" / "stats.json").read_text(encoding="utf-8"),
        "request/README.md": (output / "request" / "README.md").read_text(encoding="utf-8"),
        "request/CODEBOOK.md": (output / "request" / "CODEBOOK.md").read_text(encoding="utf-8"),
        "manifest note": manifest["note"],
        "description": json.loads((output / "zenodo" / "open.zenodo.json").read_text(encoding="utf-8"))["description"],
    }
    assert release.plain_text_problems(texts) == []
    # The five criteria are stated in the README, and the codebook table has no rule column.
    assert all(f"- F{n} (" in texts["open/README.md"] for n in range(1, 6))
    assert "| File | Column | Type | Meaning |" in texts["open/CODEBOOK.md"]
    assert "| Rule |" not in texts["open/CODEBOOK.md"]
    assert texts["description"].startswith("<p>")
    # Every column of every written CSV is in the codebook.
    codebook = texts["open/CODEBOOK.md"]
    for tier in ("open", "request"):
        for path in sorted((output / tier).glob("*.csv")):
            with path.open(encoding="utf-8") as handle:
                for column in next(csv.reader(handle)):
                    assert f"| `{tier}/{path.name}` | `{column}` |" in codebook, (path.name, column)
    # Outside the texts the deposit is the open-roster deposit.
    roster = build_release(load(_config(tmp_path, OPEN_ROSTER)), "roster", rng=random.Random(1)).output
    for name in ("roster_facts.csv", "roster_names.csv", "programmes.csv", "editions.csv"):
        assert (output / "open" / name).read_bytes() == (roster / "open" / name).read_bytes()


# ROBOTS-WITHHOLD: CV rows read from a stored copy whose source robots.txt now refuses.
WITHHOLD = PLAIN_TEXTS + "withhold_robots_refused_cv = true\n"


def _refuse_cv_demo(tmp_path: Path, detail: str, *, last_status: str = "error", stored: bool = True) -> None:
    """Give CV-DEMO a stored copy, a latest pull state, and one queued pull failure."""
    ledger = tmp_path / "data" / "ledger"
    write_csv(
        path=ledger / "cv_sources.csv",
        fields=CV_SOURCES_FIELDS,
        rows=[
            empty_row(
                CV_SOURCES_FIELDS,
                source_id="CV-DEMO",
                ledger_id="LED-0001",
                url=CV_URL,
                active="true",
                last_status=last_status,
                snapshot_path="raw/cv/CV-DEMO/2026-09-01" if stored else "",
            )
        ],
    )
    write_csv(
        path=ledger / "review_queue.csv",
        fields=REVIEW_FIELDS,
        rows=[
            empty_row(
                REVIEW_FIELDS,
                queue_id="Q1",
                ledger_id="LED-0001",
                reason="cv_pull_failed",
                detail=detail,
                status="open",
                created_at="2026-10-05T00:00:00Z",
            )
        ],
    )


def _cv_origin_rows(output: Path) -> list[dict[str, str]]:
    with (output / "request" / "activities.csv").open(encoding="utf-8") as handle:
        return [row for row in csv.DictReader(handle) if row["origin_type"] == "cv"]


def test_withhold_robots_refused_cv_is_a_setting_that_defaults_to_false(tmp_path: Path):
    assert ReleaseSettings().withhold_robots_refused_cv is False
    _write_ledger(tmp_path)
    assert load(_config(tmp_path, WITHHOLD)).release.withhold_robots_refused_cv is True


def test_withhold_robots_refused_cv_leaves_out_rows_of_a_refused_stored_copy(tmp_path: Path):
    _write_ledger(tmp_path)
    refusal = f"CV-DEMO: RobotsDisallowed: not fetched (disallowed): {CV_URL}"
    _refuse_cv_demo(tmp_path, refusal)
    kept = build_release(load(_config(tmp_path, PLAIN_TEXTS)), "kept", rng=random.Random(1)).output
    assert _cv_origin_rows(kept)
    withheld = build_release(load(_config(tmp_path, WITHHOLD)), "withheld", rng=random.Random(1)).output
    assert _cv_origin_rows(withheld) == []
    stats = json.loads((withheld / "open" / "stats.json").read_text(encoding="utf-8"))
    assert stats["cv_withheld_robots"] == {"sources": 1, "rows": 15, "people": 15}
    assert "cv_withheld_robots" not in json.loads((kept / "open" / "stats.json").read_text(encoding="utf-8"))
    readme = (withheld / "open" / "README.md").read_text(encoding="utf-8")
    assert "CV rows read from 1 stored CV copies whose address the host's robots.txt now disallows" in readme
    assert "cv_withheld_robots" in (withheld / "open" / "CODEBOOK.md").read_text(encoding="utf-8")
    # The open CV tables count no row of the withheld source.
    with (withheld / "open" / "activity_kind_year.csv").open(encoding="utf-8") as handle:
        assert all(row["n_rows"] in ("0", "", release.SUPPRESSED) for row in csv.DictReader(handle))


@pytest.mark.parametrize(
    ("detail", "last_status", "stored"),
    [
        # An unreachable robots.txt says nothing about the host's rule.
        (f"CV-DEMO: RobotsRefused: not fetched (unreachable_disallowed): {CV_URL}", "error", True),
        # A later pull fetched the source again.
        (f"CV-DEMO: RobotsDisallowed: not fetched (disallowed): {CV_URL}", "unchanged", True),
        # No stored copy, so no row was read from one.
        (f"CV-DEMO: RobotsDisallowed: not fetched (disallowed): {CV_URL}", "error", False),
        # Another failure.
        ("CV-DEMO: HTTPError: 404", "error", True),
    ],
)
def test_withhold_robots_refused_cv_keeps_rows_the_rule_does_not_name(tmp_path: Path, detail, last_status, stored):
    _write_ledger(tmp_path)
    _refuse_cv_demo(tmp_path, detail, last_status=last_status, stored=stored)
    output = build_release(load(_config(tmp_path, WITHHOLD)), "rule", rng=random.Random(1)).output
    assert _cv_origin_rows(output)
    stats = json.loads((output / "open" / "stats.json").read_text(encoding="utf-8"))
    assert stats["cv_withheld_robots"]["sources"] == 0
