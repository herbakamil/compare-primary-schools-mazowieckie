#!/usr/bin/env python3
"""Generate the static gmina pages (docs/gminy/*.html) from the JSON exports.

Why these pages exist: the map and the ranking are drawn by JavaScript, and all
1,700 schools share one address there. A parent searching for the schools of one
town needs a page whose title, address and text are about that town. Each page
here is plain HTML — its text and tables are readable without JavaScript — and
carries data that exists nowhere else on the site in this form: the schools of
one gmina side by side, their average against the voivodeship, and their order
year by year. A small map of the gmina's schools (docs/gmina-map.js) is added on
top by JavaScript; the page works without it.

One page per (powiat, gmina name) with at least MINIMUM_SCHOOLS_PER_PAGE
schools. A town and the rural gmina of the same name in the same powiat (e.g.
Garwolin) are two gminas but share one page on purpose: a parent compares the
schools of the neighbourhood, not of an administrative unit. Such a page names
both, says under each school which one it belongs to, and gives each its own
average.

Everything shown uses the app's opening view — metric `mean`, i.e. plain
percentages — so the numbers match what a visitor then sees on the map and in
the ranking. Scores, voivodeship ranks and the class rule come straight from the
exports; this script only adds what is specific to a page: the order of schools
within the gmina (overall and per year) and the gmina average.

Colours follow the app as well: the class badge and the map marker use the same
continuous colour as the map and the ranking (stronger the further a school is
from the average). That rule lives in docs/app.js; `gradient_colour` below is a
second copy of it, and `check_colour_rule` fails loudly when the two disagree.

Outputs
  docs/gminy/<slug>.html   one page per gmina
  docs/gminy/index.html    the list of all pages, grouped by powiat
  docs/sitemap.xml         rewritten to list the three main pages + all of the above

Files are rewritten only when their content changes, so a no-op run leaves git
clean. Pages that exist on disk but are no longer generated are reported, never
deleted.

Usage
  uv run python scripts/make_gmina_pages.py
  uv run python scripts/make_gmina_pages.py --no-sitemap   # leave sitemap.xml alone
"""

from __future__ import annotations

import argparse
import html
import json
import math
import re
import unicodedata
from pathlib import Path
from urllib.parse import quote

import numpy as np
import pandas as pd

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
DOCS_DIRECTORY = REPOSITORY_ROOT / 'docs'
BASE_JSON_PATH = DOCS_DIRECTORY / 'data' / 'schools-base.json'
PAGES_DIRECTORY = DOCS_DIRECTORY / 'gminy'
SITEMAP_PATH = DOCS_DIRECTORY / 'sitemap.xml'

SITE_URL = 'https://szkolypodstawowemazowieckie.pl'
PAGES_URL = f'{SITE_URL}/gminy'
MAIN_PAGE_URLS = [f'{SITE_URL}/', f'{SITE_URL}/ranking.html', f'{SITE_URL}/about.html']

# The view the app opens on (DEFAULTS in docs/app.js) and the map's class rule
# (CLASS_BOUND in docs/app.js). Kept in step by hand: both are one-line constants.
PAGE_METRIC = 'mean'
CORE_SUBJECTS = ['polski', 'matematyka', 'angielski']
COMPOSITE_SUBJECT = 'composite_min'
ALL_SUBJECTS = [*CORE_SUBJECTS, COMPOSITE_SUBJECT]
SUBJECT_LABELS = {
    'polski': 'Polski',
    'matematyka': 'Matematyka',
    'angielski': 'Angielski',
    'composite_min': 'Najsłabszy przedmiot',
}
CLASS_BOUNDARY_SIGMAS = 0.33

# The app's colour ramp (COLOURS in docs/app.js). check_colour_rule compares
# these, the class boundary and the opening view with the JavaScript source.
APP_JS_PATH = DOCS_DIRECTORY / 'app.js'
GRADIENT_COLOURS = {
    'satRed': '#d6604d',
    'red': '#f4a582',
    'yellow': '#fde08a',
    'green': '#a6dba0',
    'satGreen': '#1a9850',
}
# (score, background, text colour) as returned by the app's own gradient3Colour
# and textOn for centre 50, sigma 10, p1 20, p99 80 — computed by running
# docs/app.js in a browser. A change of the ramp's shape in app.js needs the same
# change in gradient_colour and a fresh set of values here.
GRADIENT_REFERENCE_INPUT = {'centre': 50, 'sigma': 10, 'percentile_1': 20, 'percentile_99': 80}
GRADIENT_REFERENCE = [
    (10, '#d6604d', '#222'),
    (20, '#d6604d', '#222'),
    (28, '#e8896d', '#222'),
    (35, '#f5ac83', '#222'),
    (44, '#fbd488', '#222'),
    (46.7, '#fde08a', '#222'),
    (50, '#fde08a', '#222'),
    (53.3, '#fde08a', '#222'),
    (56, '#ebdf8e', '#222'),
    (61, '#cbdd97', '#222'),
    (66.65, '#a6dba0', '#222'),
    (68, '#98d498', '#222'),
    (74, '#59b674', '#222'),
    (80, '#1a9850', '#fff'),
    (95, '#1a9850', '#fff'),
]

# A page for one or two schools has nothing to compare; those gminas stay
# reachable through the map and the ranking.
MINIMUM_SCHOOLS_PER_PAGE = 3
# The app's two reliability warnings (warningsFor in docs/map.js).
SHORT_HISTORY_YEARS = 3

# Gmina types as OKE writes them (CLAUDE.md, "Administrative names and gmina
# types also differ between years"). The first two are whole gminas; a page
# whose schools carry exactly these two holds a town and the rural gmina of the
# same name. The other three describe an urban-rural gmina.
TOWN_TYPE = 'Gmina miejska'
RURAL_TYPE = 'Gmina wiejska'
KNOWN_GMINA_TYPES = {TOWN_TYPE, RURAL_TYPE, 'Miasto', 'Obszar wiejski', 'Gmina miejsko - wiejska'}
# How the two parts of such a page are called under a school's name.
PART_LABELS = {TOWN_TYPE: 'miasto', RURAL_TYPE: 'gmina wiejska'}

# Cities with powiat rights: OKE writes the city name in the powiat column.
CITY_COUNTIES = {'Warszawa', 'Radom', 'Płock', 'Siedlce', 'Ostrołęka'}

POLISH_ALPHABET = 'aąbcćdeęfghijklłmnńoóprsśtuwyzźż'

