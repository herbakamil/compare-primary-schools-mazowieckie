// Basemap tiles — one definition for every map on the site: the main map
// (map.js) and the small maps on the gmina pages (gmina-map.js).
//
// CARTO requires an API key since 2026 (unkeyed tiles get an "API KEY REQUIRED"
// watermark baked into the image). The key is free (5M tiles per month) and
// public by design: it ships in this file. Its website restriction is switched
// off, so it works from any origin, localhost included. Manage at
// dashboard.basemaps.carto.com/keys.
const BASEMAP_TILE_URL =
  'https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png?key=cb1_30l0_1_4216fabc7f5215539f724e48';

const BASEMAP_TILE_OPTIONS = {
  attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors © <a href="https://carto.com/attributions">CARTO</a>',
  subdomains: 'abcd',
  maxZoom: 19,
};
