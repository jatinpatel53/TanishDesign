# Site imagery in the roof layout

The roof layout can show the site from above, at true scale, so roofs, obstacles and modules can
be traced over it. Two sources:

- **Satellite view** (Google Maps Map Tiles API). The design saves only the pinned latitude and
  longitude and where the pin sits on the plan. The imagery itself is never stored or exported,
  as Google's terms require; it is loaded live each time the layout is opened.
- **Uploaded photo** (drone shot or screenshot, PNG or JPEG up to 15 MB). Stored like other files
  (`stored_files`, purpose `site_image`). The designer marks a length they know on it, such as a
  wall, and types the real length to set the scale.

## Scale accuracy

Satellite tiles are Web Mercator. Ground metres per pixel are computed on the WGS84 ellipsoid,
separately east-west and north-south, at the pinned latitude (`frontend/src/lib/basemap.ts`).
Treating the tiles as spherical Mercator would stretch north-south lengths by about 0.6 % in
India. What remains is the imagery's own error: building lean in off-nadir photos (roof edges can
sit 0.5 to 1 m off the walls' footprint on tall buildings) and the provider's georeferencing.
Check one known length with the Measure tool before quoting, and confirm setbacks on site.

## Setting up Google (owner, once)

1. In the Google Cloud console, pick or create a project with billing enabled.
2. APIs & Services > Library: enable **Map Tiles API**.
3. APIs & Services > Credentials > Create credentials > API key. Then edit the key:
   - Application restrictions: **Websites**, and add your site, for example
     `https://app.example.com/*` (and `http://localhost:3000/*` for local testing).
   - API restrictions: restrict the key to **Map Tiles API**.
4. Put the key in `.env.production` on the hosting PC (or `.env` for local work):

   ```
   IMAGERY_PROVIDER=google
   IMAGERY_API_KEY=AIza...
   ```

5. Restart the web container so it reads the new values; no rebuild is needed:
   `docker compose -f docker-compose.selfhost.yml --env-file .env.production up -d web`

The key is sent to the browser (the tiles load straight from Google), which is why the website
restriction in step 3 matters.

## Cost

Google's Map Tiles API has a monthly free allowance, then charges per 1,000 tile requests (see
Google Maps Platform pricing for current rates). Opening one roof layout loads roughly 10 to 60
tiles depending on screen size and zoom; tiles are only fetched within 600 m of the pin. Set a
budget alert in the Cloud console (Billing > Budgets & alerts).

## Other providers

`IMAGERY_PROVIDER` also accepts `mapbox` (key = a Mapbox public access token) and `esri` (no key
needed for evaluation; commercial use needs an ArcGIS licence and token). With no provider or no
key, the satellite button is hidden and photo upload still works.