# The same Leaflet build as the main map (docs/index.html) — keep the two in step.
LEAFLET_URL = 'https://unpkg.com/leaflet@1.9.4/dist'
# Margin added around a gmina's schools in the link that opens the main map
# (in degrees: roughly 450 m each way), so that the extent is never a single
# point and the outermost schools are not on the very edge. The embedded map
# fits the schools themselves and pads in pixels instead (docs/gmina-map.js).
MAP_MARGIN_LATITUDE = 0.004
MAP_MARGIN_LONGITUDE = 0.0065

OG_IMAGE_ALT = (
    'Mapa województwa mazowieckiego złożona z punktów oznaczających szkoły podstawowe, '
    'w kolorach zielonym, żółtym i czerwonym — wynik powyżej, w okolicy i poniżej średniej.'
)


# ----------------------------------------------------------------------------
# Loading


def load_schools(base_json_path: Path) -> tuple[pd.DataFrame, dict]:
    """One row per school with its base scores for PAGE_METRIC, plus the export metadata."""
    payload = json.loads(base_json_path.read_text(encoding='utf-8'))
    records = []
    for school in payload['schools']:
        record = {
            'rspo': school['rspo'],
            'name': school['name'],
            'is_public': school['is_public'],
            'n_years': school['n_years'],
            'miejscowosc': school['miejscowosc'],
            'ulica_nr': school['ulica_nr'],
            'gmina': school['gmina'],
            'powiat': school['powiat'],
            'typ_gminy': school['typ_gminy'],
            'lat': school['lat'],
            'lon': school['lon'],
        }
        for subject in ALL_SUBJECTS:
            record[f'score_{subject}'] = school['scores'][PAGE_METRIC][subject]['score']
        record['voivodeship_rank'] = school['scores'][PAGE_METRIC][COMPOSITE_SUBJECT]['rank']
        records.append(record)
    schools = pd.DataFrame.from_records(records)

    assert (schools['lat'].isna() == schools['lon'].isna()).all(), 'a school has half a position'
    schools['has_coordinates'] = schools['lat'].notna()

    assert schools['typ_gminy'].notna().all(), 'a school has no gmina type'
    unknown_types = set(schools['typ_gminy']) - KNOWN_GMINA_TYPES
    assert not unknown_types, f'gmina types this script does not know: {unknown_types}'

    assert schools['rspo'].is_unique, 'rspo repeats in schools-base.json'
    assert set(schools['is_public'].unique()) <= {'Tak', 'Nie'}, schools['is_public'].unique()
    for column in ['name', 'gmina', 'powiat', 'miejscowosc', 'n_years', 'voivodeship_rank']:
        assert schools[column].notna().all(), f'missing values in {column}'
    for subject in ALL_SUBJECTS:
        assert schools[f'score_{subject}'].notna().all(), f'missing base score for {subject}'
    return schools, payload['metadata']


def check_administrative_spelling(schools: pd.DataFrame) -> None:
    """Fail if a powiat or gmina name is spelled in more than one way.

    The notebook gives every name one spelling before exporting (the 2021 source
    file writes powiats in lower case and later files capitalise the preposition
    in gmina names). Units are grouped by these names, so a second spelling would
    silently split a gmina into two pages — better to stop here.
    """
    for column in ['powiat', 'gmina']:
        spellings = schools.groupby(schools[column].str.casefold())[column].unique()
        ambiguous = spellings[spellings.map(len) > 1]
        assert ambiguous.empty, (
            f'{column} names with more than one spelling in the export: '
            f'{[list(values) for values in ambiguous]} — fix the spelling step in the notebook'
        )
    assert schools['powiat'].str[0].str.isupper().all(), 'a powiat is written in lower case'
    assert not schools['gmina'].str.contains(' Nad ', regex=False).any(), (
        "a gmina name has a capitalised 'Nad' — the notebook should export the official 'nad'"
    )


def load_year_views(
    metric_json_path: Path, schools: pd.DataFrame
) -> tuple[pd.DataFrame, pd.Series]:
    """Per-year composite scores and the leave-one-out range of every school.

    Returns (single_year, leave_one_out_range): `single_year` has one row per
    (rspo, year); `leave_one_out_range` is indexed by rspo and holds max − min of
    the leave-one-out composite scores (schools with a single year are absent).
    """
    payload = json.loads(metric_json_path.read_text(encoding='utf-8'))
    assert payload['metadata']['metric'] == PAGE_METRIC, payload['metadata']['metric']

    single_year_records = []
    leave_one_out_records = []
    for rspo_text, subjects in payload['schools'].items():
        composite_views = subjects[COMPOSITE_SUBJECT]
        for year_text, view in composite_views['single_year'].items():
            single_year_records.append((int(rspo_text), int(year_text), view['score']))
        # The leave-one-out view exists only for schools with at least two years
        # (the export omits the key otherwise); the assertion below checks that
        # exactly the single-year schools end up without it.
        if 'loo' not in composite_views:
            continue
        for year_text, view in composite_views['loo'].items():
            leave_one_out_records.append((int(rspo_text), int(year_text), view['score']))

    single_year = pd.DataFrame(single_year_records, columns=['rspo', 'year', 'score'])
    leave_one_out = pd.DataFrame(leave_one_out_records, columns=['rspo', 'excluded_year', 'score'])
    assert single_year['score'].notna().all(), 'a single-year view has no score'

    # Cross-checks between the two exports: same schools, and n_years really is
    # the number of single-year views.
    assert set(single_year['rspo']) == set(schools['rspo']), 'base and metric files differ'
    years_per_school = single_year.groupby('rspo')['year'].size()
    expected_years = schools.set_index('rspo')['n_years']
    assert years_per_school.sort_index().equals(expected_years.sort_index().rename('year')), (
        'n_years disagrees with the number of single-year views'
    )
    schools_without_leave_one_out = set(schools['rspo']) - set(leave_one_out['rspo'])
    single_year_schools = set(expected_years[expected_years == 1].index)
    assert schools_without_leave_one_out == single_year_schools, (
        f'{len(schools_without_leave_one_out)} schools lack leave-one-out views, '
        f'but {len(single_year_schools)} schools have a single year'
    )

    score_range = leave_one_out.groupby('rspo')['score'].agg(
        lambda scores: scores.max() - scores.min()
    )
    return single_year, score_range.rename('leave_one_out_range')


# ----------------------------------------------------------------------------
# Units (one per page) and the numbers specific to a page


