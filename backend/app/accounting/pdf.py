"""Tax invoice / bill of supply PDF, drawn from the invoice's stored values only."""

from __future__ import annotations

import io
from decimal import Decimal
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.accounting import gst
from app.db.models import AccountingSettings, SalesInvoice, SalesInvoiceLine
from app.documents.data import Brand
from app.documents.render import _Logo, _styles


def _m(x: Decimal) -> str:
    q = gst.money(x)
    neg = q < 0
    whole, frac = f"{abs(q):.2f}".split(".")
    # Indian grouping: 12,34,567.89
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups) + "," + tail
    return f"{'-' if neg else ''}{whole}.{frac}"


def _qty(x: Decimal) -> str:
    return format(x.normalize(), "f")


def render_invoice(
    inv: SalesInvoice,
    lines: list[SalesInvoiceLine],
    s: AccountingSettings,
    brand: Brand,
) -> bytes:
    st = _styles(brand.primary)
    buf = io.BytesIO()
    title = "Tax Invoice" if inv.kind == "tax_invoice" else "Bill of Supply"
    if inv.status == "draft":
        title += " (DRAFT)"
    elif inv.status == "cancelled":
        title += " (CANCELLED)"
    primary = colors.HexColor(brand.primary)

    def page(canvas: Any, doc: Any) -> None:
        w, h = doc.pagesize
        canvas.saveState()
        canvas.setFillColor(primary)
        canvas.rect(0, h - 6 * mm, w, 6 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.setFont("Helvetica", 7)
        canvas.drawString(12 * mm, 8 * mm, f"{inv.number or 'Draft'} · {s.legal_name}")
        canvas.drawRightString(w - 12 * mm, 8 * mm, f"Page {doc.page}")
        if inv.status != "issued":
            canvas.setFont("Helvetica-Bold", 60)
            canvas.setFillColor(colors.Color(0.8, 0.1, 0.1, alpha=0.12))
            canvas.translate(w / 2, h / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, inv.status.upper())
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=14 * mm,
        bottomMargin=16 * mm, title=f"{title} {inv.number or ''}", author=brand.name,
    )  # fmt: skip
    seller = [Paragraph(f"<b>{s.legal_name}</b>", st["body"])]
    if brand.address:
        seller.append(Paragraph(brand.address, st["small"]))
    seller.append(
        Paragraph(
            f"GSTIN: {s.gstin or 'Not registered'} · State: "
            f"{gst.STATE_NAMES.get(s.gst_state_code, s.gst_state_code)} ({s.gst_state_code})",
            st["small"],
        )
    )
    if s.pan:
        seller.append(Paragraph(f"PAN: {s.pan}", st["small"]))
    contact = " · ".join(x for x in (brand.phone, brand.email) if x)
    if contact:
        seller.append(Paragraph(contact, st["small"]))
    meta = [
        Paragraph(f"<b>{title}</b>", st["h2"]),
        Paragraph(f"Number: <b>{inv.number or 'Not issued'}</b>", st["body"]),
        Paragraph(f"Date: {inv.invoice_date.strftime('%d %b %Y')}", st["body"]),
    ]
    if inv.due_date:
        meta.append(Paragraph(f"Due: {inv.due_date.strftime('%d %b %Y')}", st["body"]))
    pos = gst.STATE_NAMES.get(inv.place_of_supply, inv.place_of_supply)
    if inv.place_of_supply == "97":
        pos = "Outside India (export)"
    meta.append(Paragraph(f"Place of supply: {pos} ({inv.place_of_supply})", st["body"]))
    if inv.place_of_supply == "97":
        lut = f" under LUT {inv.export_lut}" if inv.export_lut else ""
        what = "with payment of IGST" if inv.igst else f"without payment of IGST{lut}"
        meta.append(Paragraph(f"Supply meant for export {what}", st["body"]))
    head_left: list[Any] = ([_Logo(brand.logo, 14 * mm)] if brand.logo else []) + seller
    story: list[Any] = [
        Table(
            [[head_left, meta]],
            colWidths=[110 * mm, 76 * mm],
            style=[("VALIGN", (0, 0), (-1, -1), "TOP")],
        ),  # fmt: skip
        Spacer(1, 4 * mm),
    ]
    bill_to = [Paragraph("<b>Bill to</b>", st["small"]), Paragraph(inv.customer_name, st["body"])]
    if inv.billing_address:
        bill_to.append(Paragraph(inv.billing_address, st["small"]))
    bill_to.append(Paragraph(f"GSTIN: {inv.customer_gstin or 'Unregistered'}", st["small"]))
    story += [Table([[bill_to]], colWidths=[186 * mm], style=[
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 4),
    ]), Spacer(1, 4 * mm)]  # fmt: skip

    intra = inv.supply_type == "intra"
    tax_cols = ["CGST", "SGST"] if intra else ["IGST"]
    with_tax = inv.kind == "tax_invoice"
    head = ["#", "Description", "HSN/SAC", "Qty", "Rate", "Disc %", "Taxable"]
    if with_tax:
        head += ["GST %", *tax_cols]
    head.append("Amount")
    rows: list[list[Any]] = [head]
    for ln in lines:
        tax = ln.cgst + ln.sgst + ln.igst
        r: list[Any] = [
            ln.line_no,
            Paragraph(ln.description, st["cell"]),
            ln.hsn_sac or "",
            f"{_qty(ln.quantity)} {ln.unit_code}",
            _m(ln.unit_price),
            _qty(ln.discount_percent) if ln.discount_percent else "",
            _m(ln.taxable_value),
        ]
        if with_tax:
            r += [_qty(ln.gst_rate)] + ([_m(ln.cgst), _m(ln.sgst)] if intra else [_m(ln.igst)])
        r.append(_m(ln.taxable_value + tax))
        rows.append(r)
    if with_tax:
        widths = [7, 56, 16, 16, 18, 11, 20, 11] + ([15, 15] if intra else [20]) + [20]
    else:
        widths = [8, 74, 18, 20, 20, 13, 25, 22]
    widths = [w * mm * 186 / sum(widths) for w in widths]
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), primary), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor("#E2E8F0")),
    ]))  # fmt: skip
    story += [t, Spacer(1, 3 * mm)]

    tot: list[list[str]] = [["Taxable value", _m(inv.subtotal)]]
    if with_tax:
        if intra:
            tot += [["CGST", _m(inv.cgst)], ["SGST", _m(inv.sgst)]]
        else:
            tot.append(["IGST", _m(inv.igst)])
    if inv.round_off:
        tot.append(["Round off", _m(inv.round_off)])
    tot.append(["Total (INR)", _m(inv.total)])
    if inv.currency_code != "INR" and inv.foreign_total is not None:
        tot.append([f"Total ({inv.currency_code})", _m(inv.foreign_total)])
        tot.append([f"Rate (INR per {inv.currency_code})", f"{inv.exchange_rate}"])
    tt = Table(tot, colWidths=[40 * mm, 30 * mm], hAlign="RIGHT")
    tt.setStyle(TableStyle([
        ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("LINEABOVE", (0, -1), (-1, -1), 0.75, primary),
    ]))  # fmt: skip
    story += [
        tt,
        Spacer(1, 2 * mm),
        Paragraph(f"<b>Amount in words:</b> {gst.rupees_in_words(inv.total)}", st["body"]),
    ]
    if with_tax and lines:
        hsn: dict[tuple[str, Decimal], list[Decimal]] = {}
        for ln in lines:
            k = (ln.hsn_sac or "-", ln.gst_rate)
            v = hsn.setdefault(k, [Decimal(0)] * 4)
            v[0] += ln.taxable_value
            v[1] += ln.cgst
            v[2] += ln.sgst
            v[3] += ln.igst
        hrows: list[list[str]] = [["HSN/SAC", "GST %", "Taxable", *tax_cols]]
        for (code, rate), v in sorted(hsn.items()):
            hrows.append(
                [code, _qty(rate), _m(v[0])] + ([_m(v[1]), _m(v[2])] if intra else [_m(v[3])])
            )
        ht = Table(hrows, hAlign="LEFT")
        ht.setStyle(TableStyle([
            ("FONTSIZE", (0, 0), (-1, -1), 7), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.HexColor("#94A3B8")),
        ]))  # fmt: skip
        story += [Spacer(1, 3 * mm), Paragraph("Tax summary by HSN/SAC", st["small"]), ht]
    if inv.kind == "bill_of_supply":
        reason = (
            "Composition taxable person, not eligible to collect tax on supplies."
            if s.gst_registration == "composition"
            else "Supplier not registered under GST."
        )
        story += [Spacer(1, 2 * mm), Paragraph(reason, st["small"])]
    if inv.notes:
        story += [Spacer(1, 3 * mm), Paragraph(inv.notes.replace("\n", "<br/>"), st["body"])]
    story += [
        Spacer(1, 10 * mm),
        Paragraph(f"For {s.legal_name}", st["body"]),
        Spacer(1, 10 * mm),
        Paragraph("Authorised signatory", st["small"]),
    ]
    doc.build(story, onFirstPage=page, onLaterPages=page)
    return buf.getvalue()
