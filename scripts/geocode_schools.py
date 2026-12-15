#!/usr/bin/env python3
"""Geocode school addresses to latitude/longitude using Nominatim (OpenStreetMap).

This script is meant to be run occasionally — only when new schools appear or
addresses change. Geocoding is slow (Nominatim rate-limits to ~1 request/second)
and the result is stable, so it is cached in a CSV that the notebook reads.

Workflow
--------
1. Reads the schools and their addresses from docs/data/schools-base.json
   (which the analysis notebook produces).
2. Reads the existing cache data/school_coords.csv (if present).
3. For each school:
   - if the RSPO already exists in the cache AND its address is unchanged,
     the cached coordinates are kept (and stay in their original CSV position);
   - otherwise (new RSPO, or changed address) the address is geocoded and
     either updated in place (changed address) or appended at the end (new RSPO).
4. Writes the updated cache back to data/school_coords.csv.

CSV columns: rspo, miejscowosc, ulica_nr, latitude, longitude, dzielnica

Warsaw districts
----------------
OKE gives no district, and Warsaw is 377 schools under one name. The district
is a property of the position, so it is read from Nominatim for the school's
coordinates and stored next to them (`dzielnica`; empty outside Warsaw). A
school geocoded from now on gets it in the same run; for positions already in
the cache:

    uv run python scripts/geocode_schools.py --fill-districts

Every result must lie in the school's own gmina and powiat
---------------------------------------------------------
Village names repeat across the voivodeship (there are several Michałówkas), so
"street + village + Mazowieckie" is ambiguous. The queries therefore name the
powiat, and a result is accepted only if Nominatim's address details place it in
the school's gmina and powiat. A school with no acceptable result gets empty
coordinates and stays off the map — a wrong place is worse than none.

Positions already in the cache can be checked the same way:

    uv run python scripts/geocode_schools.py --audit
        reverse-geocodes every cached position (about 1 per second) and writes
        data/school_coords_audit.csv; changes nothing else.
    uv run python scripts/geocode_schools.py --regeocode-audited
        geocodes again the schools that the audit found outside their gmina or
        powiat, with the checks above.

Usage
-----
Nominatim requires a contact (email or URL) in the User-Agent. Supply your own
via the NOMINATIM_CONTACT env var (or the --contact flag); it is never stored in
this repo. The script exits with an error if no contact is set.

    NOMINATIM_CONTACT=you@example.com uv run python scripts/geocode_schools.py
    NOMINATIM_CONTACT=you@example.com uv run python scripts/geocode_schools.py --limit 50  # only 50 new (testing)
    NOMINATIM_CONTACT=you@example.com uv run python scripts/geocode_schools.py --force      # re-geocode everything
    uv run python scripts/geocode_schools.py --contact you@example.com                      # contact via flag

Requirements: requests (already a project dependency via jupyter stack, or add it).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

# ── Paths (relative to project root; script lives in scripts/) ──────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCHOOLS_BASE_JSON = PROJECT_ROOT / 'docs' / 'data' / 'schools-base.json'
COORDS_CSV = PROJECT_ROOT / 'data' / 'school_coords.csv'
UNMAPPED_CSV = PROJECT_ROOT / 'data' / 'school_coords_unmapped.csv'
AUDIT_CSV = PROJECT_ROOT / 'data' / 'school_coords_audit.csv'

# Threshold for "suspicious shared-coordinate group". With the new strategy
# we expect no shared coords at all — except for genuine cases (a school
# complex at one address). 3+ at the same point is unlikely to be that and
# should be eyeballed.
SHARED_COORD_WARN_THRESHOLD = 3

NOMINATIM_URL = 'https://nominatim.openstreetmap.org/search'
NOMINATIM_REVERSE_URL = 'https://nominatim.openstreetmap.org/reverse'
# Results asked for per query: the first one is not always in the right gmina,
# so a few are inspected and the first that passes the checks is taken.
RESULTS_PER_QUERY = 5
REQUEST_DELAY_SECONDS = 1.1  # Nominatim usage policy: max 1 request/second

# Mazowieckie voivodeship bounding box (lon_min, lat_min, lon_max, lat_max).
# Source: rough envelope around the official borders.
MAZ_LON_MIN, MAZ_LAT_MIN = 19.2, 51.0
MAZ_LON_MAX, MAZ_LAT_MAX = 23.2, 53.6
# Nominatim viewbox format: "left,top,right,bottom" (west_lon,north_lat,east_lon,south_lat).
MAZ_VIEWBOX = f'{MAZ_LON_MIN},{MAZ_LAT_MAX},{MAZ_LON_MAX},{MAZ_LAT_MIN}'

# Street prefixes the OKE data tacks on (e.g. "ul. Marszałkowska 1"). Nominatim
# fares better when we either drop them or also try a stripped form.
STREET_PREFIXES = ('ul.', 'Ul.', 'UL.', 'al.', 'Al.', 'AL.', 'pl.', 'Pl.', 'os.', 'Os.')

# Nominatim requires a User-Agent identifying the application AND a way to
# contact whoever runs it (stock HTTP-library User-Agents are blocked). The app
# id lives in source, but the contact must NOT be hardcoded — this repo is
# public. It is supplied at runtime via the NOMINATIM_CONTACT env var (or the
# --contact flag), and slotted into this template. See README "Geocoding".
CONTACT_ENV_VAR = 'NOMINATIM_CONTACT'
USER_AGENT_TEMPLATE = (
    'compare-primary-schools-mazowieckie/1.0 (school quality map; contact: {contact})'
)

CSV_COLUMNS = ['rspo', 'miejscowosc', 'ulica_nr', 'latitude', 'longitude', 'dzielnica']

# The only city in the data with districts, and its 18 official ones. A name
# from Nominatim is stored only if it is one of these.
CITY_WITH_DISTRICTS = 'Warszawa'
WARSAW_DISTRICTS = (
    'Bemowo',
    'Białołęka',
    'Bielany',
    'Mokotów',
    'Ochota',
    'Praga-Południe',
    'Praga-Północ',
    'Rembertów',
    'Śródmieście',
    'Targówek',
    'Ursus',
    'Ursynów',
    'Wawer',
    'Wesoła',
    'Wilanów',
    'Włochy',
    'Wola',
    'Żoliborz',
)
# Address entries in which Nominatim may name the district.
DISTRICT_ADDRESS_KEYS = ('suburb', 'city_district', 'borough')
AUDIT_COLUMNS = [
    'rspo',
    'miejscowosc',
    'ulica_nr',
    'gmina',
    'powiat',
    'latitude',
    'longitude',
    'found_place',
    'found_gmina',
    'found_powiat',
    'verdict',
    'problem',
]
AUDIT_MISMATCH = 'mismatch'


def normalize_address(miejscowosc: str | None, ulica_nr: str | None) -> str:
    """Build a normalized address key for comparison (lowercased, stripped).

    The key drops the street-type prefix, because `_strip_street_prefix` already
    drops it before the address is sent to Nominatim: "ul. Kopernika 5" and
    "Kopernika 5" produce the identical query, so treating them as different
    addresses would re-geocode a school for a result that cannot change. The 2026
    OKE file stopped writing the prefix for ~570 schools, which would otherwise
    invalidate their cached coordinates for nothing.
    """
    parts = [str(miejscowosc or '').strip(), _strip_street_prefix(str(ulica_nr or '').strip())]
    return '|'.join(p.lower() for p in parts)


def resolve_user_agent(cli_contact: str | None) -> str:
    """Build the Nominatim User-Agent from a runtime-supplied contact.

    Contact precedence: --contact flag, then the NOMINATIM_CONTACT env var.
    Exits with a clear message if neither is set, because Nominatim rejects
    requests that lack a valid contact.
    """
    contact = (cli_contact or os.environ.get(CONTACT_ENV_VAR) or '').strip()
    if not contact:
        sys.exit(
            f'ERROR: no Nominatim contact set. Nominatim requires a valid contact '
            f'(email or URL) and rejects requests without one.\n'
            f'  Pass it inline:   {CONTACT_ENV_VAR}=you@example.com uv run python scripts/geocode_schools.py\n'
            f'  Or via the flag:  uv run python scripts/geocode_schools.py --contact you@example.com\n'
            f'See the README "Geocoding" section for details.'
        )
    return USER_AGENT_TEMPLATE.format(contact=contact)


def _strip_street_prefix(street: str) -> str:
    """Drop the leading 'ul.'/'al.'/'pl.'/'os.' tag and collapse whitespace."""
    s = street.strip()
    for prefix in STREET_PREFIXES:
        if s.startswith(prefix):
            s = s[len(prefix) :].strip()
            break
    return s


def _in_mazowieckie(lat: float, lon: float) -> bool:
    return MAZ_LAT_MIN <= lat <= MAZ_LAT_MAX and MAZ_LON_MIN <= lon <= MAZ_LON_MAX


def _nominatim_get(url: str, params: dict, user_agent: str):
    """One Nominatim request; the parsed JSON, or None if the request failed.

    A failed request is reported and skipped rather than raised: one timeout
    should not end a run of hundreds of requests. Callers must tell "no answer"
    (None) from "an answer with no results".
    """
    request = Request(
        f'{url}?{urlencode(params)}',
        headers={'User-Agent': user_agent, 'Accept-Language': 'pl'},
    )
    try:
        with urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode('utf-8'))
    except Exception as exc:
        print(f'    request failed: {exc}', file=sys.stderr)
        return None
    finally:
        time.sleep(REQUEST_DELAY_SECONDS)


def normalize_name(name: str | None) -> str:
    """Lower-case, trimmed, single-spaced — for comparing place names."""
    return ' '.join(str(name or '').casefold().split())


def found_administrative_unit(address: dict) -> tuple[str, str]:
    """(gmina, powiat) of a Nominatim address, as plain names.

    Nominatim writes 'gmina Garwolin' / 'powiat garwoliński'. A town that is a
    gmina of its own has no 'municipality' entry — its name is the gmina. A city
    with powiat rights has no 'county' entry — its name is the powiat too, which
    is also how OKE writes it.
    """
    urban_name = normalize_name(address.get('city') or address.get('town'))
    municipality = normalize_name(address.get('municipality'))
    county = normalize_name(address.get('county'))
    found_gmina = municipality.removeprefix('gmina ') if municipality else urban_name
    found_powiat = county.removeprefix('powiat ') if county else urban_name
    return found_gmina, found_powiat


# Address entries that name the place itself (village, part of a town, …).
PLACE_ADDRESS_KEYS = (
    'village',
    'hamlet',
    'town',
    'city',
    'suburb',
    'city_district',
    'isolated_dwelling',
    'neighbourhood',
    'quarter',
    'locality',
)


def administrative_problem(address: dict, miejscowosc: str, gmina: str, powiat: str) -> str:
    """'' if the address lies in the given gmina and powiat, else what differs.

    For a few gminas OpenStreetMap has no boundary that Nominatim reports (gmina
    Baranów, powiat grodziski, in 2026): the address then names the powiat and
    the village, but no gmina. In that case the powiat must match and the place
    must be the school's own village — the next best evidence.
    """
    found_gmina, found_powiat = found_administrative_unit(address)
    if found_powiat != normalize_name(powiat):
        return f'powiat: found "{found_powiat}", expected "{normalize_name(powiat)}"'
    if found_gmina:
        if found_gmina != normalize_name(gmina):
            return f'gmina: found "{found_gmina}", expected "{normalize_name(gmina)}"'
        return ''
    places = {normalize_name(address.get(key)) for key in PLACE_ADDRESS_KEYS} - {''}
    if normalize_name(miejscowosc) in places or f'gmina {normalize_name(gmina)}' in places:
        return ''
    return (
        f'gmina: not named in the address, and the place {sorted(places)} '
        f'is not "{normalize_name(miejscowosc)}"'
    )


def district_from_address(address: dict) -> str:
    """The Warsaw district named in a Nominatim address, or '' if it names none of the 18."""

    def comparable(name: str | None) -> str:
        return normalize_name(name).replace('-', ' ')

    official_names = {comparable(name): name for name in WARSAW_DISTRICTS}
    for key in DISTRICT_ADDRESS_KEYS:
        found = comparable(address.get(key))
        if found in official_names:
            return official_names[found]
    return ''


def lookup_district(latitude, longitude, user_agent: str) -> str | None:
    """District of a position in Warsaw.

    '' if Nominatim names none of the 18 districts there; None if the request
    failed (so that a later run can try again instead of recording "no district").
    """
    answer = _nominatim_get(
        NOMINATIM_REVERSE_URL,
        {
            'lat': latitude,
            'lon': longitude,
            'format': 'json',
            # Detailed enough for the district, coarse enough not to depend on
            # one building.
            'zoom': '14',
            'addressdetails': '1',
        },
        user_agent,
    )
    address = (answer or {}).get('address')
    return None if address is None else district_from_address(address)


def geocode_address(school: dict, user_agent: str) -> tuple[float, float] | None:
    """Geocode one school via Nominatim; accept only a result in its own gmina and powiat.

    Strategy (try in order; within each, take the first of a few results that
    lies inside Mazowieckie AND in the school's gmina and powiat):
      1. Structured query: street + city + county (powiat) + state + country.
      2. Free-text, viewbox-bounded: "<street>, <city>, gmina …, powiat …".
      3. The same with the original prefixed street ("ul. X").

    The powiat is what tells apart villages of the same name; the check on the
    returned address is what guarantees it. A city with powiat rights has no
    powiat to name, so its queries carry none.

    There is **no** fallback to a town-only query. If nothing acceptable is
    found, return None — the school will appear in the ranking but stay off the
    map. Better than planting it on a city centroid (an earlier version silently
    put 773 of 1,720 schools on top of each other) or in another village of the
    same name (46 schools before the powiat was added).
    """
    miejscowosc = (school['miejscowosc'] or '').strip()
    ulica_raw = (school['ulica_nr'] or '').strip()
    gmina, powiat = school['gmina'], school['powiat']
    if not miejscowosc or not ulica_raw:
        return None  # no street → no street-level match possible

    is_city_county = normalize_name(gmina) == normalize_name(powiat)
    street_clean = _strip_street_prefix(ulica_raw)
    area = (
        'województwo mazowieckie, Polska'
        if is_city_county
        else f'gmina {gmina}, powiat {powiat.lower()}, województwo mazowieckie, Polska'
    )
    common = {
        'format': 'json',
        'limit': str(RESULTS_PER_QUERY),
        'countrycodes': 'pl',
        'addressdetails': '1',
    }
    bounded = {'viewbox': MAZ_VIEWBOX, 'bounded': '1'}

    # 1. Structured query — Nominatim prefers `street=<housenumber> <streetname>`
    #    or `street=<streetname> <housenumber>`; both forms work in practice.
    structured = {
        'street': street_clean,
        'city': miejscowosc,
        'state': 'województwo mazowieckie',
        'country': 'Polska',
        **common,
    }
    if not is_city_county:
        structured['county'] = f'powiat {powiat.lower()}'
    queries: list[dict] = [structured]

    # 2. Free-text, viewbox-bounded to Mazowieckie.
    queries.append({'q': f'{street_clean}, {miejscowosc}, {area}', **common, **bounded})

    # 3. Original "ul. X" form — some streets disambiguate better with the tag.
    if street_clean != ulica_raw:
        queries.append({'q': f'{ulica_raw}, {miejscowosc}, {area}', **common, **bounded})

    for params in queries:
        results = _nominatim_get(NOMINATIM_URL, params, user_agent) or []
        for result in results:
            try:
                lat = float(result['lat'])
                lon = float(result['lon'])
            except (KeyError, ValueError, TypeError):
                continue
            if not _in_mazowieckie(lat, lon):
                # `state=` is only a soft preference for Nominatim.
                continue
            if administrative_problem(result.get('address', {}), miejscowosc, gmina, powiat):
                continue  # another place of the same name
            return lat, lon

    return None


def load_existing_cache(path: Path) -> list[dict]:
    """Load existing coordinate cache as an ordered list of row dicts."""
    if not path.exists():
        return []
    with path.open(newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def load_schools(path: Path) -> list[dict]:
    """Load schools (rspo, address, gmina, powiat) from schools-base.json."""
    if not path.exists():
        raise FileNotFoundError(
            f'{path} not found. Run the analysis notebook first to generate it.'
        )
    payload = json.loads(path.read_text(encoding='utf-8'))
    return [
        {
            'rspo': school['rspo'],
            'miejscowosc': school['miejscowosc'],
            'ulica_nr': school['ulica_nr'],
            'gmina': school['gmina'],
            'powiat': school['powiat'],
        }
        for school in payload['schools']
    ]


def write_cache(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, '') for col in CSV_COLUMNS})


def _gmaps_url(miejscowosc: str, ulica_nr: str) -> str:
    """A Google Maps search URL for the school address — clickable in the CSV."""
    from urllib.parse import quote_plus

    parts = [p for p in [ulica_nr, miejscowosc, 'województwo mazowieckie', 'Polska'] if p]
    q = quote_plus(', '.join(parts))
    return f'https://www.google.com/maps/search/?api=1&query={q}'


def write_unmapped_report(rows: list[dict], path: Path) -> int:
    """Write a CSV listing every school the geocoder couldn't pin to a street.

    Columns: rspo, miejscowosc, ulica_nr, google_maps_search.
    The Google Maps URL is meant for manual triage: open it, find the school,
    eyeball the coordinates, and paste them into school_coords.csv by hand.

    Returns the count of unmapped schools (so the caller can summarise).
    """
    unmapped = [r for r in rows if not (r.get('latitude') and r.get('longitude'))]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(
            f,
            fieldnames=['rspo', 'miejscowosc', 'ulica_nr', 'google_maps_search'],
        )
        writer.writeheader()
        for r in unmapped:
            writer.writerow(
                {
                    'rspo': r.get('rspo', ''),
                    'miejscowosc': r.get('miejscowosc', ''),
                    'ulica_nr': r.get('ulica_nr', ''),
                    'google_maps_search': _gmaps_url(
                        str(r.get('miejscowosc', '')),
                        str(r.get('ulica_nr', '')),
                    ),
                }
            )
    return len(unmapped)


def report_shared_coords(rows: list[dict], warn_threshold: int) -> list[tuple]:
    """Find groups of schools sharing the same (lat, lon).

    With the no-centroid-fallback rule, large groups should not exist —
    they would imply a leftover centroid match or some other systematic
    error. Small groups (2 schools) can be real (school complex). The
    warn_threshold sets where we flag the issue.

    Returns a list of (count, coord, [rspos]) for groups at or above the
    threshold, sorted by count descending.
    """
    from collections import defaultdict

    by_coord: dict[tuple, list[str]] = defaultdict(list)
    for r in rows:
        lat = r.get('latitude')
        lon = r.get('longitude')
        if lat and lon:
            by_coord[(lat, lon)].append(str(r.get('rspo', '')))

    groups = [
        (len(rspos), coord, rspos)
        for coord, rspos in by_coord.items()
        if len(rspos) >= warn_threshold
    ]
    groups.sort(reverse=True)
    return groups


# ── Audit: are the cached positions in the right gmina and powiat? ───────────


def audit_cache(
    schools: list[dict], cached_rows: list[dict], user_agent: str, report_path: Path
) -> None:
    """Reverse-geocode every cached position and report those outside their gmina or powiat.

    Writes one row per checked school to `report_path` (verdict: ok / mismatch /
    unchecked, the last when the request failed). Changes nothing in the cache:
    the report is meant to be looked at before `--regeocode-audited` acts on it.
    """
    schools_by_rspo = {school['rspo']: school for school in schools}
    to_check = [
        row
        for row in cached_rows
        if row['latitude'] and row['longitude'] and int(row['rspo']) in schools_by_rspo
    ]
    print(
        f'Auditing {len(to_check):,} cached positions (about {len(to_check) * REQUEST_DELAY_SECONDS / 60:.0f} minutes)'
    )

    verdict_counts = {'ok': 0, AUDIT_MISMATCH: 0, 'unchecked': 0}
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open('w', newline='', encoding='utf-8') as report_file:
        writer = csv.DictWriter(report_file, fieldnames=AUDIT_COLUMNS)
        writer.writeheader()
        for index, row in enumerate(to_check, start=1):
            school = schools_by_rspo[int(row['rspo'])]
            # zoom=10 asks for the address down to the town/village — enough for
            # the gmina and powiat, and it does not depend on a nearby building.
            answer = _nominatim_get(
                NOMINATIM_REVERSE_URL,
                {
                    'lat': row['latitude'],
                    'lon': row['longitude'],
                    'format': 'json',
                    'zoom': '10',
                    'addressdetails': '1',
                },
                user_agent,
            )
            address = (answer or {}).get('address')
            if address is None:
                verdict, problem, found_place, found_gmina, found_powiat = (
                    'unchecked',
                    'no answer',
                    '',
                    '',
                    '',
                )
            else:
                problem = administrative_problem(
                    address, school['miejscowosc'], school['gmina'], school['powiat']
                )
                verdict = AUDIT_MISMATCH if problem else 'ok'
                found_gmina, found_powiat = found_administrative_unit(address)
                found_place = (
                    address.get('village') or address.get('town') or address.get('city') or ''
                )
            verdict_counts[verdict] += 1
            writer.writerow(
                {
                    'rspo': row['rspo'],
                    'miejscowosc': school['miejscowosc'],
                    'ulica_nr': school['ulica_nr'],
                    'gmina': school['gmina'],
                    'powiat': school['powiat'],
                    'latitude': row['latitude'],
                    'longitude': row['longitude'],
                    'found_place': found_place,
                    'found_gmina': found_gmina,
                    'found_powiat': found_powiat,
                    'verdict': verdict,
                    'problem': problem,
                }
            )
            report_file.flush()  # an interrupted audit keeps what it has checked
            if problem:
                print(
                    f'  rspo={row["rspo"]} {school["miejscowosc"]}, {school["ulica_nr"]}: {problem}'
                )
            if index % 100 == 0:
                print(f'  [{index:,}/{len(to_check):,}] {verdict_counts}', flush=True)

    print(f'\nAudit written to {report_path}: {verdict_counts}')


def fill_districts(schools: list[dict], rows: list[dict], user_agent: str) -> int:
    """Look up the district of every Warsaw school that has coordinates but no district yet.

    Fills the rows in place and returns how many were filled. A failed request
    leaves the row as it was, so the next run retries it.
    """
    warsaw_rspos = {school['rspo'] for school in schools if school['gmina'] == CITY_WITH_DISTRICTS}
    to_fill = [
        row
        for row in rows
        if int(row['rspo']) in warsaw_rspos
        and row['latitude']
        and row['longitude']
        and not row.get('dzielnica')
    ]
    print(f'Looking up the district of {len(to_fill):,} schools in {CITY_WITH_DISTRICTS}')
    filled = 0
    for index, row in enumerate(to_fill, start=1):
        district = lookup_district(row['latitude'], row['longitude'], user_agent)
        if district:
            row['dzielnica'] = district
            filled += 1
        else:
            reason = (
                'request failed' if district is None else 'no official district at this position'
            )
            print(f'  rspo={row["rspo"]} {row["miejscowosc"]}, {row["ulica_nr"]}: {reason}')
        if index % 50 == 0:
            print(f'  [{index:,}/{len(to_fill):,}]', flush=True)
    print(f'Filled {filled:,} of {len(to_fill):,}')
    return filled


def load_audit_mismatches(report_path: Path) -> set[int]:
    """RSPOs the audit found outside their gmina or powiat."""
    if not report_path.exists():
        sys.exit(f'ERROR: {report_path} not found — run with --audit first.')
    with report_path.open(newline='', encoding='utf-8') as report_file:
        return {
            int(row['rspo'])
            for row in csv.DictReader(report_file)
            if row['verdict'] == AUDIT_MISMATCH
        }


# ── Refactored pipeline: plan → run → summary → reports ─────────────────────


@dataclass
class GeocodingPlan:
    """Everything `run_geocoding_loop` needs to do its job, decided up front."""

    schools_by_rspo: dict[int, dict]
    cache_by_rspo: dict[int, dict]
    # CSV order — preserved through the run, extended for newly-appended rspos.
    ordered_rspo: list[int]
    # Schools we will actually re-geocode this run.
    to_geocode: list[tuple[int, dict, str]] = field(default_factory=list)
    # Schools dropped by --limit and skipped this run (their cached row falls
    # through unchanged).
    deferred: list[tuple[int, dict, str]] = field(default_factory=list)
    # Rows we won't touch (address unchanged and a coord is on file).
    kept_count: int = 0


@dataclass
class GeocodingResult:
    """Output of `run_geocoding_loop`."""

    rows: list[dict]
    updated_count: int
    new_count: int


def plan_geocoding(
    schools: list[dict], existing_rows: list[dict], limit: int | None
) -> GeocodingPlan:
    """Decide which schools to re-geocode, which to skip, and which to defer.

    A school is queued when its address changed since the cached row OR the
    cached row has no coordinates. New schools (rspo not in cache) are
    appended. `limit`, if set, caps the queue and moves the rest to deferred.
    """
    cache_by_rspo = {int(row['rspo']): row for row in existing_rows}
    ordered_rspo = [int(row['rspo']) for row in existing_rows]
    schools_by_rspo = {s['rspo']: s for s in schools}

    plan = GeocodingPlan(
        schools_by_rspo=schools_by_rspo,
        cache_by_rspo=cache_by_rspo,
        ordered_rspo=list(ordered_rspo),  # the loop may extend this; keep a copy
    )

    # Rows currently in cache: keep if address unchanged + coords present,
    # otherwise queue for re-geocoding.
    queue: list[tuple[int, dict, str]] = []
    for rspo in ordered_rspo:
        cached = cache_by_rspo[rspo]
        school = schools_by_rspo.get(rspo)
        if school is None:
            continue  # cached row for a school that's no longer in the source
        old_addr = normalize_address(cached.get('miejscowosc'), cached.get('ulica_nr'))
        new_addr = normalize_address(school['miejscowosc'], school['ulica_nr'])
        has_coords = bool(cached.get('latitude')) and bool(cached.get('longitude'))
        if old_addr == new_addr and has_coords:
            plan.kept_count += 1
        else:
            queue.append((rspo, school, 'update'))

    # New schools (rspo not in cache) get appended at the end.
    for school in schools:
        if school['rspo'] not in cache_by_rspo:
            queue.append((school['rspo'], school, 'new'))

    if limit is None or limit >= len(queue):
        plan.to_geocode = queue
        plan.deferred = []
    else:
        plan.to_geocode = queue[:limit]
        plan.deferred = queue[limit:]

    return plan


def _assemble_rows(result_by_rspo: dict[int, dict], ordered_rspo: list[int]) -> list[dict]:
    """Lay out the final CSV in `ordered_rspo` order; tail any extras."""
    rows = [result_by_rspo[r] for r in ordered_rspo if r in result_by_rspo]
    ordered_set = set(ordered_rspo)
    for r, row in result_by_rspo.items():
        if r not in ordered_set:
            rows.append(row)
    return rows


def run_geocoding_loop(
    plan: GeocodingPlan, user_agent: str, save_path: Path, save_every: int = 50
) -> GeocodingResult:
    """Geocode every row in `plan.to_geocode`, saving the CSV periodically.

    Rows in `plan.cache_by_rspo` that aren't being re-geocoded pass through
    unchanged. Deferred rows are also left untouched.
    """
    # Seed result with every row we are NOT re-geocoding (kept + deferred).
    to_geocode_rspos = {rspo for rspo, _, _ in plan.to_geocode}
    result_by_rspo: dict[int, dict] = {}
    for rspo in plan.ordered_rspo:
        if rspo not in to_geocode_rspos:
            result_by_rspo[rspo] = plan.cache_by_rspo[rspo]

    n_total = len(plan.to_geocode)
    print(
        f'\nGeocoding {n_total:,} schools'
        + (f' ({len(plan.deferred):,} deferred due to --limit)' if plan.deferred else '')
    )

    updated_count = 0
    new_count = 0
    ordered_rspo = list(plan.ordered_rspo)  # may grow when new schools land

    for index, (rspo, school, action) in enumerate(plan.to_geocode, start=1):
        pct = index / n_total * 100 if n_total else 100.0
        label = 're-geocoding' if action == 'update' else 'geocoding NEW'
        print(
            f'  [{index:>4,}/{n_total:,} ({pct:5.1f}%)] {label} rspo={rspo}: '
            f'{school["miejscowosc"]}, {school["ulica_nr"]}'
        )
        coords = geocode_address(school, user_agent)
        district = ''
        if coords and school['gmina'] == CITY_WITH_DISTRICTS:
            district = lookup_district(coords[0], coords[1], user_agent) or ''
        if action == 'update':
            updated_count += 1
        else:
            new_count += 1
            ordered_rspo.append(rspo)
        result_by_rspo[rspo] = {
            'rspo': rspo,
            'miejscowosc': school['miejscowosc'],
            'ulica_nr': school['ulica_nr'],
            'latitude': coords[0] if coords else '',
            'longitude': coords[1] if coords else '',
            'dzielnica': district,
        }

        if index % save_every == 0 and index < n_total:
            write_cache(save_path, _assemble_rows(result_by_rspo, ordered_rspo))
            print(f'    [partial cache saved — {index:,}/{n_total:,} done]')

    final_rows = _assemble_rows(result_by_rspo, ordered_rspo)
    write_cache(save_path, final_rows)
    return GeocodingResult(rows=final_rows, updated_count=updated_count, new_count=new_count)


def print_run_summary(plan: GeocodingPlan, result: GeocodingResult, csv_path: Path) -> None:
    missing = sum(1 for r in result.rows if not r.get('latitude'))
    print()
    print(f'Done. Cache written to {csv_path}')
    print(f'  kept (unchanged):   {plan.kept_count:,}')
    print(f'  updated (changed):  {result.updated_count:,}')
    print(f'  new (appended):     {result.new_count:,}')
    print(f'  total rows:         {len(result.rows):,}')
    print(f'  still missing coords: {missing:,}')


def emit_post_run_reports(rows: list[dict], unmapped_path: Path, warn_threshold: int) -> None:
    """Refresh the unmapped CSV and print the shared-coords warning."""
    n_unmapped = write_unmapped_report(rows, unmapped_path)
    print()
    if n_unmapped:
        print(f'⚠ {n_unmapped:,} school(s) without coordinates — wrote {unmapped_path}')
        print('  Each row in that file has a Google Maps search URL. Open it,')
        print('  find the school, copy the lat/lon, paste into the cache by hand.')
    else:
        print(f'✓ All schools mapped. {unmapped_path.name} is empty.')

    districts = [row.get('dzielnica') or '' for row in rows]
    if any(districts):
        from collections import Counter

        per_district = Counter(district for district in districts if district)
        print()
        print(
            f'Districts on file for {sum(per_district.values()):,} schools: '
            + ', '.join(f'{name} {count}' for name, count in sorted(per_district.items()))
        )

    shared = report_shared_coords(rows, warn_threshold)
    print()
    if shared:
        print(f'⚠ {len(shared)} group(s) of ≥{warn_threshold} schools at identical coordinates:')
        for count, coord, rspos in shared[:10]:
            preview = ', '.join(rspos[:5]) + (f', … (+{len(rspos) - 5})' if len(rspos) > 5 else '')
            print(f'    {count:>3} schools at {coord}: rspo={preview}')
        if len(shared) > 10:
            print(f'    … and {len(shared) - 10} more groups')
        print('  Either these are genuine multi-school complexes, or the geocoder')
        print('  is finding the same node for differing addresses — eyeball them.')
    else:
        print(f'✓ No group of ≥{warn_threshold} schools at identical coordinates.')


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--limit',
        type=int,
        default=None,
        help='Maximum number of NEW geocoding requests (for testing).',
    )
    parser.add_argument(
        '--force', action='store_true', help='Re-geocode every school, ignoring the cache.'
    )
    parser.add_argument(
        '--contact',
        default=None,
        help=f'Contact (email or URL) for the Nominatim User-Agent. '
        f'Overrides the {CONTACT_ENV_VAR} env var.',
    )
    parser.add_argument(
        '--report-only',
        action='store_true',
        help='Skip geocoding entirely. Re-emit the unmapped CSV '
        'and shared-coords report from the current cache.',
    )
    parser.add_argument(
        '--audit',
        action='store_true',
        help='Reverse-geocode every cached position and write '
        'data/school_coords_audit.csv listing those outside their gmina or powiat. '
        'Changes nothing else.',
    )
    parser.add_argument(
        '--fill-districts',
        action='store_true',
        help=f'Look up the district of every {CITY_WITH_DISTRICTS} school that has '
        'coordinates but no district on file, and write it to the cache.',
    )
    parser.add_argument(
        '--regeocode-audited',
        action='store_true',
        help='Geocode again the schools that --audit reported as mismatches.',
    )
    return parser.parse_args(argv)


def main() -> None:
    args = _parse_args()

    if args.report_only:
        emit_post_run_reports(
            load_existing_cache(COORDS_CSV),
            UNMAPPED_CSV,
            SHARED_COORD_WARN_THRESHOLD,
        )
        return

    user_agent = resolve_user_agent(args.contact)

    schools = load_schools(SCHOOLS_BASE_JSON)
    print(f'Loaded {len(schools):,} schools from {SCHOOLS_BASE_JSON.name}')

    existing_rows = [] if args.force else load_existing_cache(COORDS_CSV)
    print(
        f'Existing cache: {len(existing_rows):,} rows'
        + (' (ignored due to --force)' if args.force else '')
    )

    if args.audit:
        audit_cache(schools, existing_rows, user_agent, AUDIT_CSV)
        return

    if args.fill_districts:
        fill_districts(schools, existing_rows, user_agent)
        write_cache(COORDS_CSV, existing_rows)
        emit_post_run_reports(existing_rows, UNMAPPED_CSV, SHARED_COORD_WARN_THRESHOLD)
        return

    if args.regeocode_audited:
        # A position outside the school's gmina or powiat is invalid: emptying it
        # is what queues the school for geocoding again (see plan_geocoding).
        mismatched = load_audit_mismatches(AUDIT_CSV)
        for row in existing_rows:
            if int(row['rspo']) in mismatched:
                row['latitude'] = row['longitude'] = ''
        print(f'{len(mismatched):,} audited mismatches queued for geocoding again')

    plan = plan_geocoding(schools, existing_rows, args.limit)
    result = run_geocoding_loop(plan, user_agent, COORDS_CSV)
    print_run_summary(plan, result, COORDS_CSV)
    emit_post_run_reports(result.rows, UNMAPPED_CSV, SHARED_COORD_WARN_THRESHOLD)


if __name__ == '__main__':
    main()