def slugify(text: str) -> str:
    """'Grodzisk Mazowiecki' → 'grodzisk-mazowiecki'; Polish letters lose their diacritics."""
    without_stroke = text.casefold().replace('ł', 'l')
    decomposed = unicodedata.normalize('NFKD', without_stroke)
    ascii_text = ''.join(char for char in decomposed if not unicodedata.combining(char))
    slug = re.sub(r'[^a-z0-9]+', '-', ascii_text).strip('-')
    assert slug, f'empty slug for {text!r}'
    return slug


def polish_sort_key(text: str) -> list[int]:
    """Sort key that puts ą after a, ł after l, … (plain sorting puts them after z)."""
    return [
        POLISH_ALPHABET.index(char)
        if char in POLISH_ALPHABET
        else len(POLISH_ALPHABET) + ord(char)
        for char in text.casefold()
    ]


def build_units(schools: pd.DataFrame) -> pd.DataFrame:
    """One row per (powiat, gmina name): size, page address and display names."""
    units = schools.groupby(['powiat', 'gmina'], as_index=False).agg(
        school_count=('rspo', 'size'), gmina_types=('typ_gminy', frozenset)
    )
    units['is_city_county'] = units['powiat'] == units['gmina']

    # A town and the rural gmina of the same name: the unit's schools carry
    # exactly the two whole-gmina types. A town type mixed with anything else
    # would be a combination this script has not seen — stop rather than guess.
    town_and_rural = frozenset({TOWN_TYPE, RURAL_TYPE})
    units['is_town_and_rural_pair'] = units['gmina_types'].map(
        lambda types: types == town_and_rural
    )
    town_mixed_with_other = units['gmina_types'].map(
        lambda types: TOWN_TYPE in types and len(types) > 1
    )
    unexpected_mix = units[town_mixed_with_other & ~units['is_town_and_rural_pair']]
    assert unexpected_mix.empty, (
        'unexpected mix of gmina types: '
        f'{unexpected_mix[["powiat", "gmina", "gmina_types"]].to_dict("records")}'
    )
    assert set(units.loc[units['is_city_county'], 'powiat']) == CITY_COUNTIES, (
        'the set of cities with powiat rights changed: '
        f'{sorted(units.loc[units["is_city_county"], "powiat"])}'
    )
    # Every other powiat is an adjective ('Pruszkowski'), written in lower case
    # after the word 'powiat'.
    units['powiat_phrase'] = np.where(
        units['is_city_county'],
        'miasto na prawach powiatu',
        'powiat ' + units['powiat'].str.lower(),
    )

    # A gmina name used in more than one powiat needs the powiat in its address
    # and its title. The decision looks at ALL units, also those too small for a
    # page, so that an address never changes when a small gmina grows.
    name_is_shared = units.groupby('gmina')['powiat'].transform('size') > 1
    needs_powiat = name_is_shared & ~units['is_city_county']
    gmina_slugs = units['gmina'].map(slugify)

    # Where the unit sits, for the sentence under the page heading: 'gmina Belsk
    # Duży, powiat grójecki'; 'miasto Garwolin i gmina wiejska Garwolin, powiat
    # garwoliński' for a town and the rural gmina of the same name; 'miasto Radom
    # na prawach powiatu' for the five cities (calling those 'gmina Radom' would
    # be correct but reads oddly).
    units['location_phrase'] = np.select(
        [units['is_city_county'], units['is_town_and_rural_pair']],
        [
            'miasto ' + units['gmina'] + ' na prawach powiatu',
            'miasto '
            + units['gmina']
            + ' i gmina wiejska '
            + units['gmina']
            + ', '
            + units['powiat_phrase'],
        ],
        default='gmina ' + units['gmina'] + ', ' + units['powiat_phrase'],
    )
    units['slug'] = np.where(
        needs_powiat, gmina_slugs + '-powiat-' + units['powiat'].map(slugify), gmina_slugs
    )
    units['display_name'] = np.where(
        needs_powiat,
        units['gmina'] + ' (' + units['powiat_phrase'] + ')',
        units['gmina'],
    )
    assert units['slug'].is_unique, units.loc[
        units['slug'].duplicated(keep=False), 'slug'
    ].tolist()
    assert units['slug'].ne('index').all(), "a gmina slug collides with the index page's name"

    units['has_page'] = units['school_count'] >= MINIMUM_SCHOOLS_PER_PAGE
    without_page = units[~units['has_page']]
    print(
        f'{len(units)} (powiat, gmina) units; {units["has_page"].sum()} get a page '
        f'({units.loc[units["has_page"], "school_count"].sum()} schools). '
        f'{len(without_page)} units with fewer than {MINIMUM_SCHOOLS_PER_PAGE} schools get none '
        f'({without_page["school_count"].sum()} schools).'
    )
    pairs_with_page = units[units['has_page'] & units['is_town_and_rural_pair']]
    print(
        f'{len(pairs_with_page)} pages hold a town and the rural gmina of the same name: '
        f'{", ".join(sorted(pairs_with_page["gmina"], key=polish_sort_key))}'
    )
    return units


def add_part_labels(schools: pd.DataFrame, units: pd.DataFrame) -> pd.DataFrame:
    """'miasto' / 'gmina wiejska' for schools on a town-and-rural page, '' elsewhere."""
    with_unit = schools.merge(
        units[['powiat', 'gmina', 'is_town_and_rural_pair']],
        on=['powiat', 'gmina'],
        how='left',
        validate='many_to_one',
    )
    assert with_unit['is_town_and_rural_pair'].notna().all(), 'a school matches no unit'
    in_pair = with_unit['is_town_and_rural_pair'].astype(bool)
    part_labels = with_unit['typ_gminy'].map(PART_LABELS)
    assert part_labels[in_pair].notna().all(), 'a school on a town-and-rural page has another type'
    return with_unit.assign(part_label=part_labels.where(in_pair, ''))


# --- The app's colour rule, second copy (first copy: docs/app.js) -------------
# Written to mirror the JavaScript line by line rather than vectorised: with
# 1,700 schools speed is irrelevant, and a one-to-one shape is what keeps the two
# copies comparable.


def round_half_up(value: float) -> int:
    """JavaScript's Math.round for the non-negative values used here (Python rounds half to even)."""
    return math.floor(value + 0.5)


def blend_hex(start: str, end: str, share: float) -> str:
    """hexLerp in docs/app.js: per-channel linear blend of two '#rrggbb' colours."""
    channels = []
    for offset in (1, 3, 5):
        start_channel = int(start[offset : offset + 2], 16)
        end_channel = int(end[offset : offset + 2], 16)
        channels.append(round_half_up(start_channel + (end_channel - start_channel) * share))
    return '#' + ''.join(f'{channel:02x}' for channel in channels)


