# SPDX-License-Identifier: AGPL-3.0-only
"""Site snapshot: who is published, tombstones, redirects, coverage, citations.

People and URLs are fictitious. The sentences match production build_site_dataset.py
and the production cite dialog.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from giye.config import load
from giye.ledger.io import write_csv
from giye.ledger.ledger import Ledger
from giye.ledger.schemas import ACTIVITIES_FIELDS, ARTISTS_FIELDS, LINKS_FIELDS, MEMBERSHIP_FIELDS, empty_row
from giye.normalize.kinds import ActivityKind, classify
from giye.publish.cite import citation_texts
from giye.publish.html import render
from giye.publish.snapshot import guess_medium, parse_year, publish, region_tags, resolve_frame_edition

NOW = datetime(2026, 1, 15, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]

FRAMES = """
version: 1
frames:
  - code: EXAMPLE-RESIDENCY
    name_en: Example Residency
    name_ko: 예시 레지던시
    source_url: https://example.org/residency/alumni
    roster_count: 4
    roster_size_declared: 4
    roster_size_source: https://example.org/residency/alumni
    years_covered: "2019"
    status: active
    eligibility:
      decision: included
      f1_purpose: The page states the field.
      f2_cohort: A jury selects the cohort.
      f3_territory: Held in the configured territory.
      f4_roster: The alumni page is the roster.
      f5_period: Editions since 2019.
"""


def _config(tmp_path: Path, frames: str = FRAMES) -> Path:
    (tmp_path / "frames.yml").write_text(frames, encoding="utf-8")
    path = tmp_path / "giye.toml"
    path.write_text(
        """
[archive]
name = "Synthetic field"
id_prefix = "GY"

[paths]
data = "data"
frames = "frames.yml"

