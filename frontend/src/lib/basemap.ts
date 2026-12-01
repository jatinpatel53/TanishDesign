// Site imagery under the roof layout: live satellite tiles pinned to the site's latitude and
// longitude, or an uploaded photo (drone shot, screenshot) scaled from a known length.
//
// The plan is in metres, x east and y south. Satellite tiles use Web Mercator, which treats the
// earth as a sphere: taken at face value it stretches north-south lengths by about 0.6 % in India
// (12 cm on a 20 m roof). So ground metres per pixel are worked out on the WGS84 ellipsoid,
// separately east-west and north-south, at the pinned latitude; over a rooftop (a few hundred
// metres) they then hold to better than 0.01 %. Only the pin is saved, never the imagery,
// which keeps within the providers' terms (they do not allow storing their images).
import type { Point } from "./geometry.ts";

export type ImageryProvider = "google" | "mapbox" | "esri";
/** Set by the server from IMAGERY_PROVIDER and IMAGERY_API_KEY; provider null means satellite is off. */
export type ImageryConfig = { provider: ImageryProvider | null; key: string | null };

export type Basemap = {
  source: "satellite" | "image";
  /** satellite: the pinned place, shown at plan point (x, y). */
  lat: number | null;
  lon: number | null;
  /** image: the uploaded file, its width on the ground and height / width of the picture. */
  file_id: string | null;
  width_m: number | null;
  aspect: number | null;
  /** satellite: where the pin sits on the plan. image: the picture's top-left corner. */
  x: number;
  y: number;
  /** image only; satellite imagery is always north-up. */
  rotation_deg: number;
  opacity: number;
  locked: boolean;
};

export const PROVIDER_LABEL: Record<ImageryProvider, string> = {
  google: "Google Maps",
  mapbox: "Mapbox",
  esri: "Esri World Imagery",
};

const ATTRIBUTION: Record<ImageryProvider, string> = {
  google: "Imagery © Google",
  mapbox: "© Mapbox © Maxar",
  esri: "Esri, Maxar, Earthstar Geographics",
};

/** Deepest tile level each provider serves; closer views stretch these tiles. */
const MAX_ZOOM: Record<ImageryProvider, number> = { google: 21, mapbox: 21, esri: 19 };
const MIN_ZOOM = 14;
const TILE = 256;
const EARTH_MPP0 = 156543.03392804097; // metres per pixel at zoom 0 on the equator
/** Tiles are drawn only this far (metres) from the pin, so a zoomed-out view cannot pull thousands. */
export const IMAGERY_RADIUS_M = 600;

const E2 = 0.00669437999014; // WGS84 first eccentricity squared

/** Ground metres per tile pixel at a latitude: [east-west, north-south]. */
export function metresPerPixelXY(lat: number, zoom: number): [number, number] {
  const phi = (lat * Math.PI) / 180;
  const s2 = Math.sin(phi) ** 2;
  const base = EARTH_MPP0 / 2 ** zoom;
  return [(base * Math.cos(phi)) / Math.sqrt(1 - E2 * s2), (base * (1 - E2) * Math.cos(phi)) / (1 - E2 * s2) ** 1.5];
}

/** East-west metres per pixel, which sets how sharp the tiles look. */
export function metresPerPixel(lat: number, zoom: number): number {
  return metresPerPixelXY(lat, zoom)[0];
}

/** Global Web Mercator pixel of a place at a zoom level. */
export function lonLatToPixel(lon: number, lat: number, zoom: number): Point {
  const s = TILE * 2 ** zoom;
  const phi = (Math.max(-85.05, Math.min(85.05, lat)) * Math.PI) / 180;
  return [((lon + 180) / 360) * s, ((1 - Math.log(Math.tan(phi) + 1 / Math.cos(phi)) / Math.PI) / 2) * s];
}

export function pixelToLonLat(px: number, py: number, zoom: number): [number, number] {
  const s = TILE * 2 ** zoom;
  const lon = (px / s) * 360 - 180;
  const n = Math.PI - (2 * Math.PI * py) / s;
  return [lon, (180 / Math.PI) * Math.atan(Math.sinh(n))];
}

/** Plan point (metres) of a place, for a satellite basemap. */
export function lonLatToPlan(b: Basemap, lon: number, lat: number): Point {
  const z = 20;
  const [ax, ay] = lonLatToPixel(b.lon!, b.lat!, z);
  const [px, py] = lonLatToPixel(lon, lat, z);
  const [mx, my] = metresPerPixelXY(b.lat!, z);
  return [b.x + (px - ax) * mx, b.y + (py - ay) * my];
}

export function planToLonLat(b: Basemap, p: Point): [number, number] {
  const z = 20;
  const [ax, ay] = lonLatToPixel(b.lon!, b.lat!, z);
  const [mx, my] = metresPerPixelXY(b.lat!, z);
  return pixelToLonLat(ax + (p[0] - b.x) / mx, ay + (p[1] - b.y) / my, z);
}

export type Tile = { key: string; url: string; x: number; y: number; w: number; h: number };

/** The tile level that gives about one image pixel per screen pixel at this zoom. */
export function tileZoom(provider: ImageryProvider, lat: number, pxPerMetre: number): number {
  const sharp = typeof window !== "undefined" && window.devicePixelRatio > 1.5 ? 2 : 1;
  const z = Math.ceil(Math.log2(EARTH_MPP0 * Math.cos((lat * Math.PI) / 180) * pxPerMetre * sharp));
  return Math.max(MIN_ZOOM, Math.min(MAX_ZOOM[provider], z));
}

