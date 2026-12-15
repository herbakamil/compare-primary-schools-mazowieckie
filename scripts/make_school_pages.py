"""Generate the static school pages (docs/szkoly/<rspo>.html) from the JSON exports.

One page per school, for the search that names a school ("SP 114 Warszawa
wyniki"). A page shows, in this order: the two reliability warnings of the app;
the school's average results in the three subjects, each with its class; its
place in the voivodeship and among the schools of its gmina or district; the
five nearest schools with their results; the results year by year. Links sit
where the thing they lead to is mentioned (the place in the ranking, the gmina's
schools, the full map under the small one) — there is no separate list of links.
Text and tables are plain HTML; JavaScript adds the visit counter and a small map.

The address is the RSPO number, because it is the one thing about a school that
does not change: a page keeps its address when the school is renamed.

The page uses a readable form of the school's name. OKE writes every name in
capitals; `readable_name` turns it into ordinary Polish capitalisation. A short
form ("SP nr 114") would be ambiguous — Warsaw alone has a public and a private
"nr 114" — so the title carries the whole name.

"Nearest" means straight-line distance between the positions in the export, the
five closest other schools, across gmina and district borders. A school without
a position has no such section and is nobody's neighbour.

This module is not run on its own: scripts/make_static_pages.py calls
`write_school_pages` after the gmina pages, with the same prepared data. The
data preparation, the colour rule, the readable names and the page furniture
come from scripts/make_gmina_pages.py.
"""

from __future__ import annotations

import json
from pathlib import Path

import make_gmina_pages as pages
import numpy as np
import pandas as pd

SCHOOL_PAGES_DIRECTORY = pages.DOCS_DIRECTORY / 'szkoly'
SCHOOL_PAGES_URL = f'{pages.SITE_URL}/szkoly'
GMINA_PAGES_HREF = '../gminy'

NEAREST_SCHOOLS_COUNT = 5
EARTH_RADIUS_KM = 6371.0

# ----------------------------------------------------------------------------
# Data specific to school pages