def gradient_colour(
    score: float, centre: float, sigma: float, percentile_1: float, percentile_99: float
) -> str:
    """gradient3Colour in docs/app.js.

    Flat yellow within centre ± 0.33σ; above it yellow → green → saturated green
    out to the 99th percentile; below it yellow → red → saturated red out to the
    1st percentile; saturated beyond those.
    """
    lower_boundary = centre - CLASS_BOUNDARY_SIGMAS * sigma
    upper_boundary = centre + CLASS_BOUNDARY_SIGMAS * sigma
    if lower_boundary <= score <= upper_boundary:
        return GRADIENT_COLOURS['yellow']
    if score > upper_boundary:
        share = min(1, (score - upper_boundary) / max(1e-9, percentile_99 - upper_boundary))
        middle, saturated = GRADIENT_COLOURS['green'], GRADIENT_COLOURS['satGreen']
    else:
        share = min(1, (lower_boundary - score) / max(1e-9, lower_boundary - percentile_1))
        middle, saturated = GRADIENT_COLOURS['red'], GRADIENT_COLOURS['satRed']
    if share <= 0.5:
        return blend_hex(GRADIENT_COLOURS['yellow'], middle, share / 0.5)
    return blend_hex(middle, saturated, (share - 0.5) / 0.5)


def text_colour_on(background: str) -> str:
    """textOn in docs/app.js: dark text unless the background is among the darkest."""
    red, green, blue = (int(background[offset : offset + 2], 16) for offset in (1, 3, 5))
    return '#222' if (0.299 * red + 0.587 * green + 0.114 * blue) / 255 > 0.5 else '#fff'


def score_extent(scores: pd.Series) -> tuple[float, float]:
    """scoreExtent in docs/app.js: the 1st and 99th percentile, picked by index (no interpolation)."""
    ordered = scores.sort_values().to_numpy()

    def value_at(percent: int) -> float:
        index = round_half_up(percent / 100 * (len(ordered) - 1))
        return float(ordered[min(len(ordered) - 1, max(0, index))])

    return value_at(1), value_at(99)


def check_colour_rule(app_js_path: Path) -> None:
    """Fail when this copy of the colour rule and docs/app.js disagree.

    Two checks: the constants are read from the JavaScript source and compared
    (colours, class boundary, the app's opening view), and the ramp is run on
    inputs whose results were produced by the app's own functions.
    """
    app_source = app_js_path.read_text(encoding='utf-8')

    def read_constant(pattern: str, description: str) -> str:
        match = re.search(pattern, app_source)
        assert match is not None, f'{description} not found in {app_js_path.name}'
        return match.group(1)

    for name, colour in GRADIENT_COLOURS.items():
        in_app = read_constant(rf"\b{name}:\s*'(#[0-9a-fA-F]{{6}})'", f'colour {name}')
        assert in_app.lower() == colour, f'{name}: app.js has {in_app}, this script {colour}'
    class_bound = float(read_constant(r'const CLASS_BOUND = ([0-9.]+);', 'CLASS_BOUND'))
    assert class_bound == CLASS_BOUNDARY_SIGMAS, f'CLASS_BOUND is {class_bound} in app.js'
    defaults = read_constant(r'const DEFAULTS = \{([^}}]*)\}', 'DEFAULTS')
    assert f"'{PAGE_METRIC}'" in defaults and f"'{COMPOSITE_SUBJECT}'" in defaults, (
        f'the app no longer opens on {PAGE_METRIC} / {COMPOSITE_SUBJECT}: {defaults.strip()}'
    )

    for score, expected_background, expected_text in GRADIENT_REFERENCE:
        background = gradient_colour(score, **GRADIENT_REFERENCE_INPUT)
        assert background == expected_background, (
            f'score {score}: this script gives {background}, the app gave {expected_background}'
        )
        assert text_colour_on(background) == expected_text, f'text colour on {background}'


def add_page_columns(
    schools: pd.DataFrame, leave_one_out_range: pd.Series, metadata: dict
) -> pd.DataFrame:
    """Add what the tables show beyond the raw scores: class, colour, warnings, place in the gmina."""
    centre = metadata['sigma_centre'][PAGE_METRIC][COMPOSITE_SUBJECT]
    sigma = metadata['sigma'][PAGE_METRIC][COMPOSITE_SUBJECT]
    composite = schools[f'score_{COMPOSITE_SUBJECT}']

    class_letter = pd.Series('B', index=schools.index)
    class_letter[composite > centre + CLASS_BOUNDARY_SIGMAS * sigma] = 'A'
    class_letter[composite < centre - CLASS_BOUNDARY_SIGMAS * sigma] = 'C'

    # The colour anchors come from all schools of the voivodeship, as in the app.
    percentile_1, percentile_99 = score_extent(composite)
    class_colour = pd.Series(
        [
            gradient_colour(score, centre, sigma, percentile_1, percentile_99)
            for score in composite
        ],
        index=schools.index,
    )
    class_text_colour = class_colour.map(text_colour_on)
    assert class_colour.str.fullmatch(r'#[0-9a-f]{6}').all(), 'a colour is not #rrggbb'

    # Same two rules as the app: fewer than 3 years, or (with 3+ years) a
    # leave-one-out range wider than one sigma.
    has_short_history = schools['n_years'] < SHORT_HISTORY_YEARS
    score_range = schools['rspo'].map(leave_one_out_range)
    is_volatile = ~has_short_history & (score_range > sigma)

    place_in_unit = (
        schools.groupby(['powiat', 'gmina'])[f'score_{COMPOSITE_SUBJECT}']
        .rank(method='min', ascending=False)
        .astype(int)
    )
    return schools.assign(
        class_letter=class_letter,
        class_colour=class_colour,
        class_text_colour=class_text_colour,
        has_short_history=has_short_history,
        is_volatile=is_volatile,
        place_in_unit=place_in_unit,
    )


def rank_within_unit_per_year(single_year: pd.DataFrame, schools: pd.DataFrame) -> pd.DataFrame:
    """Place of each school among its gmina's schools in every single year."""
    yearly = single_year.merge(
        schools[['rspo', 'powiat', 'gmina']], on='rspo', how='left', validate='many_to_one'
    )
    groups = yearly.groupby(['powiat', 'gmina', 'year'])['score']
    yearly['place_in_year'] = groups.rank(method='min', ascending=False).astype(int)
    yearly['schools_in_year'] = groups.transform('size')
    return yearly