[publish]
site_url = "https://example.org"
dataset_version = "0.2"
dataset_title = "Synthetic field"
citation_author = "Example Archive"
""",
        encoding="utf-8",
    )
    return path


def _artist(ledger_id: str, name: str, **extra: str) -> dict[str, str]:
    row = empty_row(
        ARTISTS_FIELDS,
        ledger_id=ledger_id,
        name_ko=name,
        status="STAGED",
        source_type="PUBLIC_RECORD",
        source_url="https://example.org/residency/alumni",
        collected_at="2026-01-15",
        cv_link_ok="no",
        frame_status="IN_FRAME",
        verification="UNVERIFIED",
    )
    row.update(extra)
    return row


def _activity(ledger_id: str, **extra: str) -> dict[str, str]:
    row = empty_row(
        ACTIVITIES_FIELDS,
        activity_id=extra.pop("activity_id", "act-1"),
        ledger_id=ledger_id,
        title=extra.pop("title", "EXAMPLE-RESIDENCY"),
        year=extra.pop("year", "2019"),
        activity_type="other",
        source_url="https://example.org/residency/alumni",
        source_type="PUBLIC_RECORD",
        collected_at="2026-01-15",
        publishable="yes",
        origin="EXAMPLE-RESIDENCY",
    )
    row.update(extra)
    return row


def _publish(tmp_path: Path, artists, activities=None, membership=None, *, frames: str = FRAMES, **tables) -> dict:
    cfg = load(_config(tmp_path, frames=frames))
    ledger = Ledger.open(cfg)
    ledger.write("artists", artists, task="test")
    ledger.write("activities", activities or [], task="test")
    ledger.write("frame_membership", membership or [], task="test")
    for name, rows in tables.items():
        ledger.write(name, rows, task="test")
    publish(cfg, now=NOW)
    site = cfg.site
    return {path.name: json.loads(path.read_text(encoding="utf-8")) for path in sorted(site.glob("*.json"))}


def test_citation_sentences_match_the_production_dialog():
    text = citation_texts(
        author="기예 Giye",
        title="김하늘",
        record_id="GY-000001",
        version="0.2",
        released="2026-01-10",
        url="https://giye.org/artist/GY-000001",
        year=2026,
        accessed="2026-01-15",
    )
    assert text["apa"] == (
        "기예 Giye. (2026). 김하늘 [Artist record GY-000001, Dataset v0.2 of 2026-01-10]. "
        "Retrieved 2026-01-15, from https://giye.org/artist/GY-000001"
    )
    assert text["chicago"] == (
        '기예 Giye. "김하늘." [Artist record GY-000001, Dataset v0.2 of 2026-01-10] 2026. '
        "Accessed 2026-01-15. https://giye.org/artist/GY-000001."
    )
    assert text["bibtex"] == (
        "@misc{giye_GY_000001,\n"
        "  author       = {{기예 Giye}},\n"
        "  title        = {김하늘},\n"
        "  note         = {Artist record GY-000001, Dataset v0.2 of 2026-01-10},\n"
        "  year         = {2026},\n"
        "  howpublished = {\\url{https://giye.org/artist/GY-000001}},\n"
        "  urldate      = {2026-01-15}\n"
        "}"
    )
    dataset = citation_texts(
        author="기예 Giye",
        title="Index",
        record_id=None,
        version="0.2",
        released="2026-01-10",
        url="https://giye.org/data",
        year=2026,
        accessed="2026-01-15",
    )
    assert dataset["apa"].startswith("기예 Giye. (2026). Index [Dataset v0.2 of 2026-01-10].")
    assert dataset["bibtex"].startswith("@misc{giye_dataset,")


def test_region_and_medium_keep_the_production_lists():
    # Incheon is tagged 경기 because that is what the production script wrote.
    assert region_tags("인천", "") == ["경기"]
    assert region_tags("대한민국", "") == ["기타"]
    assert region_tags("France", "") == ["기타"]
    assert guess_medium("video", "") == ["영상"]
    assert parse_year("about 2019") == 2019
    assert parse_year("") is None


def test_medium_guess_matches_whole_words_only():
    # Substrings used to tag every "art" XR, "Data" generative and "Motion Capture" video.
    assert guess_medium("Visual art, Multidisciplinary Arts", "예술") == []
    assert guess_medium("Data Science, Motion Capture", "예술, 기술") == []
    assert guess_medium("Artistic Research, Digital Humanities", "") == []
    assert guess_medium("Development, VR/AR/XR", "") == ["XR"]
    assert guess_medium("AI, Motion graphics", "") == ["영상", "생성·연산"]
    assert guess_medium("인터랙티브 설치", "") == ["인터랙티브"]


def test_edition_alias_is_declared_in_the_field():
    from giye.field import EditionAlias, Field, load_field, shipped_field_path

    field = Field(
        edition_aliases=(
            EditionAlias("SYNFLD-2025", "SYNFLD-CURRENT", "2025", "the live year is filed under the current frame"),
        )
    )
    registry = ["SYNFLD-CURRENT", "NORTH"]
    years = {"SYNFLD-CURRENT": "2024-2025", "NORTH": ""}
    assert resolve_frame_edition("SYNFLD-2025", registry, years, field=field) == ("SYNFLD-CURRENT", "2025")
    assert resolve_frame_edition("NORTH-2022", registry, years, field=field) == ("NORTH", "2022")
    assert resolve_frame_edition("EXAMPLE-RESIDENCY", ["EXAMPLE-RESIDENCY"], {"EXAMPLE-RESIDENCY": "2019"}) == (
        "EXAMPLE-RESIDENCY",
        "2019",
    )
    shipped = load_field(shipped_field_path())
    assert shipped.edition_aliases
    for alias in shipped.edition_aliases:
        assert alias.reason
        assert resolve_frame_edition(alias.membership, [alias.frame], {}, field=shipped) == (
            alias.frame,
            alias.edition,
        )


def test_published_page_keeps_source_year_and_coverage(tmp_path: Path):
    artists = [
        _artist("LED-haneul", "김하늘", gy_id="GY-000001", name_en="Haneul Kim", field="video"),
        _artist("LED-park", "박서연", gy_id="GY-000002"),
    ]
    activities = [
        _activity("LED-haneul", activity_id="act-h", title="〈푸른 신호〉", year="2019", role="작가"),
        _activity("LED-park", activity_id="act-p", title="EXAMPLE-RESIDENCY", year="2019"),
        _activity("LED-haneul", activity_id="act-noyear", title="No year", year=""),
    ]
    membership = [
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id=lid,
            frame_code="EXAMPLE-RESIDENCY",
            source_url="https://example.org/residency/alumni",
            collected_at="2026-01-15",
        )
        for lid in ("LED-haneul", "LED-park")
    ]
    site = _publish(tmp_path, artists, activities, membership)
    people = {row["id"]: row for row in site["artists.json"]}
    assert list(people) == ["GY-000001", "GY-000002"]
    haneul = people["GY-000001"]
    assert haneul["name_ko"] == "김하늘"
    assert haneul["source_url"] == "https://example.org/residency/alumni"
    assert haneul["collected_at"] == "2026-01-15"
    assert haneul["medium_tags"] == ["영상"]
    assert haneul["frame_editions"] == [{"frame": "EXAMPLE-RESIDENCY", "edition": "2019", "role": "작가"}]
    assert haneul["type"] == "individual"
    titles = [row["title"] for row in site["activities.json"] if row["artist_id"] == "GY-000001"]
    assert titles == ["〈푸른 신호〉"]
    assert site["activities.json"][0]["source_url"].startswith("https://")
    frame = site["frames.json"][0]
    assert frame["included_count"] == 2
    assert frame["roster_count"] == 4
    assert frame["coverage_pct"] == 50.0
    assert frame["eligibility"]["decision"] == "included"
    assert site["coverage.json"]["frames"][0]["coverage_pct"] == 50.0
    assert site["dataset_versions.json"][0]["version"] == "0.2"
    assert site["citations.json"]["dataset"]["url"] == "https://example.org/data"
    assert "Example Archive" in site["citations.json"]["artists"][0]["apa"]
    assert "GY-000001" in site["citations.json"]["artists"][0]["bibtex"]
    # The registry file is not rewritten. Counts live in the snapshot.
    assert "included_count" not in (tmp_path / "frames.yml").read_text(encoding="utf-8")


def test_field_keywords_are_published_in_order_as_written(tmp_path: Path):
    field = "Sound Studies,  Digital Humanities, Development (e.g., Web, Game), Artistic Research,"
    artists = [
        _artist("LED-haneul", "김하늘", gy_id="GY-000001", field=field),
        _artist("LED-park", "박서연", gy_id="GY-000002"),
    ]
    membership = [
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id=lid,
            frame_code="EXAMPLE-RESIDENCY",
            source_url="https://example.org/residency/alumni",
            collected_at="2026-01-15",
        )
        for lid in ("LED-haneul", "LED-park")
    ]
    site = _publish(tmp_path, artists, [], membership)
    people = {row["id"]: row for row in site["artists.json"]}
    assert people["GY-000001"]["field_keywords"] == [
        "Sound Studies",
        "Digital Humanities",
        "Development (e.g., Web, Game)",
        "Artistic Research",
    ]
    # The medium guess is unchanged by the list: whole words only, "Artistic" is not XR.
    assert people["GY-000001"]["medium_tags"] == ["사운드"]
    assert people["GY-000002"]["field_keywords"] == []


def test_hidden_record_is_a_tombstone_and_retired_id_redirects(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    artists = [
        _artist("LED-live", "김하늘", gy_id="GY-000001"),
        _artist("LED-hidden", "비공개", gy_id="GY-000002", status="HIDDEN_BY_REQUEST"),
        _artist("LED-gap", "빈번호", gy_id="GY-000006", status="STAGED", source_url=""),
    ]
    membership = [
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id="LED-live",
            frame_code="EXAMPLE-RESIDENCY",
            source_url="https://example.org/residency/alumni",
            collected_at="2026-01-15",
        )
    ]
    retired = [{"gy_id": "GY-000003", "merged_into_ledger_id": "LED-live", "retired_at": "2026-01-15"}]
    site = _publish(tmp_path, artists, membership=membership, gy_retired=retired)
    assert [row["id"] for row in site["artists.json"]] == ["GY-000001"]
    assert site["artist_stubs.json"] == {"GY-000002": "HIDDEN_BY_REQUEST", "GY-000006": "WITHDRAWN"}
    assert "비공개" not in json.dumps(site["artist_stubs.json"], ensure_ascii=False)
    assert site["gy_redirects.json"] == {"GY-000003": "GY-000001"}
    warning = capsys.readouterr().out
    assert "WARNING:" in warning
    assert "GY-000005" in warning
    pages = render(load(_config(tmp_path)))
    hidden = (tmp_path / "data" / "site" / "html" / "GY-000002.html").read_text(encoding="utf-8")
    assert "HIDDEN_BY_REQUEST" in hidden
    assert "비공개" not in hidden
    redirect = (tmp_path / "data" / "site" / "html" / "GY-000003.html").read_text(encoding="utf-8")
    assert 'href="GY-000001.html"' in redirect
    person = (tmp_path / "data" / "site" / "html" / "GY-000001.html").read_text(encoding="utf-8")
    assert "https://example.org/residency/alumni" in person
    assert ">source</a>" in person
    assert pages


def test_background_keeps_education_and_drops_scholarship_titles(tmp_path: Path):
    artists = [_artist("LED-haneul", "김하늘", gy_id="GY-000001")]
    membership = [
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id="LED-haneul",
            frame_code="EXAMPLE-RESIDENCY",
            source_url="https://example.org/residency/alumni",
            collected_at="2026-01-15",
        )
    ]
    activities = [
        _activity("LED-haneul", activity_id="act-roster"),
        _activity(
            "LED-haneul",
            activity_id="act-edu",
            title="서울예시대학교 미술학 학사",
            year="2014",
            publishable="no",
            origin="cv:CV-DEMO",
            source_url="https://cv.example.org/haneul",
            source_type="SELF_SUBMITTED",
            reviewer_note="cv_section=education",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-grant",
            title="예시 장학금",
            year="2021",
            publishable="no",
            origin="cv:CV-DEMO",
            source_url="https://cv.example.org/haneul",
            reviewer_note="cv_section=education",
        ),
    ]
    site = _publish(tmp_path, artists, activities, membership)
    sections = [row["title"] for row in site["background.json"]]
    assert sections == ["서울예시대학교 미술학 학사"]
    assert all(row["title"] != "예시 장학금" for row in site["activities.json"])


def test_private_kinds_stay_off_the_activity_list(tmp_path: Path):
    """Education, teaching, employment, and service are not practice rows.

    A roster teaching post moves to the background block. A numbered session
    stays on the activity list even when the stored channel says background:
    that is the roster_session guard.
    """
    artists = [_artist("LED-haneul", "김하늘", gy_id="GY-000001")]
    membership = [
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id="LED-haneul",
            frame_code="EXAMPLE-RESIDENCY",
            source_url="https://example.org/residency/alumni",
            collected_at="2026-01-15",
        )
    ]
    activities = [
        _activity("LED-haneul", activity_id="act-show", title="Open Studio", activity_type="group_exhibition"),
        *[
            _activity(
                "LED-haneul",
                activity_id=f"act-cv-lect-{i}",
                title=f"Post {i}",
                year=str(2010 + i),
                role="Lecturer",
                publishable="no",
                origin="cv:CV-DEMO",
                source_url="https://cv.example.org/haneul",
                reviewer_note="cv_section=teaching",
            )
            for i in range(10)
        ],
        _activity(
            "LED-haneul",
            activity_id="act-edu",
            title="Example College BFA",
            year="2014",
            publishable="no",
            origin="cv:CV-DEMO",
            source_url="https://cv.example.org/haneul",
            reviewer_note="cv_section=education",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-teach",
            title="Example College seminar",
            year="2016",
            publishable="no",
            origin="cv:CV-DEMO",
            source_url="https://cv.example.org/haneul",
            reviewer_note="cv_section=teaching",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-job",
            title="Example Studio staff",
            year="2017",
            publishable="no",
            origin="cv:CV-DEMO",
            source_url="https://cv.example.org/haneul",
            reviewer_note="cv_section=employment",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-service",
            title="Example board",
            year="2018",
            publishable="no",
            origin="cv:CV-DEMO",
            source_url="https://cv.example.org/haneul",
            reviewer_note="cv_section=service",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-edu-public",
            title="Example College MFA",
            year="2015",
            publishable="yes",
            origin="cv:CV-DEMO",
            source_url="https://cv.example.org/haneul",
            reviewer_note="cv_section=education",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-job-public",
            title="Example Museum post",
            year="2018",
            publishable="yes",
            origin="cv:CV-DEMO",
            source_url="https://cv.example.org/haneul",
            reviewer_note="cv_section=employment",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-teach-public",
            title="Example adjunct year",
            year="2019",
            publishable="yes",
            origin="cv:CV-DEMO",
            source_url="https://cv.example.org/haneul",
            reviewer_note="cv_section=teaching",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-service-public",
            title="Example committee",
            year="2020",
            publishable="yes",
            origin="cv:CV-DEMO",
            source_url="https://cv.example.org/haneul",
            reviewer_note="cv_section=service",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-mentor",
            title="Example Programme 2024",
            year="2024",
            role="Lecturer",
            origin="EXAMPLE-RESIDENCY",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-session",
            title="Example Programme 3회차",
            year="2024",
            role="Lecturer",
            origin="EXAMPLE-RESIDENCY",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-session-off",
            title="Example Programme 4회차",
            year="2024",
            role="Lecturer",
            publishable="no",
            origin="EXAMPLE-RESIDENCY",
            reviewer_note="예정",
        ),
        _activity(
            "LED-haneul",
            activity_id="act-consultant",
            title="Example support",
            year="2022",
            role="컨설턴트 (창작)",
            origin="EXAMPLE-RESIDENCY",
        ),
    ]
    assigned = {row["activity_id"]: kind for row, kind in zip(activities, classify(activities), strict=True)}
    assert assigned["act-mentor"].channel == "background"
    assert assigned["act-session"].reason == "roster_session"
    assert assigned["act-session"].channel == "activity"
    # The snapshot must keep the session off background even if the stored channel is wrong.
    assigned["act-session"] = ActivityKind("talk_workshop", "roster_session", "background")
    cfg = load(_config(tmp_path))
    ledger = Ledger.open(cfg)
    ledger.write("artists", artists, task="test")
    ledger.write("activities", activities, task="test")
    ledger.write("frame_membership", membership, task="test")
    cfg.processed.mkdir(parents=True, exist_ok=True)
    write_csv(
        path=cfg.processed / "activities.csv",
        fields=["activity_id", "activity_kind", "activity_channel", "rules"],
        rows=[
            {
                "activity_id": activity_id,
                "activity_kind": kind.kind,
                "activity_channel": kind.channel,
                "rules": f"K1|{kind.reason}",
            }
            for activity_id, kind in assigned.items()
        ],
    )
    publish(cfg, now=NOW)
    site = {path.name: json.loads(path.read_text(encoding="utf-8")) for path in sorted(cfg.site.glob("*.json"))}
    listed = {row["title"] for row in site["activities.json"]}
    background = {row["title"]: row["section"] for row in site["background.json"]}
    assert listed == {"Open Studio", "Example Programme 3회차", "Example support"}
    for title in (
        "Example College BFA",
        "Example College seminar",
        "Example Studio staff",
        "Example board",
        "Example College MFA",
        "Example Museum post",
        "Example adjunct year",
        "Example committee",
        "Example Programme 2024",
        "Example Programme 4회차",
    ):
        assert title not in listed
    assert background["Example Programme 2024"] == "teaching"
    assert background["Example College BFA"] == "education"
    assert background["Example College seminar"] == "teaching"
    assert background["Example Studio staff"] == "employment"
    assert background["Example College MFA"] == "education"
    assert background["Example Museum post"] == "employment"
    assert background["Example adjunct year"] == "teaching"
    for title in (
        "Example board",
        "Example committee",
        "Example Programme 3회차",
        "Example Programme 4회차",
        "Example support",
        "Open Studio",
    ):
        assert title not in background


def test_year_flag_and_duplicate_link(tmp_path: Path):
    artists = [_artist("LED-haneul", "김하늘", gy_id="GY-000001")]
    membership = [
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id="LED-haneul",
            frame_code="EXAMPLE-RESIDENCY",
            source_url="https://example.org/residency/alumni",
            collected_at="2026-01-15",
        )
    ]
    activities = [_activity("LED-haneul", activity_id="act-h", title="Art After 1945", year="1945")]
    links = [
        empty_row(LINKS_FIELDS, link_id="L1", ledger_id="LED-haneul", url="https://haneul.example.org", label="site", link_type="website"),
        empty_row(LINKS_FIELDS, link_id="L2", ledger_id="LED-haneul", url="https://haneul.example.org", label="again", link_type="website"),
    ]
    cfg = load(_config(tmp_path))
    processed = cfg.processed
    processed.mkdir(parents=True)
    (processed / "activities.csv").write_text(
        "activity_id,ledger_id,flags\nact-h,LED-haneul,year_from_title|year_range\n",
        encoding="utf-8",
    )
    site = _publish(tmp_path, artists, activities, membership, links=links)
    assert site["activities.json"][0]["flags"] == ["year_from_title"]
    assert len(site["links.json"]) == 1
    assert site["links.json"][0]["url"] == "https://haneul.example.org"


def test_roster_member_without_a_source_is_refused(tmp_path: Path):
    # A membership code that is not in the registry does not inherit the frame URL.
    artists = [_artist("LED-haneul", "김하늘", gy_id="GY-000001", source_url="")]
    membership = [
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id="LED-haneul",
            frame_code="NOT-A-FRAME",
            source_url="",
            collected_at="2026-01-15",
        )
    ]
    with pytest.raises(SystemExit, match="not published"):
        _publish(tmp_path, artists, membership=membership)


def test_coverage_is_unknown_without_a_declared_roster_size(tmp_path: Path):
    """F4: ``roster_count`` alone is not an independent size, so coverage is null, not 100%."""
    frames = FRAMES.replace(
        "    roster_size_declared: 4\n    roster_size_source: https://example.org/residency/alumni\n", ""
    )
    artists = [_artist("LED-haneul", "김하늘"), _artist("LED-seoyeon", "박서연")]
    membership = [_member("LED-haneul", "EXAMPLE-RESIDENCY"), _member("LED-seoyeon", "EXAMPLE-RESIDENCY")]
    site = _publish(tmp_path, artists, [], membership, frames=frames)
    frame = site["frames.json"][0]
    assert frame["included_count"] == 2
    assert frame["roster_count"] == 4
    assert frame["roster_size_declared"] is None
    assert frame["coverage_pct"] is None
    assert site["coverage.json"]["frames"][0]["coverage_pct"] is None


def test_declared_roster_size_smaller_than_the_rows_reads_100(tmp_path: Path):
    """A declared size below the rows on file does not push coverage over 100%."""
    frames = FRAMES.replace("roster_size_declared: 4", "roster_size_declared: 1")
    artists = [_artist("LED-haneul", "김하늘"), _artist("LED-seoyeon", "박서연")]
    membership = [_member("LED-haneul", "EXAMPLE-RESIDENCY"), _member("LED-seoyeon", "EXAMPLE-RESIDENCY")]
    site = _publish(tmp_path, artists, [], membership, frames=frames)
    frame = site["frames.json"][0]
    assert frame["roster_size_declared"] == 1
    assert frame["roster_size_source"] == "https://example.org/residency/alumni"
    assert frame["coverage_pct"] == 100.0


def test_edition_with_a_declared_size_gets_its_own_coverage(tmp_path: Path):
    """F4 per edition: only the edition that states its size gets a coverage; the others carry no key."""
    frames = FRAMES.replace(
        '    years_covered: "2019"\n',
        '    years_covered: "2019-2020"\n'
        "    roster_size_declared_by_edition:\n"
        "      '2020':\n"
        "        size: 4\n"
        "        source: https://example.org/residency/2020\n",
    )
    artists = [_artist("LED-haneul", "김하늘"), _artist("LED-seoyeon", "박서연")]
    membership = [
        _member("LED-haneul", "EXAMPLE-RESIDENCY-2019"),
        _member("LED-haneul", "EXAMPLE-RESIDENCY-2020"),
        _member("LED-seoyeon", "EXAMPLE-RESIDENCY-2020"),
    ]
    site = _publish(tmp_path, artists, [], membership, frames=frames)
    frame = site["frames.json"][0]
    by_edition = {entry["edition"]: entry for entry in frame["editions"]}
    assert by_edition["2020"]["roster_count"] == 2
    assert by_edition["2020"]["roster_size_declared"] == 4
    assert by_edition["2020"]["roster_size_source"] == "https://example.org/residency/2020"
    assert by_edition["2020"]["coverage_pct"] == 50.0
    assert "coverage_pct" not in by_edition["2019"]
    # Edition sizes are not summed into the frame: the frame-level size is still the frame's own.
    assert frame["roster_size_declared"] == 4
    assert frame["coverage_pct"] == 50.0


def test_rows_without_a_collection_date_are_not_published(tmp_path: Path):
    # No date is filled in at publish time: an activity without collected_at is left out.
    artists = [_artist("LED-haneul", "김하늘", gy_id="GY-000001")]
    activities = [
        _activity("LED-haneul", activity_id="act-dated", title="Dated"),
        _activity("LED-haneul", activity_id="act-undated", title="Undated", collected_at=""),
    ]
    site = _publish(tmp_path, artists, activities, [_member("LED-haneul", "EXAMPLE-RESIDENCY")])
    assert [row["title"] for row in site["activities.json"]] == ["Dated"]


def test_roster_member_without_a_collection_date_is_refused(tmp_path: Path):
    artists = [_artist("LED-haneul", "김하늘", gy_id="GY-000001", collected_at="")]
    membership = [
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id="LED-haneul",
            frame_code="EXAMPLE-RESIDENCY",
            source_url="https://example.org/residency/alumni",
            collected_at="2026-01-15",
        )
    ]
    with pytest.raises(SystemExit, match="not published"):
        _publish(tmp_path, artists, membership=membership)


def test_missing_gy_id_is_issued_in_name_order_and_kept(tmp_path: Path):
    artists = [
        _artist("LED-park", "박서연"),
        _artist("LED-haneul", "김하늘"),
    ]
    membership = [
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id=lid,
            frame_code="EXAMPLE-RESIDENCY",
            source_url="https://example.org/residency/alumni",
            collected_at="2026-01-15",
        )
        for lid in ("LED-park", "LED-haneul")
    ]
    site = _publish(tmp_path, artists, membership=membership)
    by_name = {row["name_ko"]: row["id"] for row in site["artists.json"]}
    assert by_name == {"김하늘": "GY-000001", "박서연": "GY-000002"}
    stored = {row["name_ko"]: row["gy_id"] for row in Ledger.open(load(_config(tmp_path))).read("artists")}
    assert stored == by_name


def test_default_citation_author_is_the_production_string(tmp_path: Path):
    from giye.config import ConfigError
    from giye.publish import publish

    path = tmp_path / "giye.toml"
    path.write_text('[archive]\nname = "Field"\n', encoding="utf-8")
    cfg = load(path)
    assert cfg.citation_author == "기예 Giye"
    assert cfg.site_url == ""
    assert cfg.dataset_version == "0.2"
    with pytest.raises(ConfigError, match=r"\[publish\] site_url is required"):
        publish(cfg)
    demo = load(ROOT / "examples" / "demo" / "giye.toml")
    assert demo.site_url == "https://example.org"
    assert demo.citation_author == "Example Archive"


def _decision_frame(code: str, decision: str) -> str:
    return f"""
  - code: {code}
    name_en: {code}
    source_url: https://example.org/{code.lower()}
    roster_count: 4
    eligibility:
      decision: {decision}
      f1_purpose: States the field.
      f2_cohort: A jury selects a cohort.
      f3_territory: Held in the configured territory.
      f4_roster: A public page lists the participants.
      f5_period: Two editions.
      note: Recorded as {decision}.
