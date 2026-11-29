"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import Icon from "@/components/ui/Icon";
import { apiCall, describeError } from "@/lib/client";
import { DISCOMS, INDIAN_STATES, ROOF_TYPE_LABEL, type RoofType, type Site } from "@/lib/crm";

type Props = {
  customerId: string;
  customerName: string;
  site?: Site;
  onSaved?: (s: Site) => void;
  onCancel?: () => void;
};

const TEXT = [
  "name",
  "address_line1",
  "address_line2",
  "city",
  "region",
  "postal_code",
  "utility_name",
  "grid_connection_type",
  "supply_phase",
  "sanctioned_load_kw",
  "consumer_number",
  "tariff_category",
  "monthly_consumption_kwh",
  "roof_area_m2",
  "building_height_m",
  "notes",
] as const;
const ROOFS = Object.keys(ROOF_TYPE_LABEL) as RoofType[];
const COORD = /^\s*(-?\d{1,3}(?:\.\d+)?)\s*[, ]\s*(-?\d{1,3}(?:\.\d+)?)\s*$/;

/** Create a site for a customer, or edit one when `site` is given. Only the name is required. */
export default function SiteForm({ customerId, customerName, site, onSaved, onCancel }: Props) {
  const router = useRouter();
  const [roof, setRoof] = useState<RoofType | null>(site?.roof_type ?? null);
  const [lat, setLat] = useState(site?.latitude ?? "");
  const [lng, setLng] = useState(site?.longitude ?? "");
  const [locating, setLocating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function onLatChange(v: string) {
    // Pasting "18.5204, 73.8567" from a map fills both boxes.
    const m = v.match(COORD);
    if (m) {
      setLat(m[1]);
      setLng(m[2]);
    } else setLat(v);
  }

  function locate() {
    if (!("geolocation" in navigator)) return setError("This browser cannot share its location.");
    setLocating(true);
    setError(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLat(pos.coords.latitude.toFixed(6));
        setLng(pos.coords.longitude.toFixed(6));
        setLocating(false);
      },
      () => {
        setLocating(false);
        setError("Location was not shared. You can type or paste the coordinates instead.");
      },
      { enableHighAccuracy: true, timeout: 15000 },
    );
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const body: Record<string, unknown> = {};
    const put = (k: string, v: string | null, old: string | null | undefined) => {
      if (site) {
        if ((v || null) !== (old ?? null)) body[k] = v || null;
      } else if (v) body[k] = v;
    };
    for (const f of TEXT) put(f, String(data.get(f) ?? "").trim(), site?.[f]);
    put("latitude", lat.trim(), site?.latitude);
    put("longitude", lng.trim(), site?.longitude);
    put("roof_type", roof, site?.roof_type);
    if (site && Object.keys(body).length === 0) return onCancel?.();
    setBusy(true);
    setError(null);
    const res = site
      ? await apiCall<Site>("PATCH", `/sites/${site.id}`, body)
      : await apiCall<Site>("POST", `/customers/${customerId}/sites`, body);
    setBusy(false);
    if (!res.ok) return setError(describeError(res.error));
    if (onSaved) onSaved(res.data);
    else router.push(`/app/sites/${res.data.id}`);
  }

  const v = (f: (typeof TEXT)[number]) => site?.[f] ?? "";

  return (
    <form onSubmit={submit} className="space-y-6">
      {error && <p role="alert" className="alert-error">{error}</p>}

      <section className="card card-body grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <h2 className="section-title">Site</h2>
          <p className="hint">For {customerName}. Use a name the team will recognise, like &ldquo;Home rooftop&rdquo; or &ldquo;Plant 2, Chakan&rdquo;.</p>
        </div>
        <label className="field-label sm:col-span-2">
          Site name
          <input name="name" required maxLength={200} defaultValue={site?.name} className="input" />
        </label>
        <label className="field-label sm:col-span-2">
          Address line 1
          <input name="address_line1" maxLength={200} defaultValue={v("address_line1")} className="input" />
        </label>
        <label className="field-label sm:col-span-2">
          Address line 2
          <input name="address_line2" maxLength={200} defaultValue={v("address_line2")} className="input" />
        </label>
        <label className="field-label">
          City
          <input name="city" maxLength={100} defaultValue={v("city")} className="input" />
        </label>
        <label className="field-label">
          State
          <input name="region" maxLength={100} list="site-states" defaultValue={v("region")} className="input" />
          <datalist id="site-states">
            {INDIAN_STATES.map((s) => (
              <option key={s} value={s} />
            ))}
          </datalist>
        </label>
        <label className="field-label">
          PIN code
          <input name="postal_code" maxLength={20} inputMode="numeric" defaultValue={v("postal_code")} className="input" />
        </label>
      </section>

      <section className="card card-body grid gap-4 sm:grid-cols-2">
        <div className="flex flex-wrap items-start justify-between gap-3 sm:col-span-2">
          <div>
            <h2 className="section-title">Map location</h2>
            <p className="hint">Used for sun data and roof drawing later. Paste &ldquo;latitude, longitude&rdquo; from Google Maps into the first box.</p>
          </div>
          <button type="button" onClick={locate} disabled={locating} className="btn btn-secondary btn-sm shrink-0">
            <Icon name="map" className="h-4 w-4" />
            {locating ? "Finding you…" : "Use my current location"}
          </button>
        </div>
        <label className="field-label">
          Latitude
          <input value={lat} onChange={(e) => onLatChange(e.target.value)} inputMode="decimal" placeholder="18.520430" className="input" />
        </label>
        <label className="field-label">
          Longitude
          <input value={lng} onChange={(e) => setLng(e.target.value)} inputMode="decimal" placeholder="73.856743" className="input" />
        </label>
      </section>

      <section className="card card-body">
        <h2 className="section-title">Roof</h2>
        <div className="mt-3 grid gap-2 sm:grid-cols-4" role="radiogroup" aria-label="Roof type">
          {ROOFS.map((r) => (
            <button
              key={r}
              type="button"
              role="radio"
              aria-checked={roof === r}
              onClick={() => setRoof(roof === r ? null : r)}
              className={`rounded-lg border px-3 py-2.5 text-left text-sm transition ${
                roof === r ? "border-brand bg-brand-soft font-medium text-slate-900 ring-1 ring-brand" : "border-slate-200 text-slate-700 hover:border-slate-300"
              }`}
            >
              {ROOF_TYPE_LABEL[r]}
            </button>
          ))}
        </div>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <label className="field-label">
            Usable area (m²)
            <input name="roof_area_m2" inputMode="decimal" defaultValue={v("roof_area_m2")} placeholder="Shadow-free area" className="input" />
          </label>
          <label className="field-label">
            Building height (m)
            <input name="building_height_m" inputMode="decimal" defaultValue={v("building_height_m")} className="input" />
          </label>
        </div>
      </section>

      <section className="card card-body grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <h2 className="section-title">Electricity connection</h2>
          <p className="hint">From the latest electricity bill. Leave blank anything you do not know yet.</p>
        </div>
        <label className="field-label">
          Electricity company (DISCOM)
          <input name="utility_name" maxLength={200} list="discoms" defaultValue={v("utility_name")} className="input" />
          <datalist id="discoms">
            {DISCOMS.map((d) => (
              <option key={d} value={d} />
            ))}
          </datalist>
        </label>
        <label className="field-label">
          Consumer number
          <input name="consumer_number" maxLength={60} defaultValue={v("consumer_number")} className="input" />
        </label>
        <label className="field-label">
          Connection
          <select name="grid_connection_type" defaultValue={v("grid_connection_type")} className="input">
            <option value="">Not known</option>
            <option value="lt">LT (low tension)</option>
            <option value="ht">HT (high tension)</option>
          </select>
        </label>
        <label className="field-label">
          Supply
          <select name="supply_phase" defaultValue={v("supply_phase")} className="input">
            <option value="">Not known</option>
            <option value="single">Single phase</option>
            <option value="three">Three phase</option>
          </select>
        </label>
        <label className="field-label">
          Sanctioned load (kW)
          <input name="sanctioned_load_kw" inputMode="decimal" defaultValue={v("sanctioned_load_kw")} className="input" />
        </label>
        <label className="field-label">
          Tariff category
          <input name="tariff_category" maxLength={100} defaultValue={v("tariff_category")} placeholder="e.g. LT-I Residential" className="input" />
        </label>
        <label className="field-label">
          Average monthly use (kWh)
          <input name="monthly_consumption_kwh" inputMode="decimal" defaultValue={v("monthly_consumption_kwh")} className="input" />
          <span className="hint">Units per month, averaged over the last 12 bills if you have them.</span>
        </label>
      </section>

      <section className="card card-body">
        <label className="field-label">
          Notes
          <textarea name="notes" rows={3} maxLength={4000} defaultValue={v("notes")} placeholder="Access, shading from trees or water tanks, where the meter is" className="input" />
        </label>
      </section>

      <div className="flex flex-wrap gap-3">
        <button type="submit" disabled={busy} className="btn btn-primary">
          <Icon name="check" className="h-4 w-4" />
          {busy ? "Saving…" : site ? "Save changes" : "Add site"}
        </button>
        {onCancel ? (
          <button type="button" onClick={onCancel} className="btn btn-secondary">
            Cancel
          </button>
        ) : (
          <Link href={`/app/customers/${customerId}`} className="btn btn-secondary">
            Cancel
          </Link>
        )}
      </div>
    </form>
  );
}
