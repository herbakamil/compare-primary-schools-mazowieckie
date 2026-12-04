#!/usr/bin/env python3
"""Draw the link-preview image (Open Graph card) for the site.

Facebook, LinkedIn, WhatsApp, Slack and others show this picture next to a
shared link. The three pages reference it as `og:image`; the address must be
absolute, so the file name below is part of the public contract.

The card is drawn from the same data the map shows: one dot per school with
coordinates, coloured by the app's opening view (metric `mean`, subject
`composite_min`) with the map's own class rule (centre ± 0.33σ, both taken from
the export's metadata). No basemap is drawn, so the picture needs no tile
provider and no attribution line.

The texts on the card repeat the claims made in the `<meta name="description">`
tags of docs/*.html ("ponad 1700 szkół", "od 2021 roku"). The assertions below
fail when the data stops supporting them — that is the reminder to update the
card and the descriptions together.

Usage
  uv run python scripts/make_og_image.py
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use('Agg')

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
BASE_JSON_PATH = REPOSITORY_ROOT / 'docs' / 'data' / 'schools-base.json'
OUTPUT_PATH = REPOSITORY_ROOT / 'docs' / 'og-image.png'

# The size every large link preview expects (1.91:1).
IMAGE_WIDTH_PIXELS = 1200
IMAGE_HEIGHT_PIXELS = 630
DOTS_PER_INCH = 100

# The view the app opens on (DEFAULTS in docs/app.js) and the map's class rule
# (CLASS_BOUND in docs/app.js). Kept in step by hand: both are one-line constants.
CARD_METRIC = 'mean'
CARD_SUBJECT = 'composite_min'
CLASS_BOUNDARY_SIGMAS = 0.33

# Flat class colours of the map (CLAUDE.md, "Colour scale"). The yellow is
# darkened from the map's #fde08a: on the map a dot sits on a grey basemap with
# an outline, here it sits bare on white and the pale yellow disappears.
COLOUR_ABOVE = '#1a9850'
COLOUR_AROUND = '#e9b730'
COLOUR_BELOW = '#d6604d'

TEXT_COLOUR = '#222222'
MUTED_TEXT_COLOUR = '#666666'
BACKGROUND_COLOUR = '#ffffff'

# Claims printed on the card, checked against the data in `check_card_claims`.
CLAIMED_MINIMUM_SCHOOLS = 1700
CLAIMED_FIRST_YEAR = 2021

# DejaVu Sans ships with matplotlib, so the card renders identically on any
# machine; it also covers the Polish diacritics.
FONT_FAMILY = 'DejaVu Sans'


def load_school_points(base_json_path: Path) -> tuple[pd.DataFrame, dict]:
    """Return one row per school (rspo, lat, lon, score) and the export metadata."""
    payload = json.loads(base_json_path.read_text(encoding='utf-8'))
    schools = pd.DataFrame(
        {
            'rspo': [school['rspo'] for school in payload['schools']],
            'lat': [school['lat'] for school in payload['schools']],
            'lon': [school['lon'] for school in payload['schools']],
            'score': [
                school['scores'][CARD_METRIC][CARD_SUBJECT]['score']
                for school in payload['schools']
            ],
        }
    )
    assert schools['rspo'].is_unique, 'rspo repeats in schools-base.json'
    assert schools['score'].notna().all(), (
        f'{schools["score"].isna().sum()} schools have no {CARD_METRIC}/{CARD_SUBJECT} base score'
    )
    assert (schools['lat'].isna() == schools['lon'].isna()).all(), (
        'a school has only one of lat/lon'
    )
    return schools, payload['metadata']


def check_card_claims(schools: pd.DataFrame, metadata: dict) -> None:
    """Fail when the data no longer supports the texts printed on the card."""
    stale_text_hint = 'update the card texts here and the meta descriptions in docs/*.html'
    assert len(schools) > CLAIMED_MINIMUM_SCHOOLS, (
        f'only {len(schools)} schools in the export — the card says '
        f"'ponad {CLAIMED_MINIMUM_SCHOOLS}'; {stale_text_hint}"
    )
    assert metadata['years_in_data'][0] == CLAIMED_FIRST_YEAR, (
        f'data starts in {metadata["years_in_data"][0]} — the card says '
        f"'od {CLAIMED_FIRST_YEAR} roku'; {stale_text_hint}"
    )


def drop_schools_without_coordinates(schools: pd.DataFrame) -> pd.DataFrame:
    """Schools the geocoder could not place are off the map, so off the card too."""
    has_coordinates = schools['lat'].notna()
    dropped = int((~has_coordinates).sum())
    if dropped > 0:
        print(f'Dropped {dropped} schools without coordinates (not on the map either)')
    return schools[has_coordinates].copy()


def assign_class_colours(schools: pd.DataFrame, metadata: dict) -> pd.Series:
    """Colour per school by the map's rule: above / around / below centre ± 0.33σ."""
    centre = metadata['sigma_centre'][CARD_METRIC][CARD_SUBJECT]
    sigma = metadata['sigma'][CARD_METRIC][CARD_SUBJECT]
    upper_boundary = centre + CLASS_BOUNDARY_SIGMAS * sigma
    lower_boundary = centre - CLASS_BOUNDARY_SIGMAS * sigma
    colours = pd.Series(COLOUR_AROUND, index=schools.index)
    colours[schools['score'] > upper_boundary] = COLOUR_ABOVE
    colours[schools['score'] < lower_boundary] = COLOUR_BELOW
    print('Dots per class colour:', colours.value_counts().to_dict())
    return colours


