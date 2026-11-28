"""Read pinned OpenFootball results for offline, date-based research."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields
from datetime import date, time
from hashlib import sha1, sha256
from pathlib import Path

from pl_intel.normalize import canonical_fixture_id, validate_fixture_pairings
from pl_intel.validate import require_canonical_id

_REVISION = "9ee7a0c351805c99cc334478a9bf04b7d0432fec"
_LICENSE = f"https://github.com/openfootball/england/blob/{_REVISION}/LICENSE.md"
_MAX_BYTES = 512 * 1024
_SEASONS = tuple(f"{year}-{(year + 1) % 100:02}" for year in range(2021, 2026))
_DAY = re.compile(
    r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) ([A-Z][a-z]{2}) +([0-9]{1,2})(?: +([0-9]{4}))?"
)
_MONTHS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]
_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_SCORE = r"([0-9]{1,3})-([0-9]{1,3})(?:\s+\([0-9]{1,3}-[0-9]{1,3}\))?"
_ANNOTATION = re.compile(r"[\w\s.,;:'’+()\-–/]+")
_CLOCK = re.compile(r"([0-9]{2}):([0-9]{2})\s+")


@dataclass(frozen=True)
class ResearchMatch:
    fixture_id: str
    home_id: str
    away_id: str
    archive_date: date
    archive_clock: time | None
    home_goals: int
    away_goals: int
    source_line: int


@dataclass(frozen=True)
class ImportedSeason:
    season_id: str
    matches: tuple[ResearchMatch, ...]
    revision: str
    path: str
    sha256: str
    git_blob: str
    license_url: str
    holdout: bool


@dataclass(frozen=True)
class ClubTotals:
    played: int
    wins: int
    draws: int
    losses: int
    goals_for: int
    goals_against: int

    @property
    def goal_difference(self) -> int:
        return self.goals_for - self.goals_against

    @property
    def earned_points(self) -> int:
        return 3 * self.wins + self.draws


@dataclass(frozen=True)
class ReviewedClubTotals:
    totals: ClubTotals
    goal_difference: int
    official_points: int
    adjustment: int | None
    adjustment_reference: str | None


@dataclass(frozen=True)
class ReviewedSeasonEvidence:
    """Caller-reviewed evidence. References alone do not authenticate a source."""

    season_id: str
    table_reference: str
    reviewed_on: date
    clubs: Mapping[str, ReviewedClubTotals]


@dataclass(frozen=True)
class Reconciliation:
    status: str
    issues: tuple[str, ...]


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate manifest key: {key}")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise ValueError(f"Unexpected manifest constant: {value}")


def _manifest() -> dict:
    path = Path(__file__).with_name("openfootball_england_manifest.json")
    with path.open("rb") as source:
        raw = source.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError("Research manifest exceeds size limit")
    data = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_unique_object,
        parse_constant=_invalid_constant,
    )
    if (
        not isinstance(data, dict)
        or set(data) != {"revision", "license", "license_url", "seasons"}
        or data["revision"] != _REVISION
        or data["license"] != "CC0-1.0"
        or data["license_url"] != _LICENSE
        or not isinstance(data["seasons"], dict)
        or set(data["seasons"]) != set(_SEASONS)
    ):
        raise ValueError("Unexpected research manifest provenance")
    shared_aliases: dict[str, str] = {}
    for season, spec in data["seasons"].items():
        if not isinstance(spec, dict) or set(spec) != {
            "path",
            "sha256",
            "git_blob",
            "holdout",
            "aliases",
        }:
            raise ValueError(f"{season}: invalid manifest fields")
        aliases = spec["aliases"]
        if (
            spec["path"] != f"{season}/1-premierleague.txt"
            or not isinstance(spec["sha256"], str)
            or not re.fullmatch(r"[a-f0-9]{64}", spec["sha256"])
            or not isinstance(spec["git_blob"], str)
            or not re.fullmatch(r"[a-f0-9]{40}", spec["git_blob"])
            or spec["holdout"] is not (season == "2025-26")
            or not isinstance(aliases, dict)
            or len(aliases) != 20
            or any(
                not alias or alias != alias.strip() or not isinstance(club, str)
                for alias, club in aliases.items()
            )
            or len(set(aliases.values())) != 20
        ):
            raise ValueError(f"{season}: invalid manifest or club mapping")
        for alias, club in aliases.items():
            require_canonical_id(club)
            if shared_aliases.setdefault(alias, club) != club:
                raise ValueError(f"{season}: inconsistent alias across seasons")
    return data["seasons"]


def _archive_date(match: re.Match[str], start: int) -> date:
    weekday, month, day, year = match.groups()
    number = _MONTHS.index(month) + 1
    expected_year = start + (number < 8)
    if year is not None and int(year) != expected_year:
        raise ValueError("Date is outside the archive season")
    result = date(expected_year, number, int(day))
    if result.weekday() != _WEEKDAYS.index(weekday):
        raise ValueError("Weekday does not match archive date")
    return result


def _parse(
    text: str, season: str, path: str, aliases: Mapping[str, str]
) -> tuple[ResearchMatch, ...]:
    current = season == "2025-26"
    header = f"= {'England | Premier League' if current else 'English Premier League'} {season.replace('-', '/')}"
    round_pattern = re.compile(
        r"▪ Regular Season - ([0-9]{1,2})" if current else r"▪ Matchday ([0-9]{1,2})"
    )
    separated = season == "2024-25"
    row_pattern = re.compile(
        rf"(.+?)\s+v\s+(.+?)\s+{_SCORE}" if separated else rf"(.+?)\s+{_SCORE}\s+(.+)"
    )
    rows = []
    pairs = set()
    day = None
    round_seen = False
    header_seen = False
    can_annotate = False
    annotation_depth = 0
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        try:
            if not header_seen:
                if not line:
                    continue
                if line != header:
                    raise ValueError("Unexpected season header")
                header_seen = True
                continue
            if current and (annotation_depth or line.startswith("(")):
                if (
                    not can_annotate
                    or len(raw) - len(raw.lstrip()) < 8
                    or not _ANNOTATION.fullmatch(line)
                ):
                    raise ValueError("Unexpected scorer annotation")
                if not re.search(r"[0-9]'", line):
                    raise ValueError("Scorer annotation has no minute")
                depth = annotation_depth
                for char in line:
                    depth += (char == "(") - (char == ")")
                    if depth < 0:
                        raise ValueError("Unbalanced scorer annotation")
                annotation_depth = depth
                can_annotate = depth > 0
                continue
            can_annotate = False
            if not line or line.startswith("#"):
                continue
            if heading := round_pattern.fullmatch(line):
                if not 1 <= int(heading[1]) <= 38:
                    raise ValueError("Invalid matchday")
                round_seen = True
                day = None
                continue
            date_field = (
                line[1:-1] if line.startswith("[") and line.endswith("]") else line
            )
            if dated := _DAY.fullmatch(date_field):
                if not round_seen:
                    raise ValueError("Archive date precedes matchday")
                day = _archive_date(dated, int(season[:4]))
                continue
            clock = None
            if timed := _CLOCK.match(line):
                clock = time(int(timed[1]), int(timed[2]))
                line = line[timed.end() :]
            score = row_pattern.fullmatch(line)
            if score is None or day is None:
                raise ValueError("Expected a dated fixture with a valid score")
            home, away, hg, ag = (
                score.groups()
                if separated
                else (score[1], score[4], score[2], score[3])
            )
            if home not in aliases or away not in aliases:
                raise ValueError("Unrecognized club alias or malformed score")
            pair = (aliases[home], aliases[away])
            if pair[0] == pair[1] or pair in pairs:
                raise ValueError("Self-match or duplicate directed pairing")
            pairs.add(pair)
            rows.append(
                ResearchMatch(
                    canonical_fixture_id(season, *pair),
                    *pair,
                    day,
                    clock,
                    int(hg),
                    int(ag),
                    number,
                )
            )
            can_annotate = True
        except ValueError as exc:
            raise ValueError(f"{path}:{number}: {exc}") from None
    if annotation_depth:
        raise ValueError(f"{path}:{number}: incomplete scorer annotation")
    try:
        validate_fixture_pairings(set(aliases.values()), pairs)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None
    return tuple(sorted(rows, key=lambda row: (row.archive_date, row.fixture_id)))


def import_season(season: str, raw: bytes) -> ImportedSeason:
    """Require the exact bytes identified by the packaged research manifest."""
    spec = _manifest().get(season)
    if spec is None:
        raise ValueError("Unsupported research season")
    path = spec["path"]
    if type(raw) is not bytes or not 0 < len(raw) <= _MAX_BYTES:
        raise ValueError(f"{path}: invalid archive size or input type")
    digest = sha256(raw).hexdigest()
    blob = sha1(f"blob {len(raw)}\0".encode("ascii") + raw).hexdigest()
    if digest != spec["sha256"] or blob != spec["git_blob"]:
        raise ValueError(f"{path}: archive digest or Git blob mismatch")
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        line = raw[: exc.start].count(b"\n") + 1
        raise ValueError(f"{path}:{line}: invalid UTF-8") from None
    return ImportedSeason(
        season,
        _parse(decoded, season, path, spec["aliases"]),
        _REVISION,
        path,
        digest,
        blob,
        _LICENSE,
        spec["holdout"],
    )


def club_totals(season: ImportedSeason) -> dict[str, ClubTotals]:
    totals: dict[str, list[int]] = {}
    for match in season.matches:
        for club, scored, conceded in (
            (match.home_id, match.home_goals, match.away_goals),
            (match.away_id, match.away_goals, match.home_goals),
        ):
            current = totals.setdefault(club, [0] * 6)
            for index, value in enumerate(
                (
                    1,
                    scored > conceded,
                    scored == conceded,
                    scored < conceded,
                    scored,
                    conceded,
                )
            ):
                current[index] += value
    return {club: ClubTotals(*totals[club]) for club in sorted(totals)}


def reconcile_season(
    season: ImportedSeason, evidence: ReviewedSeasonEvidence | None = None
) -> Reconciliation:
    """Compare aggregate totals and explicit final adjustments, without inferring either."""
    if evidence is None or evidence.season_id != season.season_id:
        return Reconciliation("BLOCKED", ("Missing season-specific official review",))
    if not evidence.table_reference.strip() or type(evidence.reviewed_on) is not date:
        return Reconciliation(
            "BLOCKED", ("Missing official table reference or review date",)
        )
    totals = club_totals(season)
    if evidence.clubs.keys() != totals.keys():
        return Reconciliation("BLOCKED", ("Official club set differs from archive",))
    issues = []
    for club, calculated in totals.items():
        official = evidence.clubs[club]
        if (
            any(
                type(getattr(official.totals, field.name)) is not int
                for field in fields(ClubTotals)
            )
            or official.totals != calculated
            or type(official.goal_difference) is not int
            or official.goal_difference != calculated.goal_difference
        ):
            issues.append(f"{club}: official totals differ")
        if (
            type(official.adjustment) is not int
            or not (official.adjustment_reference or "").strip()
        ):
            issues.append(f"{club}: final adjustment unverified")
        elif type(official.official_points) is not int or (
            calculated.earned_points + official.adjustment != official.official_points
        ):
            issues.append(f"{club}: adjusted points differ")
    return Reconciliation("BLOCKED" if issues else "RECONCILED", tuple(issues))
