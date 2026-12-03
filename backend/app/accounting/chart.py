"""Default chart of accounts for an Indian solar EPC company (Schedule III groups).

Accounts with a system_key are the ones the app posts to (invoices, receipts, GST, TDS...). The
company can rename them but not change their type or remove them; Advanced companies can add
their own accounts. Codes: 1xxx assets, 2xxx liabilities, 3xxx equity, 4xxx income, 5xxx-6xxx
expenses.
"""

from __future__ import annotations

from typing import NamedTuple


class Seed(NamedTuple):
    code: str
    name: str
    type: str
    group: str
    kind: str = "general"
    key: str | None = None


CA, CL, FA = "Current assets", "Current liabilities", "Fixed assets"
DT = "Duties and taxes"

DEFAULT_CHART: tuple[Seed, ...] = (
    # Assets
    Seed("1100", "Cash in hand", "asset", "Cash and cash equivalents", "cash", "cash"),
    Seed("1200", "Bank account", "asset", "Cash and cash equivalents", "bank", "bank"),
    Seed("1300", "Trade receivables", "asset", CA, "receivable", "receivables"),
    Seed("1400", "Inventory", "asset", CA, "stock", "inventory"),
    Seed("1500", "Input CGST", "asset", DT, "tax", "input_cgst"),
    Seed("1510", "Input SGST", "asset", DT, "tax", "input_sgst"),
    Seed("1520", "Input IGST", "asset", DT, "tax", "input_igst"),
    Seed("1530", "TDS receivable", "asset", DT, "tax", "tds_receivable"),
    Seed("1540", "Advances to suppliers", "asset", CA, "general", "supplier_advances"),
    Seed("1550", "Security deposits", "asset", CA),
    Seed("1700", "Plant and machinery", "asset", FA),
    Seed("1710", "Vehicles", "asset", FA),
    Seed("1720", "Computers and office equipment", "asset", FA),
    Seed("1790", "Accumulated depreciation", "asset", FA, "general", "accumulated_depreciation"),
    # Liabilities
    Seed("2100", "Trade payables", "liability", CL, "payable", "payables"),
    Seed("2200", "Output CGST", "liability", DT, "tax", "output_cgst"),
    Seed("2210", "Output SGST", "liability", DT, "tax", "output_sgst"),
    Seed("2220", "Output IGST", "liability", DT, "tax", "output_igst"),
    Seed("2230", "GST payable on reverse charge", "liability", DT, "tax", "rcm_payable"),
    Seed("2300", "TDS payable", "liability", DT, "tax", "tds_payable"),
    Seed("2400", "Advances from customers", "liability", CL, "general", "customer_advances"),
    Seed("2500", "Salaries payable", "liability", CL),
    Seed("2600", "Loans", "liability", "Borrowings"),
    # Equity
    Seed("3100", "Capital", "equity", "Owners' funds", "general", "capital"),
    Seed(
        "3200",
        "Retained earnings",
        "equity",
        "Reserves and surplus",
        "general",
        "retained_earnings",
    ),
    Seed(
        "3900",
        "Opening balance difference",
        "equity",
        "Reserves and surplus",
        "general",
        "opening_balance",
    ),
    # Income
    Seed("4100", "Sales of solar systems", "income", "Revenue from operations", "general", "sales"),
    Seed(
        "4200",
        "Installation and service income",
        "income",
        "Revenue from operations",
        "general",
        "service_income",
    ),
    Seed("4300", "Other income", "income", "Other income"),
    Seed("4500", "Exchange gain", "income", "Other income", "general", "fx_gain"),
    # Expenses
    Seed("5100", "Purchases of materials", "expense", "Cost of materials", "general", "purchases"),
    Seed("5200", "Installation labour and subcontracting", "expense", "Direct expenses"),
    Seed("5300", "Freight and transport", "expense", "Direct expenses"),
    Seed("5500", "Salaries and wages", "expense", "Employee benefits"),
    Seed("5600", "Rent", "expense", "Other expenses"),
    Seed("5700", "Electricity and internet", "expense", "Other expenses"),
    Seed("5800", "Travel and vehicle running", "expense", "Other expenses"),
    Seed("5900", "Office and administration", "expense", "Other expenses"),
    Seed("5910", "Professional fees", "expense", "Other expenses"),
    Seed("5920", "Marketing", "expense", "Other expenses"),
    Seed("6000", "Bank charges", "expense", "Finance costs", "general", "bank_charges"),
    Seed("6100", "Depreciation", "expense", "Depreciation", "general", "depreciation"),
    Seed("6200", "Discount allowed", "expense", "Other expenses", "general", "discount_allowed"),
    Seed("6300", "Exchange loss", "expense", "Other expenses", "general", "fx_loss"),
    Seed("6400", "Rounding off", "expense", "Other expenses", "general", "round_off"),
)