"""


def _member(ledger_id: str, frame_code: str) -> dict[str, str]:
    return empty_row(
        MEMBERSHIP_FIELDS,
        ledger_id=ledger_id,
        frame_code=frame_code,
        source_url=f"https://example.org/{frame_code.lower()}",
        collected_at="2026-01-15",
    )


def test_only_included_and_adjacent_memberships_are_published(tmp_path: Path):
    """Excluded, planned, and no_public_roster stay on the coverage files and not on a person."""
    frames = (
        "version: 1\nframes:"
        + _decision_frame("INC", "included")
        + _decision_frame("ADJ", "adjacent")
        + _decision_frame("EXC", "excluded")
        + _decision_frame("PLAN", "planned")
        + _decision_frame("NOROSTER", "no_public_roster")
    )
    artists = [
        _artist("LED-kept", "김하늘"),
        _artist("LED-both", "정다운"),
        _artist("LED-near", "한별"),
        _artist("LED-out", "박서연"),
    ]
    membership = [
        _member("LED-kept", "INC"),
        _member("LED-both", "INC"),
        _member("LED-both", "EXC-2019"),
        _member("LED-near", "ADJ"),
        _member("LED-out", "EXC"),
        _member("LED-out", "PLAN"),
        _member("LED-out", "NOROSTER"),
    ]
    activities = [
        _activity("LED-out", activity_id="act-out", title="제외된 명단", origin="EXC"),
        _activity("LED-kept", activity_id="act-kept", title="채택된 명단", origin="INC"),
    ]
    site = _publish(tmp_path, artists, activities, membership, frames=frames)
    published = {row["name_ko"]: row for row in site["artists.json"]}
    assert list(published) == ["김하늘", "정다운", "한별"]
    assert published["김하늘"]["frame_codes"] == ["INC"]
    assert published["정다운"]["frame_codes"] == ["INC"]
    assert "EXC" not in json.dumps(published["정다운"]["frame_editions"])
    assert published["한별"]["frame_codes"] == ["ADJ"]
    assert published["한별"]["frame_editions"][0]["frame"] == "ADJ"
    dumped = json.dumps(site["artists.json"], ensure_ascii=False)
    assert "박서연" not in dumped
    assert [row["title"] for row in site["activities.json"]] == ["채택된 명단"]
    decisions = {row["code"]: row["eligibility"]["decision"] for row in site["frames.json"]}
    assert decisions == {
        "INC": "included",
        "ADJ": "adjacent",
        "EXC": "excluded",
        "PLAN": "planned",
        "NOROSTER": "no_public_roster",
    }
    by_code = {row["code"]: row for row in site["frames.json"]}
    assert by_code["EXC"]["published_count"] == 0
    assert by_code["EXC"]["included_count"] == 0
    assert by_code["ADJ"]["published_count"] == 1
    assert by_code["ADJ"]["eligibility"]["decision"] == "adjacent"
    coverage_codes = [row["code"] for row in site["coverage.json"]["frames"]]
    assert coverage_codes == ["INC", "ADJ", "EXC", "PLAN", "NOROSTER"]
    assert "박서연" not in json.dumps(site["coverage.json"], ensure_ascii=False)


def test_p6_counts_the_same_people_publish_publishes(tmp_path: Path):
    """One definition of a published person: P6 record depth and the site agree.

    One person's only programme is excluded, one has ``cv_link_ok=yes`` but no
    admitted roster, another has ``cv_link_ok=yes`` but no collection date. None
    is published (a CV link does not admit a person), and P6 does not count them.
    """
    from giye.ledger.io import read_csv
    from giye.normalize.service import normalize

    frames = "version: 1\nframes:" + _decision_frame("INC", "included") + _decision_frame("EXC", "excluded")
    artists = [
        _artist("LED-kept", "김하늘"),
        _artist("LED-near", "한별", cv_link_ok="yes"),
        _artist("LED-out", "박서연"),
        _artist("LED-undated", "정다운", cv_link_ok="yes", collected_at=""),
    ]
    membership = [_member("LED-kept", "INC"), _member("LED-out", "EXC")]
    site = _publish(tmp_path, artists, [], membership, frames=frames)
    published = {row["external_ids"]["ledger_id"] for row in site["artists.json"]}
    assert published == {"LED-kept"}
    result = normalize(load(tmp_path / "giye.toml"))
    attrs = read_csv(result.processed / "artist_attributes.csv")
    depth = {row["ledger_id"] for row in attrs if row["field"] == "record_depth"}
    assert depth == published


def test_team_records_are_published_as_collective(tmp_path: Path):
    """A row the T1 team test marks is ``collective`` on the site, not ``individual``."""
    artists = [
        _artist("LED-team", "노을 스튜디오", reviewer_note="members=김하늘|박서연"),
        _artist("LED-person", "김하늘"),
    ]
    membership = [_member("LED-team", "EXAMPLE-RESIDENCY"), _member("LED-person", "EXAMPLE-RESIDENCY")]
    site = _publish(tmp_path, artists, [], membership)
    kinds = {row["name_ko"]: row["type"] for row in site["artists.json"]}
    assert kinds == {"노을 스튜디오": "collective", "김하늘": "individual"}


def test_team_and_members_are_linked_both_ways(tmp_path: Path):
    """A team lists its credited members' ids and each member lists the team's id.

    Two of the markers ``expand_teams`` writes are used: the ``팀 구성원`` note on
    a record it created, and a ``team:<id>`` membership on an existing person. A
    person with the same name and no marker is not linked.
    """
    artists = [
        _artist("LED-team", "노을 스튜디오", reviewer_note="members=김하늘|박서연", gy_id="GY-000001"),
        _artist("LED-a", "김하늘", reviewer_note="팀 구성원: 노을 스튜디오 (LED-team)", gy_id="GY-000002"),
        _artist("LED-b", "박서연", gy_id="GY-000003"),
        _artist("LED-c", "김하늘", gy_id="GY-000004"),
    ]
    membership = [_member(lid, "EXAMPLE-RESIDENCY") for lid in ("LED-team", "LED-a", "LED-c")]
    membership.append({**_member("LED-b", "EXAMPLE-RESIDENCY"), "attach_rule": "team:LED-team"})
    site = _publish(tmp_path, artists, [], membership)
    by_id = {row["id"]: row for row in site["artists.json"]}
    assert by_id["GY-000001"]["members"] == ["GY-000002", "GY-000003"]
    assert by_id["GY-000001"]["member_of"] == []
    assert by_id["GY-000002"]["member_of"] == ["GY-000001"]
    assert by_id["GY-000003"]["member_of"] == ["GY-000001"]
    assert by_id["GY-000004"]["member_of"] == [] and by_id["GY-000004"]["members"] == []


def test_background_drops_ungrounded_and_suppressed_lines(tmp_path: Path):
    """A background row's ``publishable`` is a section marker, so grounding and
    a curator use note keys: ``ungrounded=`` and ``suppressed=`` keep it off."""
    from giye.extract.grounding import GroundingStats, mark

    artists = [_artist("LED-haneul", "김하늘", gy_id="GY-000001")]
    membership = [
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id="LED-haneul",
            frame_code="EXAMPLE-RESIDENCY",
            source_url="https://example.org/residency/alumni",
            collected_at="2026-01-15",
        )
    ]

    def edu(activity_id: str, title: str, note: str = "cv_section=education") -> dict:
        return _activity(
            "LED-haneul",
            activity_id=activity_id,
            title=title,
            year="2014",
            publishable="no",
            origin="cv:CV-DEMO",
            source_url="https://cv.example.org/haneul",
            reviewer_note=note,
        )

    ungrounded = edu("act-invented", "예시 대학원 석사")
    mark(ungrounded, ["venue"], GroundingStats())
    activities = [
        _activity("LED-haneul", activity_id="act-roster"),
        edu("act-edu", "서울예시대학교 미술학 학사"),
        ungrounded,
        edu("act-corrected", "예시 아카데미 수료", "cv_section=education; suppressed=correction request 2026-01-20"),
    ]
    site = _publish(tmp_path, artists, activities, membership)
    assert [row["title"] for row in site["background.json"]] == ["서울예시대학교 미술학 학사"]


def test_version_history_is_appended_and_citations_name_the_snapshot(tmp_path: Path):
    """A rebuild with the same content keeps the version row; new content appends one.

    Citations name the version and the date its content was first published,
    so two different snapshots of one version string are told apart, and a
    rebuild of the same content does not change the citation.
    """
    from datetime import timedelta

    artists = [_artist("LED-haneul", "김하늘", gy_id="GY-000001")]
    membership = [
        empty_row(
            MEMBERSHIP_FIELDS,
            ledger_id="LED-haneul",
            frame_code="EXAMPLE-RESIDENCY",
            source_url="https://example.org/residency/alumni",
            collected_at="2026-01-15",
        )
    ]
    site = _publish(tmp_path, artists, [_activity("LED-haneul", activity_id="act-roster")], membership)
    first = site["dataset_versions.json"]
    assert len(first) == 1 and first[0]["released_at"] == "2026-01-15" and first[0]["content_digest"]
    cite = site["citations.json"]
    assert cite["dataset"]["released_at"] == "2026-01-15"
    assert cite["dataset"]["author"]
    assert "Dataset v0.2 of 2026-01-15" in cite["artists"][0]["apa"]
    assert "v1.0" not in json.dumps(cite)

    cfg = load(_config(tmp_path, frames=FRAMES))
    later = NOW + timedelta(days=7)
    publish(cfg, now=later)
    same = json.loads((cfg.site / "dataset_versions.json").read_text(encoding="utf-8"))
    assert same == first
    again = json.loads((cfg.site / "citations.json").read_text(encoding="utf-8"))
    assert again["artists"][0]["year"] == 2026
    assert "Dataset v0.2 of 2026-01-15" in again["artists"][0]["apa"]

    ledger = Ledger.open(cfg)
    rows = ledger.read("activities")
    rows.append(_activity("LED-haneul", activity_id="act-new", title="〈새 기록〉", year="2025"))
    ledger.write("activities", rows, task="test")
    publish(cfg, now=later)
    history = json.loads((cfg.site / "dataset_versions.json").read_text(encoding="utf-8"))
    assert history[0] == first[0]
    assert len(history) == 2
    assert history[1]["released_at"] == later.date().isoformat()
    assert history[1]["id"] != history[0]["id"]
    cite = json.loads((cfg.site / "citations.json").read_text(encoding="utf-8"))
    assert f"Dataset v0.2 of {later.date().isoformat()}" in cite["artists"][0]["apa"]


def test_version_history_keeps_one_row_per_version_and_day(tmp_path: Path):
    """Rule V-DAY: a citation names version and date, so each pair has one row.

    New content on the day already published replaces that day's row, and a
    history written before the rule is folded to the last row of each day.
    """
    from giye.publish.snapshot import _version_history

    path = tmp_path / "dataset_versions.json"
    rows = [
        {"id": "a", "version": "0.2", "released_at": "2026-01-15", "content_digest": "d1", "artist_count": 3},
        {"id": "b", "version": "0.2", "released_at": "2026-01-15", "content_digest": "d2", "artist_count": 2},
        {"id": "c", "version": "0.2", "released_at": "2026-01-16", "content_digest": "d3", "artist_count": 2},
    ]
    path.write_text(json.dumps(rows), encoding="utf-8")

    history, current = _version_history(path, "0.2", "d3", "2026-01-17", "stamp", 1, 2)
    assert [row["id"] for row in history] == ["b", "c"]
    assert current["id"] == "c"

    history, current = _version_history(path, "0.2", "d4", "2026-01-16", "stamp", 1, 4)
    assert [row["id"] for row in history[:-1]] == ["b"]
    assert current["content_digest"] == "d4" and current["released_at"] == "2026-01-16"
    assert history[-1] is current

    history, current = _version_history(path, "0.3", "d4", "2026-01-16", "stamp", 1, 4)
    assert [row["content_digest"] for row in history] == ["d2", "d3", "d4"]
    assert current["version"] == "0.3"