def check_voivodeship_reference(schools: pd.DataFrame, metadata: dict) -> pd.Series:
    """Voivodeship average per subject = plain mean over schools; must equal the export's centre."""
    voivodeship_means = schools[[f'score_{subject}' for subject in ALL_SUBJECTS]].mean()
    for subject in ALL_SUBJECTS:
        exported_centre = metadata['sigma_centre'][PAGE_METRIC][subject]
        assert np.isclose(voivodeship_means[f'score_{subject}'], exported_centre, atol=1e-3), (
            f'{subject}: mean over schools {voivodeship_means[f"score_{subject}"]:.4f} '
            f'differs from the exported centre {exported_centre}'
        )
    return voivodeship_means


# ----------------------------------------------------------------------------
# HTML


def escape(text: object) -> str:
    return html.escape(str(text), quote=True)


def format_score(value: float) -> str:
    """Polish decimal comma, one decimal: 53.827 → '53,8'."""
    return f'{value:.1f}'.replace('.', ',')


def school_count_phrase(count: int) -> str:
    """Polish plural: '1 szkoła', '3 szkoły', '5 szkół', '12 szkół', '22 szkoły'."""
    if count == 1:
        return '1 szkoła'
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return f'{count} szkoły'
    return f'{count} szkół'


def format_difference(value: float) -> str:
    """Signed difference with a real minus sign: '+2,1' / '−0,4'."""
    rounded = round(value, 1)
    sign = '+' if rounded > 0 else '−' if rounded < 0 else ''
    return sign + f'{abs(rounded):.1f}'.replace('.', ',')


def render_head(title: str, description: str, canonical_url: str, with_map: bool) -> str:
    leaflet_stylesheet = (
        f'  <link rel="stylesheet" href="{LEAFLET_URL}/leaflet.css">\n' if with_map else ''
    )
    return f"""<!doctype html>
<html lang="pl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)}</title>
  <!-- Generated by scripts/make_gmina_pages.py — do not edit by hand. -->
  <meta name="description" content="{escape(description)}">
  <link rel="canonical" href="{escape(canonical_url)}">
  <meta property="og:type" content="website">
  <meta property="og:locale" content="pl_PL">
  <meta property="og:title" content="{escape(title)}">
  <meta property="og:description" content="{escape(description)}">
  <meta property="og:url" content="{escape(canonical_url)}">
  <meta property="og:image" content="{SITE_URL}/og-image.png">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:image:alt" content="{escape(OG_IMAGE_ALT)}">
  <meta name="twitter:card" content="summary_large_image">
{leaflet_stylesheet}  <link rel="stylesheet" href="../style.css">
</head>
<body class="page-gmina">
  <header class="topnav">
    <a class="site-title" href="../">Szkoły podstawowe — Mazowieckie</a>
    <nav>
      <a href="../">Mapa</a>
      <a href="../ranking.html">Ranking</a>
      <a href="./" class="active">Gminy</a>
      <a href="../about.html">O serwisie</a>
    </nav>
  </header>
"""


def render_foot(with_map: bool) -> str:
    map_scripts = (
        f"""  <!-- The small map: Leaflet, the shared tile definition, then the map itself. -->
  <script src="{LEAFLET_URL}/leaflet.js"></script>
  <script src="../basemap.js"></script>
  <script src="../gmina-map.js"></script>
"""
        if with_map
        else ''
    )
    return f"""
  <!-- Counts the visit (docs/stats.js). The text and tables need no JavaScript. -->
  <script src="../stats.js"></script>
{map_scripts}</body>
</html>
"""


def map_bounds(unit_schools: pd.DataFrame) -> list[list[float]] | None:
    """[[south, west], [north, east]] of the gmina's geocoded schools, or None if none is."""
    located = unit_schools[unit_schools['has_coordinates']]
    if located.empty:
        return None
    return [
        [float(located['lat'].min()), float(located['lon'].min())],
        [float(located['lat'].max()), float(located['lon'].max())],
    ]


def full_map_link(bounds: list[list[float]] | None) -> str:
    """Address of the main map opened on this gmina (plain map if nothing is geocoded)."""
    if bounds is None:
        return '../'
    (south, west), (north, east) = bounds
    padded = [
        south - MAP_MARGIN_LATITUDE,
        west - MAP_MARGIN_LONGITUDE,
        north + MAP_MARGIN_LATITUDE,
        east + MAP_MARGIN_LONGITUDE,
    ]
    return '../?bounds=' + ','.join(f'{value:.4f}' for value in padded)


def render_map_block(unit, unit_schools: pd.DataFrame, bounds: list[list[float]] | None) -> str:
    """The map container, its caption and the points for docs/gmina-map.js.

    The whole block ships hidden and is revealed by the script, so a visitor
    without JavaScript sees no empty box and no caption about a missing map.
    """
    if bounds is None:
        return ''
    located = unit_schools[unit_schools['has_coordinates']]
    map_data = {
        'bounds': bounds,
        'schools': [
            {
                'place': int(school.place_in_unit),
                'name': school.name,
                'lat': school.lat,
                'lon': school.lon,
                'class_letter': school.class_letter,
                'colour': school.class_colour,
                'text_colour': school.class_text_colour,
                'score': format_score(school.score_composite_min),
                'rspo': int(school.rspo),
            }
            for school in located.itertuples()
        ],
    }
    # '</' must not appear inside a <script> block (a school name could hold it).
    map_json = json.dumps(map_data, ensure_ascii=False, separators=(',', ':')).replace(
        '</', '<\\/'
    )
    missing = len(unit_schools) - len(located)
    missing_note = ''
    if missing == 1:
        missing_note = (
            ' Jednej szkoły z tabeli nie ma na mapie — nie udało się ustalić jej położenia.'
        )
    elif missing > 1:
        missing_note = (
            f' {missing} szkół z tabeli nie ma na mapie — nie udało się ustalić ich położenia.'
        )
    return f"""      <div id="gmina-map-block" class="gmina-map-block" hidden>
        <div id="gmina-map" class="gmina-map" role="application"
             aria-label="Mapa szkół: {escape(unit.gmina)}"></div>
        <p class="note">Numer na mapie to „Lp.” z tabeli poniżej, kolor jak w kolumnie „Klasa”.{missing_note}
          <a href="{full_map_link(bounds)}">Otwórz pełną mapę w tym miejscu</a>.</p>
      </div>
      <script type="application/json" id="gmina-map-data">{map_json}</script>
"""


