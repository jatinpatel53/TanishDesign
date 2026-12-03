"use client";

import { useState } from "react";

/** Download the books for a date range as Tally XML (Gateway of Tally > Import > Vouchers). */
export default function TallyExport({ booksStart }: { booksStart: string }) {
  const [from, setFrom] = useState(booksStart);
  const [to, setTo] = useState("");
  const ok = from !== "" && to !== "" && to >= from;
  return (
    <div className="card card-body flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0 text-sm text-slate-600">
        <p className="font-medium text-slate-900">Export to Tally</p>
        <p>Ledgers and every voucher in the period as Tally XML, with one ledger per customer and supplier. At most one year at a time.</p>
      </div>
      <div className="flex items-end gap-2">
        <label className="block">
          <span className="field-label">From</span>
          <input type="date" className="input" value={from} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label className="block">
          <span className="field-label">To</span>
          <input type="date" className="input" value={to} onChange={(e) => setTo(e.target.value)} />
        </label>
        <a
          className={`btn btn-secondary ${ok ? "" : "pointer-events-none opacity-50"}`}
          aria-disabled={!ok}
          href={ok ? `/api/v1/accounting/export/tally?date_from=${from}&date_to=${to}` : undefined}
        >
          Download
        </a>
      </div>
    </div>
  );
}