def draw_dot_map(axes: plt.Axes, schools: pd.DataFrame, colours: pd.Series) -> None:
    """Scatter the schools so that the dots themselves outline the voivodeship."""
    # Equirectangular projection: shrinking longitude by cos(latitude) keeps the
    # east-west and north-south scales equal at the latitude of the voivodeship.
    projected_x = schools['lon'] * np.cos(np.deg2rad(schools['lat'].mean()))
    # Dense areas (Warsaw) overlap heavily, and whichever class is drawn last
    # would paint them its colour. A fixed-seed shuffle makes the drawing order
    # independent of the class and the picture identical from run to run.
    drawing_order = np.random.default_rng(seed=0).permutation(len(schools))
    axes.scatter(
        projected_x.to_numpy()[drawing_order],
        schools['lat'].to_numpy()[drawing_order],
        c=colours.to_numpy()[drawing_order],
        s=20,
        alpha=0.85,
        linewidths=0,
    )
    axes.set_aspect('equal')
    axes.axis('off')


def draw_texts(figure: plt.Figure) -> None:
    """Title, subtitle, colour legend and the site address — left half of the card."""
    left_edge = 0.055
    figure.text(
        left_edge, 0.79, 'Szkoły podstawowe', fontsize=38, fontweight='bold', color=TEXT_COLOUR
    )
    figure.text(
        left_edge,
        0.695,
        'województwo mazowieckie',
        fontsize=27,
        fontweight='bold',
        color=TEXT_COLOUR,
    )
    figure.text(left_edge, 0.565, 'Mapa i ranking wyników', fontsize=23, color=TEXT_COLOUR)
    figure.text(left_edge, 0.495, 'egzaminu ósmoklasisty', fontsize=23, color=TEXT_COLOUR)
    figure.text(
        left_edge,
        0.395,
        f'ponad {CLAIMED_MINIMUM_SCHOOLS} szkół · wyniki od {CLAIMED_FIRST_YEAR} roku',
        fontsize=17,
        color=MUTED_TEXT_COLOUR,
    )

    # Neutral legend wording, the same as on the map (above / around / below
    # average), never "good / weak".
    legend_entries = [
        (COLOUR_ABOVE, 'powyżej średniej'),
        (COLOUR_AROUND, 'w okolicy średniej'),
        (COLOUR_BELOW, 'poniżej średniej'),
    ]
    for line_number, (colour, label) in enumerate(legend_entries):
        line_y = 0.295 - 0.055 * line_number
        figure.text(left_edge, line_y, '●', fontsize=17, color=colour)
        figure.text(left_edge + 0.026, line_y, label, fontsize=15, color=TEXT_COLOUR)

    figure.text(
        left_edge,
        0.085,
        'szkolypodstawowemazowieckie.pl',
        fontsize=17,
        fontweight='bold',
        color=TEXT_COLOUR,
    )


def main() -> None:
    plt.rcParams['font.family'] = FONT_FAMILY
    schools, metadata = load_school_points(BASE_JSON_PATH)
    check_card_claims(schools, metadata)
    schools = drop_schools_without_coordinates(schools)
    colours = assign_class_colours(schools, metadata)

    figure = plt.figure(
        figsize=(IMAGE_WIDTH_PIXELS / DOTS_PER_INCH, IMAGE_HEIGHT_PIXELS / DOTS_PER_INCH),
        dpi=DOTS_PER_INCH,
        facecolor=BACKGROUND_COLOUR,
    )
    # Map on the right: [left, bottom, width, height] in figure fractions. The
    # voivodeship is taller than wide, so the box is filled top to bottom and
    # the map is pushed against its right edge (anchor "E") — that keeps the
    # western dots clear of the title.
    map_axes = figure.add_axes([0.50, 0.05, 0.47, 0.90], anchor='E')
    draw_dot_map(map_axes, schools, colours)
    draw_texts(figure)

    figure.savefig(OUTPUT_PATH, dpi=DOTS_PER_INCH, facecolor=BACKGROUND_COLOUR)
    plt.close(figure)
    print(
        f'Wrote {OUTPUT_PATH.relative_to(REPOSITORY_ROOT)} '
        f'({OUTPUT_PATH.stat().st_size / 1024:.0f} KB, {len(schools)} dots)'
    )


if __name__ == '__main__':
    main()