export function tileUrl(cfg: ImageryConfig, z: number, x: number, y: number, session: string | null): string | null {
  const key = cfg.key ? encodeURIComponent(cfg.key) : "";
  switch (cfg.provider) {
    case "google":
      return session && key ? `https://tile.googleapis.com/v1/2dtiles/${z}/${x}/${y}?session=${encodeURIComponent(session)}&key=${key}` : null;
    case "mapbox":
      return key ? `https://api.mapbox.com/v4/mapbox.satellite/${z}/${x}/${y}@2x.jpg90?access_token=${key}` : null;
    case "esri":
      return `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${z}/${y}/${x}${key ? `?token=${key}` : ""}`;
    default:
      return null;
  }
}

/** Tiles covering the visible part of the plan, within IMAGERY_RADIUS_M of the pin. */
export function visibleTiles(cfg: ImageryConfig, b: Basemap, view: { x: number; y: number; w: number; h: number }, pxPerMetre: number, session: string | null): Tile[] {
  if (!cfg.provider || b.lat === null || b.lon === null) return [];
  const z = tileZoom(cfg.provider, b.lat, pxPerMetre);
  const [mx, my] = metresPerPixelXY(b.lat, z);
  const [ax, ay] = lonLatToPixel(b.lon, b.lat, z);
  const x0 = Math.max(view.x, b.x - IMAGERY_RADIUS_M), x1 = Math.min(view.x + view.w, b.x + IMAGERY_RADIUS_M);
  const y0 = Math.max(view.y, b.y - IMAGERY_RADIUS_M), y1 = Math.min(view.y + view.h, b.y + IMAGERY_RADIUS_M);
  if (x0 >= x1 || y0 >= y1) return [];
  const toTile = (m: number, a: number, base: number, mpp: number) => Math.floor((a + (m - base) / mpp) / TILE);
  const tx0 = toTile(x0, ax, b.x, mx), tx1 = toTile(x1, ax, b.x, mx);
  const ty0 = toTile(y0, ay, b.y, my), ty1 = toTile(y1, ay, b.y, my);
  const n = 2 ** z;
  const tiles: Tile[] = [];
  if ((tx1 - tx0 + 1) * (ty1 - ty0 + 1) > 400) return [];
  for (let ty = ty0; ty <= ty1; ty++) {
    if (ty < 0 || ty >= n) continue;
    for (let tx = tx0; tx <= tx1; tx++) {
      const url = tileUrl(cfg, z, ((tx % n) + n) % n, ty, session);
      if (!url) return [];
      tiles.push({ key: `${z}/${tx}/${ty}`, url, x: b.x + (tx * TILE - ax) * mx, y: b.y + (ty * TILE - ay) * my, w: TILE * mx, h: TILE * my });
    }
  }
  return tiles;
}

export function attribution(cfg: ImageryConfig): string {
  return cfg.provider ? ATTRIBUTION[cfg.provider] : "";
}

/**
 * Google's Map Tiles API needs a session token, created with the key and reused for about two
 * weeks. Kept per browser tab; other providers need none.
 */
let googleSession: { token: string; expires: number } | null = null;
export async function imagerySession(cfg: ImageryConfig): Promise<string | null> {
  if (cfg.provider !== "google" || !cfg.key) return null;
  if (googleSession && googleSession.expires > Date.now() + 3600_000) return googleSession.token;
  const res = await fetch(`https://tile.googleapis.com/v1/createSession?key=${encodeURIComponent(cfg.key)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mapType: "satellite", language: "en-IN", region: "IN" }),
  });
  if (!res.ok) throw new Error(`Google refused the imagery key (${res.status}). Check that the Map Tiles API is enabled for it.`);
  const data = (await res.json()) as { session: string; expiry: string };
  googleSession = { token: data.session, expires: Number(data.expiry) * 1000 };
  return data.session;
}

/**
 * Read "lat, lon" typed or pasted in any common form: "19.07, 72.87", "19.07 N 72.87 E",
 * or a Google Maps link (".../@19.07,72.87,18z" or "?q=19.07,72.87").
 */
export function parseLatLon(text: string): [number, number] | null {
  const t = text.trim();
  const at = /@(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)/.exec(t);
  const q = /[?&](?:q|query|ll)=(-?\d+(?:\.\d+)?)(?:,|%2C)\s*(-?\d+(?:\.\d+)?)/i.exec(t);
  const plain = /^\s*(-?\d+(?:\.\d+)?)\s*°?\s*([NS])?\s*[,;\s]\s*(-?\d+(?:\.\d+)?)\s*°?\s*([EW])?\s*$/i.exec(t);
  let lat: number, lon: number;
  if (at) [lat, lon] = [Number(at[1]), Number(at[2])];
  else if (q) [lat, lon] = [Number(q[1]), Number(q[2])];
  else if (plain) {
    lat = Number(plain[1]) * (plain[2]?.toUpperCase() === "S" ? -1 : 1);
    lon = Number(plain[3]) * (plain[4]?.toUpperCase() === "W" ? -1 : 1);
  } else return null;
  if (!(Math.abs(lat) <= 85 && Math.abs(lon) <= 180)) return null;
  return [Math.round(lat * 1e7) / 1e7, Math.round(lon * 1e7) / 1e7];
}

export function newSatellite(lat: number, lon: number, at: Point): Basemap {
  return { source: "satellite", lat, lon, file_id: null, width_m: null, aspect: null, x: at[0], y: at[1], rotation_deg: 0, opacity: 1, locked: false };
}

export function newImage(fileId: string, widthM: number, aspect: number, at: Point): Basemap {
  return { source: "image", lat: null, lon: null, file_id: fileId, width_m: widthM, aspect, x: at[0], y: at[1], rotation_deg: 0, opacity: 1, locked: false };
}