def render_pair_comparison_table(unit_schools: pd.DataFrame, voivodeship_means: pd.Series) -> str:
    """Comparison for a town-and-rural page: each gmina's own average, then both together."""
    groups = [
        ('Miasto', unit_schools[unit_schools['typ_gminy'] == TOWN_TYPE]),
        ('Gmina wiejska', unit_schools[unit_schools['typ_gminy'] == RURAL_TYPE]),
        ('Razem', unit_schools),
    ]
    header_cells = ''.join(
        f'<th scope="col" class="num">{label}<br>'
        f'<span class="of-total">{school_count_phrase(len(group))}</span></th>'
        for label, group in groups
    )
    rows = []
    for subject in ALL_SUBJECTS:
        voivodeship_mean = voivodeship_means[f'score_{subject}']
        cells = ''.join(
            f'<td class="num">{format_score(group[f"score_{subject}"].mean())}% '
            f'<span class="of-total">'
            f'{format_difference(group[f"score_{subject}"].mean() - voivodeship_mean)}</span></td>'
            for _, group in groups
        )
        rows.append(
            f'          <tr><th scope="row">{SUBJECT_LABELS[subject]}</th>{cells}'
            f'<td class="num">{format_score(voivodeship_mean)}%</td></tr>'
        )
    return f"""      <div class="table-wrap">
        <table class="comparison-table comparison-table-parts">
          <thead>
            <tr><th scope="col">Przedmiot</th>{header_cells}
              <th scope="col" class="num">Woje&shy;wództwo</th></tr>
          </thead>
          <tbody>
{chr(10).join(rows)}
          </tbody>
        </table>
      </div>"""


def render_comparison_table(unit_schools: pd.DataFrame, voivodeship_means: pd.Series) -> str:
    rows = []
    for subject in ALL_SUBJECTS:
        unit_mean = unit_schools[f'score_{subject}'].mean()
        voivodeship_mean = voivodeship_means[f'score_{subject}']
        rows.append(
            f'          <tr><th scope="row">{SUBJECT_LABELS[subject]}</th>'
            f'<td class="num">{format_score(unit_mean)}%</td>'
            f'<td class="num">{format_score(voivodeship_mean)}%</td>'
            f'<td class="num">{format_difference(unit_mean - voivodeship_mean)}</td></tr>'
        )
    return f"""      <div class="table-wrap">
        <table class="comparison-table">
          <thead>
            <tr><th scope="col">Przedmiot</th><th scope="col" class="num">Te szkoły</th>
              <th scope="col" class="num">Województwo</th>
              <th scope="col" class="num">Różnica<br>(pkt proc.)</th></tr>
          </thead>
          <tbody>
{chr(10).join(rows)}
          </tbody>
        </table>
      </div>"""


def render_school_cell(school) -> str:
    """Name (linked to the school's row in the ranking) with the address underneath."""
    address = escape(f'{school.miejscowosc}, {school.ulica_nr}')
    ownership = 'publiczna' if school.is_public == 'Tak' else 'niepubliczna'
    map_link = f' · <a href="../?school={school.rspo}">mapa</a>' if school.has_coordinates else ''
    # On a page holding a town and the rural gmina of the same name: which one.
    part = f' · {school.part_label}' if school.part_label else ''
    return (
        f'<a href="../ranking.html?school={school.rspo}">{escape(school.name)}</a>'
        f'<br><span class="school-details">{address}{part} · {ownership}{map_link}</span>'
    )


def render_warnings(school) -> str:
    marks = []
    if school.has_short_history:
        marks.append(
            '<span class="warn-icon" title="Mniej niż 3 lata danych — wynik mniej pewny.">⚠️</span>'
        )
    if school.is_volatile:
        marks.append(
            '<span class="warn-icon" title="Duże wahania między latami — wynik zależy od wyboru lat.">↕️</span>'
        )
    return (' ' + ' '.join(marks)) if marks else ''


def render_schools_table(unit_schools: pd.DataFrame, total_schools: int) -> str:
    rows = []
    for school in unit_schools.itertuples():
        subject_cells = ''.join(
            f'<td class="num">{format_score(getattr(school, f"score_{subject}"))}</td>'
            for subject in CORE_SUBJECTS
        )
        rows.append(
            f'          <tr><td class="num">{school.place_in_unit}</td>'
            f'<td>{render_school_cell(school)}</td>'
            f'{subject_cells}'
            f'<td class="num"><strong>{format_score(school.score_composite_min)}</strong></td>'
            f'<td class="class-cell"><span class="class-badge" '
            f'style="background:{school.class_colour};color:{school.class_text_colour}">'
            f'{school.class_letter}</span></td>'
            f'<td class="num">{school.voivodeship_rank}</td>'
            f'<td class="num">{school.n_years}{render_warnings(school)}</td></tr>'
        )
    return f"""      <div class="table-wrap">
        <table class="schools-table">
          <thead>
            <tr><th scope="col" class="num">Lp.</th><th scope="col">Szkoła</th>
              <th scope="col" class="num">Polski</th><th scope="col" class="num">Matematyka</th>
              <th scope="col" class="num">Angielski</th>
              <th scope="col" class="num">Najsłabszy<br>przedmiot</th>
              <th scope="col">Klasa</th>
              <th scope="col" class="num">Miejsce w woj.<br>(z {total_schools} szkół)</th>
              <th scope="col" class="num">Lat<br>danych</th></tr>
          </thead>
          <tbody>
{chr(10).join(rows)}
          </tbody>
        </table>
      </div>"""


def render_yearly_table(
    unit_schools: pd.DataFrame, unit_yearly: pd.DataFrame, years: list[int]
) -> str:
    """Place among the gmina's schools in each single year; '–' where a school has no result."""
    places = unit_yearly.pivot(index='rspo', columns='year', values='place_in_year')
    scores = unit_yearly.pivot(index='rspo', columns='year', values='score')
    schools_per_year = unit_yearly.groupby('year')['schools_in_year'].first()

    header_cells = ''.join(
        f'<th scope="col" class="num">{year}<br><span class="of-total">'
        f'{"z " + str(schools_per_year[year]) if year in schools_per_year.index else "brak"}'
        f'</span></th>'
        for year in years
    )
    rows = []
    for school in unit_schools.itertuples():
        year_cells = []
        for year in years:
            if year in places.columns and pd.notna(places.at[school.rspo, year]):
                year_cells.append(
                    f'<td class="num" title="najsłabszy przedmiot: '
                    f'{format_score(scores.at[school.rspo, year])}%">'
                    f'{int(places.at[school.rspo, year])}</td>'
                )
            else:
                year_cells.append('<td class="num no-data">–</td>')
        rows.append(
            f'          <tr><td>{escape(school.name)}</td>'
            f'<td class="num"><strong>{school.place_in_unit}</strong></td>'
            f'{"".join(year_cells)}</tr>'
        )
    return f"""      <div class="table-wrap">
        <table class="yearly-table">
          <thead>
            <tr><th scope="col">Szkoła</th>
              <th scope="col" class="num">Wszystkie<br>lata</th>{header_cells}</tr>
          </thead>
          <tbody>
{chr(10).join(rows)}
          </tbody>
        </table>
      </div>"""


