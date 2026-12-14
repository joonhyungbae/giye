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
    SCOPE_FIELDS,
    empty_row,
)
from giye.normalize.gazetteer import KR_REGION

ROOT = Path(__file__).resolve().parents[1]
_REAL_GIT_OUTPUT = release._git_output


@pytest.fixture(autouse=True)
def _no_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Builds in this file see no git checkout, so no test depends on the state of this repository."""
    monkeypatch.setattr(release, "_git_output", lambda arguments, cwd: None)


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
            allowed = {"name_ko", "name_en"} if path.name == "programmes.csv" else set()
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
    assert config.release.title == "Giye: open tables of a register of the people of Korean media art, 2000–2026"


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
            assert "--untracked-files=no" in arguments and arguments[-1] == ":/src"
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
