// The small map on a gmina page (docs/gminy/*.html).
//
// It shows only that gmina's schools, numbered like the "Lp." column of the
// table below it and coloured like its "Klasa" column, so the map and the table
// can be read together. The colours arrive ready-made: the generator computes
// them with its copy of the app's colour rule. The points
// come from a JSON block in the page (written by scripts/make_gmina_pages.py);
// nothing is fetched except Leaflet and the basemap tiles. The page's tables
// are plain HTML and do not depend on this script.
(function () {
  'use strict';

  const block = document.getElementById('gmina-map-block');
  const container = document.getElementById('gmina-map');
  const dataElement = document.getElementById('gmina-map-data');
  // The index page and a gmina with no geocoded school have no map block.
  if (!block || !container || !dataElement) return;
  const data = JSON.parse(dataElement.textContent);

  // The block (map + caption) ships hidden, so that without JavaScript there is
  // no empty box; Leaflet needs it visible to measure its size.
  block.hidden = false;

  const map = L.map(container, {
    // The page scrolls, not the map: the wheel and a one-finger swipe pass
    // through. Zooming is by the +/− buttons, a double click or a pinch;
    // dragging stays on for mouse users.
    scrollWheelZoom: false,
    dragging: !L.Browser.mobile,
  });
  L.tileLayer(BASEMAP_TILE_URL, BASEMAP_TILE_OPTIONS).addTo(map);
  // data.bounds is the extent of the schools themselves; the padding (in
  // pixels) keeps the outermost markers whole — more at the bottom, where the
  // attribution strip would otherwise cover the lowest marker. maxZoom stops a
  // gmina whose schools sit close together from opening at house level.
  map.fitBounds(data.bounds, {
    paddingTopLeft: [20, 20],
    paddingBottomRight: [20, 36],
    maxZoom: 15,
  });

  function escapeHTML(text) {
    return String(text)
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;');
  }

  for (const school of data.schools) {
    const icon = L.divIcon({
      className: 'gmina-marker',
      html: '<span style="background:' + school.colour + ';color:' + school.text_colour + '">' +
        school.place + '</span>',
      iconSize: [24, 24],
    });
    const popup =
      '<strong>' + escapeHTML(school.name) + '</strong><br>' +
      'Najsłabszy przedmiot: ' + escapeHTML(school.score) + '% · klasa ' + school.class_letter + '<br>' +
      '<a href="../ranking.html?school=' + school.rspo + '">Szczegóły w rankingu</a>';
    L.marker([school.lat, school.lon], {
      icon,
      title: school.place + '. ' + school.name,
      // The best school ends up on top where markers overlap.
      zIndexOffset: -school.place,
    })
      .bindPopup(popup)
      .addTo(map);
  }
})();