def render_sibling_links(unit, units_with_pages: pd.DataFrame) -> str:
    """Other gminas of the same powiat that have a page (none for a city with powiat rights)."""
    siblings = units_with_pages[
        (units_with_pages['powiat'] == unit.powiat) & (units_with_pages['slug'] != unit.slug)
    ]
    if siblings.empty:
        return ''
    ordered = sorted(siblings.itertuples(), key=lambda sibling: polish_sort_key(sibling.gmina))
    links = ', '.join(
        f'<a href="{sibling.slug}.html">{escape(sibling.gmina)}</a>' for sibling in ordered
    )
    return f'        <li>{escape(unit.powiat_phrase.capitalize())} — inne gminy: {links}.</li>\n'


def render_gmina_page(
    unit,
    unit_schools: pd.DataFrame,
    unit_yearly: pd.DataFrame,
    units_with_pages: pd.DataFrame,
    voivodeship_means: pd.Series,
    years: list[int],
    total_schools: int,
) -> str:
    year_span = f'{years[0]}–{years[-1]}'
    title = f'Szkoły podstawowe {unit.display_name} — wyniki egzaminu ósmoklasisty'
    description = (
        f'{unit.display_name}: wyniki egzaminu ósmoklasisty {unit.school_count} szkół '
        f'podstawowych z lat {year_span} — polski, matematyka, angielski, miejsce '
        f'w województwie i kolejność szkół rok po roku.'
    )
    ranking_link = f'../ranking.html?q={quote(unit.gmina)}'
    # Explain only the marks that actually appear in this page's table.
    warning_notes = []
    if unit_schools['has_short_history'].any():
        warning_notes.append('⚠️ mniej niż 3 lata danych — wynik mniej pewny.')
    if unit_schools['is_volatile'].any():
        warning_notes.append('↕️ duże wahania między latami — wynik zależy od wyboru lat.')
    warning_legend = (
        f'      <p class="note">{" ".join(warning_notes)}</p>\n' if warning_notes else ''
    )
    bounds = map_bounds(unit_schools)
    with_map = bounds is not None

    if unit.is_town_and_rural_pair:
        comparison_table = render_pair_comparison_table(unit_schools, voivodeship_means)
        comparison_note = (
            ' Mniejszą czcionką — różnica względem województwa w punktach procentowych.'
        )
        coverage = (
            f'Strona obejmuje dwie gminy o tej samej nazwie: miasto {escape(unit.gmina)} '
            f'i gminę wiejską {escape(unit.gmina)} ({escape(unit.powiat_phrase)}). Pod nazwą '
            'każdej szkoły podano, do której z nich należy.'
        )
    else:
        comparison_table = render_comparison_table(unit_schools, voivodeship_means)
        comparison_note = ''
        coverage = (
            'Strona obejmuje szkoły, które w tych danych mają wpisaną gminę '
            f'„{escape(unit.gmina)}” ({escape(unit.powiat_phrase)}).'
        )

    return (
        render_head(title, description, f'{PAGES_URL}/{unit.slug}.html', with_map)
        + f"""
  <main>
    <p class="breadcrumb"><a href="./">Gminy</a> › {escape(unit.powiat_phrase)} › {escape(unit.gmina)}</p>
    <h1>Szkoły podstawowe — {escape(unit.gmina)}</h1>
    <p class="lead">Wyniki egzaminu ósmoklasisty {unit.school_count} szkół podstawowych
      ({escape(unit.location_phrase)}, województwo mazowieckie). Dane OKE Warszawa z lat {year_span}.</p>

    <section id="porownanie">
      <h2>Na tle województwa</h2>
{comparison_table}
      <p class="note">Średni wynik w procentach. Każda szkoła liczy się jednakowo, niezależnie
        od liczby uczniów; wynik szkoły to średnia ze wszystkich lat, w których ma dane.
        „Najsłabszy przedmiot” to najniższy z trzech wyników szkoły.{comparison_note}</p>
    </section>

    <section id="szkoly">
      <h2>Szkoły — średnia z lat {year_span}</h2>
{render_map_block(unit, unit_schools, bounds)}      <p>Kolejność według najsłabszego przedmiotu, tak jak w domyślnym widoku mapy
        i rankingu. Nazwa szkoły prowadzi do jej wiersza w rankingu, gdzie są szczegóły
        i wykresy rok po roku.</p>
{render_schools_table(unit_schools, total_schools)}
      <p class="note">Klasa: <strong>A</strong> — powyżej średniej województwa,
        <strong>B</strong> — w okolicy średniej, <strong>C</strong> — poniżej średniej.
        W klasach A i C kolor jest tym mocniejszy, im dalej od średniej
        (<a href="../about.html#colour">jak wyznaczamy klasy i kolory</a>).</p>
{warning_legend}    </section>

    <section id="zobacz-tez">
      <h2>Zobacz też</h2>
      <ul>
        <li><a href="{escape(ranking_link)}">Te szkoły w rankingu</a> — z wyborem metryki,
          przedmiotu i lat.</li>
        <li><a href="{full_map_link(bounds)}">Te szkoły na pełnej mapie</a> — razem
          z sąsiednimi gminami.</li>
{render_sibling_links(unit, units_with_pages)}        <li><a href="./">Wszystkie gminy</a>.</li>
      </ul>
    </section>

    <section id="rok-po-roku">
      <h2>Kolejność szkół rok po roku</h2>
      <p>Które miejsce wśród szkół z tej strony zajęłaby każda szkoła, gdyby liczyć tylko
        jeden rok (według najsłabszego przedmiotu). Pod rokiem — ile szkół miało wtedy
        wynik. Kolumna „Wszystkie lata” powtarza kolejność z tabeli powyżej.</p>
{render_yearly_table(unit_schools, unit_yearly, years)}
      <p class="note">Wynik z jednego roku opiera się na jednym roczniku uczniów.
        O tym, jak bardzo wyniki zmieniają się między latami:
        <a href="../about.html#stability">Stabilność i niepewność</a>.</p>
    </section>

    <section id="o-danych">
      <h2>Skąd te liczby</h2>
      <p>Wyniki pochodzą z arkuszy publikowanych przez OKE Warszawa. {coverage}</p>
      <p>Wyniki egzaminu opisują osiągnięcia uczniów; nie mówią, dlaczego szkoły się różnią.
        Więcej: <a href="../about.html#caveat">Czego dane nie mówią</a> i
        <a href="../about.html#metrics">jak liczone są wyniki</a>.</p>
    </section>
  </main>
"""
        + render_foot(with_map)
    )