def load_school_views(metric_json_path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per-year results of every school in every subject, and the leave-one-out ranks.

    Returns (yearly, leave_one_out):
      yearly         one row per (rspo, year, subject): score and voivodeship rank
                     of the single-year view;
      leave_one_out  one row per (rspo, excluded_year): voivodeship rank of the
                     composite with that year left out (absent for schools with
                     a single year).
    """
    payload = json.loads(metric_json_path.read_text(encoding='utf-8'))
    assert payload['metadata']['metric'] == pages.PAGE_METRIC, payload['metadata']['metric']
    yearly_records = []
    leave_one_out_records = []
    for rspo_text, subjects in payload['schools'].items():
        for subject in pages.ALL_SUBJECTS:
            for year_text, view in subjects[subject]['single_year'].items():
                yearly_records.append(
                    (int(rspo_text), int(year_text), subject, view['score'], view['rank'])
                )
        composite_views = subjects[pages.COMPOSITE_SUBJECT]
        # Present only for schools with at least two years (see make_gmina_pages).
        if 'loo' not in composite_views:
            continue
        for year_text, view in composite_views['loo'].items():
            leave_one_out_records.append((int(rspo_text), int(year_text), view['rank']))
    yearly = pd.DataFrame(yearly_records, columns=['rspo', 'year', 'subject', 'score', 'rank'])
    leave_one_out = pd.DataFrame(leave_one_out_records, columns=['rspo', 'excluded_year', 'rank'])
    assert yearly[['score', 'rank']].notna().all().all(), (
        'a single-year view lacks a score or rank'
    )
    return yearly, leave_one_out


def find_nearest_schools(schools: pd.DataFrame, count: int) -> pd.DataFrame:
    """For every school with a position, its `count` nearest other schools by straight-line distance.

    Returns one row per (rspo, neighbour): neighbour_rspo, distance_km, order
    (1 = nearest). Equal distances are ordered by RSPO, so the result is the
    same from run to run.
    """
    located = schools[schools['has_coordinates']].sort_values('rspo').reset_index(drop=True)
    latitude = np.deg2rad(located['lat'].to_numpy())
    longitude = np.deg2rad(located['lon'].to_numpy())
    # Haversine distance between every pair: about 3 million pairs, one matrix.
    latitude_difference = latitude[:, None] - latitude[None, :]
    longitude_difference = longitude[:, None] - longitude[None, :]
    haversine = (
        np.sin(latitude_difference / 2) ** 2
        + np.cos(latitude)[:, None]
        * np.cos(latitude)[None, :]
        * np.sin(longitude_difference / 2) ** 2
    )
    distance_km = 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(haversine))
    np.fill_diagonal(distance_km, np.inf)  # a school is not its own neighbour

    # Rows are in RSPO order and the sort is stable, so ties go to the lower RSPO.
    nearest_positions = np.argsort(distance_km, axis=1, kind='stable')[:, :count]
    school_positions = np.repeat(np.arange(len(located)), count)
    neighbour_positions = nearest_positions.ravel()
    nearest = pd.DataFrame(
        {
            'rspo': located['rspo'].to_numpy()[school_positions],
            'neighbour_rspo': located['rspo'].to_numpy()[neighbour_positions],
            'distance_km': distance_km[school_positions, neighbour_positions],
            'order': np.tile(np.arange(1, count + 1), len(located)),
        }
    )
    assert len(located) > count, 'fewer located schools than neighbours asked for'
    assert np.isfinite(nearest['distance_km']).all()
    return nearest


def closest_page_of_each_school(data: pages.PageData) -> pd.DataFrame:
    """The gmina page and, for Warsaw, the district page of every school — with its place there.

    One row per (rspo, page): slug, kind ('gmina' / 'district'), label, has_page,
    place_in_unit and the number of schools on the page.
    """
    memberships = data.page_schools[['rspo', 'slug', 'place_in_unit']].merge(
        data.units[['slug', 'kind', 'label', 'has_page', 'school_count']],
        on='slug',
        how='left',
        validate='many_to_one',
    )
    assert memberships['kind'].notna().all(), 'a page membership matches no unit'
    return memberships


# ----------------------------------------------------------------------------
# HTML


def format_distance(distance_km: float) -> str:
    """'350 m' below one kilometre, otherwise kilometres with one decimal and a comma."""
    if distance_km < 1:
        return f'{round(distance_km * 1000 / 10) * 10} m'
    return f'{distance_km:.1f}'.replace('.', ',') + ' km'


def year_span_phrase(years: list[int]) -> str:
    """'z lat 2021–2026', 'z lat 2022, 2024 i 2026' (gaps), 'z roku 2021'."""
    if len(years) == 1:
        return f'z roku {years[0]}'
    if years == list(range(years[0], years[-1] + 1)):
        return f'z lat {years[0]}–{years[-1]}'
    return 'z lat ' + ', '.join(str(year) for year in years[:-1]) + f' i {years[-1]}'


def class_badge(school, subject: str = pages.COMPOSITE_SUBJECT) -> str:
    """The school's class in one subject (by default the composite), as a coloured letter."""
    background = getattr(school, f'class_colour_{subject}')
    text_colour = getattr(school, f'class_text_colour_{subject}')
    letter = getattr(school, f'class_letter_{subject}')
    return (
        f'<span class="class-badge" style="background:{background};color:{text_colour}">'
        f'{letter}</span>'
    )


def render_warning_box(school, school_years: list[int]) -> str:
    """The app's two reliability warnings, as sentences, above everything else."""
    notes = []
    if school.has_short_history:
        notes.append(
            f'Ta szkoła ma wyniki tylko {year_span_phrase(school_years)}. Jej wynik jest mniej '
            'pewny niż wynik szkół z dłuższą historią.'
        )
    if school.is_volatile:
        notes.append(
            'Wyniki tej szkoły mocno wahają się między latami — jej miejsce zależy od tego, '
            'które lata wziąć pod uwagę.'
        )
    if not notes:
        return ''
    paragraphs = '\n'.join(f'      <p>⚠️ {note}</p>' for note in notes)
    return f'    <div class="notice">\n{paragraphs}\n    </div>\n'


def render_results_table(
    school, unit_label: str, unit_schools: pd.DataFrame | None, voivodeship_means
) -> str:
    """Average results: the school, the schools of its gmina or district, the voivodeship."""
    unit_header = (
        f'<th scope="col" class="num">{pages.escape(unit_label)}<br>'
        f'<span class="of-total">{pages.school_count_phrase(len(unit_schools))}</span></th>'
        if unit_schools is not None
        else ''
    )
    rows = []
    for subject in pages.ALL_SUBJECTS:
        score = getattr(school, f'score_{subject}')
        is_composite = subject == pages.COMPOSITE_SUBJECT
        formatted_score = f'{pages.format_score(score)}%'
        school_cell = (
            f'<strong>{formatted_score}</strong>' if is_composite else formatted_score
        ) + f' {class_badge(school, subject)}'
        unit_cell = (
            f'<td class="num">{pages.format_score(unit_schools[f"score_{subject}"].mean())}%</td>'
            if unit_schools is not None
            else ''
        )
        rows.append(
            f'          <tr><th scope="row">{pages.SUBJECT_LABELS[subject]}</th>'
            f'<td class="num">{school_cell}</td>{unit_cell}'
            f'<td class="num">{pages.format_score(voivodeship_means[f"score_{subject}"])}%</td></tr>'
        )
    return f"""      <div class="table-wrap">
        <table class="comparison-table">
          <thead>
            <tr><th scope="col">Przedmiot</th><th scope="col" class="num">Ta szkoła</th>{unit_header}
              <th scope="col" class="num">Województwo</th></tr>
          </thead>
          <tbody>
{chr(10).join(rows)}
          </tbody>
        </table>
      </div>"""


def render_places_list(
    school, memberships: pd.DataFrame, leave_one_out_ranks: pd.Series, total_schools: int
) -> str:
    """Where the school stands: in the voivodeship (with its leave-one-out range), in its gmina, in its district."""
    items = [
        (
            f'W województwie: <strong>{school.voivodeship_rank}</strong> z {total_schools} szkół — '
            f'<a href="../ranking.html?school={school.rspo}">zobacz w rankingu</a>.'
        )
    ]
    if not leave_one_out_ranks.empty:
        items.append(
            'Gdy pominąć którykolwiek jeden rok, miejsce w województwie wychodzi od '
            f'{int(leave_one_out_ranks.min())} do {int(leave_one_out_ranks.max())}.'
        )
    # District first (the closer comparison), then the gmina.
    for page in memberships.sort_values('kind').itertuples():
        where = (
            f'W dzielnicy {page.label}' if page.kind == 'district' else f'W gminie {page.label}'
        )
        place = f'<strong>{page.place_in_unit}</strong> z {page.school_count}'
        if page.has_page:
            items.append(
                f'{pages.escape(where)}: {place} — <a href="{GMINA_PAGES_HREF}/{page.slug}.html">'
                'wszystkie szkoły</a>.'
            )
        else:
            items.append(f'{pages.escape(where)}: {place}.')
    return (
        '      <ul>\n' + '\n'.join(f'        <li>{item}</li>' for item in items) + '\n      </ul>'
    )


def render_yearly_table(school_yearly: pd.DataFrame, schools_per_year: pd.Series) -> str:
    """One row per year: the three subjects, the weakest one and the place in the voivodeship that year."""
    scores = school_yearly.pivot(index='year', columns='subject', values='score')
    composite_rank = school_yearly[school_yearly['subject'] == pages.COMPOSITE_SUBJECT].set_index(
        'year'
    )['rank']
    rows = []
    for year in scores.index:
        subject_cells = ''.join(
            f'<td class="num">{pages.format_score(scores.at[year, subject])}%</td>'
            for subject in pages.CORE_SUBJECTS
        )
        rows.append(
            f'          <tr><th scope="row">{year}</th>{subject_cells}'
            f'<td class="num"><strong>{pages.format_score(scores.at[year, pages.COMPOSITE_SUBJECT])}%'
            f'</strong></td>'
            f'<td class="num">{int(composite_rank[year])} '
            f'<span class="of-total">z {schools_per_year[year]}</span></td></tr>'
        )
    return f"""      <div class="table-wrap">
        <table class="yearly-table">
          <thead>
            <tr><th scope="col">Rok</th><th scope="col" class="num">Polski</th>
              <th scope="col" class="num">Matematyka</th><th scope="col" class="num">Angielski</th>
              <th scope="col" class="num">Najsłabszy<br>przedmiot</th>
              <th scope="col" class="num">Miejsce<br>w woj.</th></tr>
          </thead>
          <tbody>
{chr(10).join(rows)}
          </tbody>
        </table>
      </div>"""


def render_neighbours_section(school, neighbours: pd.DataFrame, total_schools: int) -> str:
    """Map and table of the nearest schools; a plain sentence when the school has no position."""
    if not school.has_coordinates:
        return """    <section id="okolica">
      <h2>Najbliższe szkoły</h2>
      <p>Nie udało się ustalić położenia tej szkoły, więc nie ma jej na mapie i nie możemy
        wskazać szkół w jej pobliżu.</p>
    </section>
"""
    # Points for docs/gmina-map.js: the school itself first (drawn on top, marked
    # with a star), then its neighbours numbered as in the table.
    points = [
        {
            'label': '★',
            'emphasis': True,
            'name': school.readable_name,
            'lat': school.lat,
            'lon': school.lon,
            'class_letter': school.class_letter,
            'colour': school.class_colour,
            'text_colour': school.class_text_colour,
            'score': pages.format_score(school.score_composite_min),
        }
    ]
    rows = []
    for neighbour in neighbours.itertuples():
        points.append(
            {
                'label': str(neighbour.order),
                'name': neighbour.readable_name,
                'lat': neighbour.lat,
                'lon': neighbour.lon,
                'class_letter': neighbour.class_letter,
                'colour': neighbour.class_colour,
                'text_colour': neighbour.class_text_colour,
                'score': pages.format_score(neighbour.score_composite_min),
                'href': f'{neighbour.neighbour_rspo}.html',
                'link_text': 'Strona tej szkoły',
            }
        )
        ownership = 'publiczna' if neighbour.is_public == 'Tak' else 'niepubliczna'
        address = pages.escape(f'{neighbour.miejscowosc}, {neighbour.ulica_nr}')
        rows.append(
            f'          <tr><td class="num">{neighbour.order}</td>'
            f'<td><a href="{neighbour.neighbour_rspo}.html">{pages.escape(neighbour.readable_name)}</a>'
            f'<br><span class="school-details">{address} · {ownership}</span></td>'
            f'<td class="num">{format_distance(neighbour.distance_km)}</td>'
            f'<td class="num"><strong>{pages.format_score(neighbour.score_composite_min)}%</strong></td>'
            f'<td class="class-cell">{class_badge(neighbour)}</td>'
            f'<td class="num">{neighbour.voivodeship_rank}</td></tr>'
        )
    latitudes = [point['lat'] for point in points]
    longitudes = [point['lon'] for point in points]
    map_data = {
        'bounds': [[min(latitudes), min(longitudes)], [max(latitudes), max(longitudes)]],
        'schools': points,
    }
    map_json = json.dumps(map_data, ensure_ascii=False, separators=(',', ':')).replace(
        '</', '<\\/'
    )
    return f"""    <section id="okolica">
      <h2>Najbliższe szkoły</h2>
      <div id="gmina-map-block" class="gmina-map-block" hidden>
        <div id="gmina-map" class="gmina-map" role="application"
             aria-label="Mapa: {pages.escape(school.readable_name)} i najbliższe szkoły"></div>
        <p class="note">★ to ta szkoła, numery to kolumna „Lp.” w tabeli poniżej; kolor oznacza klasę.
          <a href="../?school={school.rspo}">Otwórz pełną mapę w tym miejscu</a>.</p>
      </div>
      <script type="application/json" id="gmina-map-data">{map_json}</script>
      <div class="table-wrap">
        <table class="schools-table">
          <thead>
            <tr><th scope="col" class="num">Lp.</th><th scope="col">Szkoła</th>
              <th scope="col" class="num">Odległość<br>w linii prostej</th>
              <th scope="col" class="num">Najsłabszy<br>przedmiot</th><th scope="col">Klasa</th>
              <th scope="col" class="num">Miejsce w woj.<br>(z {total_schools} szkół)</th></tr>
          </thead>
          <tbody>
{chr(10).join(rows)}
          </tbody>
        </table>
      </div>
      <p class="note">Klasa: <strong>A</strong> — powyżej średniej województwa,
        <strong>B</strong> — w okolicy średniej, <strong>C</strong> — poniżej średniej; im dalej
        od średniej, tym mocniejszy kolor.</p>
    </section>
"""


def render_school_page(
    school,
    school_years: list[int],
    memberships: pd.DataFrame,
    unit_schools_by_slug,
    school_yearly: pd.DataFrame,
    schools_per_year: pd.Series,
    leave_one_out_ranks: pd.Series,
    neighbours: pd.DataFrame,
    voivodeship_means: pd.Series,
    total_schools: int,
) -> str:
    years_phrase = year_span_phrase(school_years)
    title = f'{school.readable_name}, {school.miejscowosc} — wyniki egzaminu ósmoklasisty'
    description = (
        f'{school.readable_name} ({school.miejscowosc}, {school.ulica_nr}): wyniki egzaminu '
        f'ósmoklasisty {years_phrase} — polski, matematyka, angielski, miejsce w województwie '
        'i w gminie, najbliższe szkoły.'
    )

    # The comparison column and the breadcrumb use the page closest to the school:
    # its district's when there is one, otherwise its gmina's.
    pages_of_school = memberships[memberships['has_page']].sort_values('kind')
    gmina_page = memberships[memberships['kind'] == 'gmina'].iloc[0]
    breadcrumb_parts = ['<a href="../gminy/">Gminy</a>']
    for page in memberships.sort_values(
        'kind', ascending=False
    ).itertuples():  # gmina, then district
        breadcrumb_parts.append(
            f'<a href="{GMINA_PAGES_HREF}/{page.slug}.html">{pages.escape(page.label)}</a>'
            if page.has_page
            else pages.escape(page.label)
        )
    if pages_of_school.empty:
        unit_label, unit_schools = '', None
    else:
        closest = pages_of_school.iloc[0]
        unit_label = 'Dzielnica' if closest['kind'] == 'district' else 'Gmina'
        unit_schools = unit_schools_by_slug.get_group(closest['slug'])

    ownership = 'publiczna' if school.is_public == 'Tak' else 'niepubliczna'
    district = f', dzielnica {school.dzielnica}' if pd.notna(school.dzielnica) else ''
    with_map = bool(school.has_coordinates)

    return (
        pages.render_head(
            title,
            description,
            f'{SCHOOL_PAGES_URL}/{school.rspo}.html',
            with_map,
            gmina_index_href=f'{GMINA_PAGES_HREF}/',
        )
        + f"""
  <main>
    <p class="breadcrumb">{' › '.join(breadcrumb_parts)}</p>
    <h1>{pages.escape(school.readable_name)}</h1>
    <p class="lead">{pages.escape(school.miejscowosc)}, {pages.escape(school.ulica_nr)}{pages.escape(district)}
      · szkoła {ownership} · gmina {pages.escape(gmina_page['label'])}. Wyniki egzaminu ósmoklasisty
      {years_phrase}, dane OKE Warszawa.</p>
{render_warning_box(school, school_years)}
    <section id="wyniki">
      <h2>Wyniki — średnia {years_phrase}</h2>
{render_results_table(school, unit_label, unit_schools, voivodeship_means)}
      <p class="note">Średni wynik w procentach, ze wszystkich lat, w których szkoła ma dane.
        Klasa przy wyniku: <strong>A</strong> — powyżej średniej województwa z tego przedmiotu,
        <strong>B</strong> — w okolicy średniej, <strong>C</strong> — poniżej
        (<a href="../about.html#colour">jak wyznaczamy klasy</a>). „Najsłabszy przedmiot” to
        najniższy z trzech wyników; według niego ustalamy miejsce.</p>
      <h3>Miejsce</h3>
{render_places_list(school, memberships, leave_one_out_ranks, total_schools)}
    </section>

{render_neighbours_section(school, neighbours, total_schools)}
    <section id="rok-po-roku">
      <h2>Rok po roku</h2>
{render_yearly_table(school_yearly, schools_per_year)}
      <p class="note">Arkusze egzaminacyjne różnią się trudnością między latami, więc procenty
        z różnych lat nie są wprost porównywalne — lepiej porównywać miejsce. Wynik z jednego
        roku opiera się na jednym roczniku uczniów
        (<a href="../about.html#stability">Stabilność i niepewność</a>).</p>
    </section>

    <section id="o-danych">
      <h2>Skąd te liczby</h2>
      <p>Wyniki pochodzą z <a href="../about.html#data-files">arkuszy publikowanych przez
        OKE Warszawa</a>. Nazwa szkoły w tych danych: {pages.escape(school.name)}.</p>
      <p>Wyniki egzaminu opisują osiągnięcia uczniów; nie mówią, dlaczego szkoły się różnią.
        Więcej: <a href="../about.html#caveat">Czego dane nie mówią</a> i
        <a href="../about.html#metrics">jak liczone są wyniki</a>.</p>
    </section>
  </main>
"""
        + pages.render_foot(with_map)
    )


def write_school_pages(data: pages.PageData, output_directory: Path) -> list[int]:
    """Write one page per school; return the RSPO numbers of the pages."""
    schools = data.schools
    yearly, leave_one_out = load_school_views(
        pages.BASE_JSON_PATH.with_name(f'schools-{pages.PAGE_METRIC}.json')
    )
    assert set(yearly['rspo']) == set(schools['rspo']), 'base and metric files differ'
    schools_per_year = (
        yearly[yearly['subject'] == pages.COMPOSITE_SUBJECT].groupby('year')['rspo'].size()
    )

    memberships = closest_page_of_each_school(data)
    nearest = find_nearest_schools(schools, NEAREST_SCHOOLS_COUNT).merge(
        schools.rename(columns={'rspo': 'neighbour_rspo'}),
        on='neighbour_rspo',
        how='left',
        validate='many_to_one',
    )
    print(
        f'{len(schools)} schools; {schools["has_coordinates"].sum()} have a position and get '
        f'{NEAREST_SCHOOLS_COUNT} nearest schools each '
        f'(median distance to the nearest: {nearest.loc[nearest["order"] == 1, "distance_km"].median():.1f} km)'
    )

    memberships_by_school = memberships.groupby('rspo')
    unit_schools_by_slug = data.page_schools.groupby('slug')
    yearly_by_school = yearly.groupby('rspo')
    # Not every school has these: a single-year school has no leave-one-out
    # ranks, a school without a position has no neighbours.
    leave_one_out_by_school = {
        rspo: group['rank'] for rspo, group in leave_one_out.groupby('rspo')
    }
    nearest_by_school = {
        rspo: group.sort_values('order') for rspo, group in nearest.groupby('rspo')
    }
    no_ranks = pd.Series(dtype='int64')
    no_neighbours = nearest.iloc[0:0]

    output_directory.mkdir(parents=True, exist_ok=True)
    written = 0
    for school in schools.itertuples():
        school_yearly = yearly_by_school.get_group(school.rspo)
        page = render_school_page(
            school,
            sorted(school_yearly['year'].unique().tolist()),
            memberships_by_school.get_group(school.rspo),
            unit_schools_by_slug,
            school_yearly,
            schools_per_year,
            leave_one_out_by_school.get(school.rspo, no_ranks),
            nearest_by_school.get(school.rspo, no_neighbours),
            data.voivodeship_means,
            total_schools=len(schools),
        )
        written += pages.write_if_changed(output_directory / f'{school.rspo}.html', page)
    pages.report_stale_pages(output_directory, {f'{rspo}.html' for rspo in schools['rspo']})
    print(
        f'{len(schools)} school pages in {output_directory} '
        f'({written} written, {len(schools) - written} unchanged)'
    )
    return sorted(schools['rspo'].tolist())