def render_index_page(units_with_pages: pd.DataFrame, years: list[int]) -> str:
    year_span = f'{years[0]}–{years[-1]}'
    title = 'Szkoły podstawowe według gmin — województwo mazowieckie'
    description = (
        f'Wyniki egzaminu ósmoklasisty szkół podstawowych w {len(units_with_pages)} gminach '
        f'województwa mazowieckiego, lata {year_span}: lista gmin według powiatów.'
    )
    # Cities with powiat rights first, then the powiats alphabetically.
    city_units = units_with_pages[units_with_pages['is_city_county']]
    other_units = units_with_pages[~units_with_pages['is_city_county']]

    def render_links(group: pd.DataFrame) -> str:
        ordered = sorted(group.itertuples(), key=lambda unit: polish_sort_key(unit.gmina))
        return '\n'.join(
            f'          <li><a href="{unit.slug}.html">{escape(unit.gmina)}</a> '
            f'<span class="of-total">({unit.school_count})</span></li>'
            for unit in ordered
        )

    sections = [
        f"""      <section>
        <h2>Miasta na prawach powiatu</h2>
        <ul class="gmina-list">
{render_links(city_units)}
        </ul>
      </section>"""
    ]
    for powiat in sorted(other_units['powiat'].unique(), key=polish_sort_key):
        group = other_units[other_units['powiat'] == powiat]
        sections.append(
            f"""      <section>
        <h2>Powiat {escape(powiat.lower())}</h2>
        <ul class="gmina-list">
{render_links(group)}
        </ul>
      </section>"""
        )

    return (
        render_head(title, description, f'{PAGES_URL}/', with_map=False)
        + f"""
  <main>
    <h1>Szkoły podstawowe według gmin</h1>
    <p class="lead">Wyniki egzaminu ósmoklasisty z lat {year_span}, osobna strona dla każdej
      gminy województwa mazowieckiego, w której są co najmniej {MINIMUM_SCHOOLS_PER_PAGE} szkoły
      z wynikami. W nawiasie liczba szkół.</p>
    <p class="note">Szkoły z pozostałych gmin są na <a href="../">mapie</a>
      i w <a href="../ranking.html">rankingu</a>.</p>
{chr(10).join(sections)}
  </main>
"""
        + render_foot(with_map=False)
    )


def render_sitemap(page_slugs: list[str]) -> str:
    urls = [*MAIN_PAGE_URLS, f'{PAGES_URL}/', *(f'{PAGES_URL}/{slug}.html' for slug in page_slugs)]
    lines = '\n'.join(f'  <url><loc>{url}</loc></url>' for url in urls)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- Written by scripts/make_gmina_pages.py: the three main pages, the gmina
     index and every gmina page, at their canonical addresses. help.html and
     methodology.html are redirect stubs and are left out on purpose.
     No <lastmod>: Google trusts it only when it is kept accurate. -->
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{lines}
</urlset>
"""


# ----------------------------------------------------------------------------
# Writing


def write_if_changed(path: Path, content: str) -> bool:
    if path.exists() and path.read_text(encoding='utf-8') == content:
        return False
    path.write_text(content, encoding='utf-8')
    return True


def report_stale_pages(pages_directory: Path, expected_names: set[str]) -> None:
    stale = sorted(
        path.name for path in pages_directory.glob('*.html') if path.name not in expected_names
    )
    if stale:
        print(
            f'WARNING: {len(stale)} pages on disk are no longer generated (not deleted — '
            f'remove or redirect them by hand): {", ".join(stale)}'
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--output-dir', type=Path, default=PAGES_DIRECTORY)
    parser.add_argument(
        '--no-sitemap', action='store_true', help='do not rewrite docs/sitemap.xml'
    )
    arguments = parser.parse_args()

    check_colour_rule(APP_JS_PATH)
    schools, metadata = load_schools(BASE_JSON_PATH)
    check_administrative_spelling(schools)
    years = metadata['years_in_data']
    single_year, leave_one_out_range = load_year_views(
        BASE_JSON_PATH.with_name(f'schools-{PAGE_METRIC}.json'), schools
    )
    assert sorted(single_year['year'].unique()) == years, 'years differ between the two exports'

    voivodeship_means = check_voivodeship_reference(schools, metadata)
    schools = add_page_columns(schools, leave_one_out_range, metadata)
    yearly = rank_within_unit_per_year(single_year, schools)
    units = build_units(schools)
    schools = add_part_labels(schools, units)
    units_with_pages = units[units['has_page']]

    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    schools_by_unit = schools.sort_values(['place_in_unit', 'voivodeship_rank', 'name']).groupby(
        ['powiat', 'gmina']
    )
    yearly_by_unit = yearly.groupby(['powiat', 'gmina'])
    for unit in units_with_pages.itertuples():
        unit_key = (unit.powiat, unit.gmina)
        page = render_gmina_page(
            unit,
            schools_by_unit.get_group(unit_key),
            yearly_by_unit.get_group(unit_key),
            units_with_pages,
            voivodeship_means,
            years,
            total_schools=len(schools),
        )
        written += write_if_changed(arguments.output_dir / f'{unit.slug}.html', page)

    written += write_if_changed(
        arguments.output_dir / 'index.html', render_index_page(units_with_pages, years)
    )
    expected_names = {f'{slug}.html' for slug in units_with_pages['slug']} | {'index.html'}
    report_stale_pages(arguments.output_dir, expected_names)
    print(
        f'{len(expected_names)} pages in {arguments.output_dir} '
        f'({written} written, {len(expected_names) - written} unchanged)'
    )

    if arguments.no_sitemap:
        print('sitemap.xml left alone (--no-sitemap)')
    else:
        page_slugs = sorted(units_with_pages['slug'])
        changed = write_if_changed(SITEMAP_PATH, render_sitemap(page_slugs))
        print(
            f'sitemap.xml: {len(page_slugs) + len(MAIN_PAGE_URLS) + 1} addresses '
            f'({"rewritten" if changed else "unchanged"})'
        )


if __name__ == '__main__':
    main()
