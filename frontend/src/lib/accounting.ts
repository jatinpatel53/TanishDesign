// Mirrors backend/app/accounting/router.py.
export type Tier = "none" | "basic" | "advanced";

export type AccountingStatus = { tier: Tier; set_up: boolean; features: Record<string, boolean> };

export type AccountingSettings = {
  legal_name: string;
  gst_registration: "regular" | "composition" | "unregistered";
  gstin: string | null;
  gst_state_code: string;
  pan: string | null;
  base_currency: string;
  books_start: string;
  lock_date: string | null;
  gst_filing: "monthly" | "quarterly" | null;
  composition_rate: string | null;
};

export type AccountType = "asset" | "liability" | "equity" | "income" | "expense";

export type Account = {
  id: string;
  code: string;
  name: string;
  type: AccountType;
  group_name: string;
  kind: "general" | "bank" | "cash" | "receivable" | "payable" | "tax" | "stock";
  system_key: string | null;
  parent_id: string | null;
  is_active: boolean;
};

export type JournalLine = {
  line_no: number;
  account_id: string;
  account_code: string;
  account_name: string;
  debit: string;
  credit: string;
  description: string | null;
};

export type Journal = {
  id: string;
  number: string;
  entry_date: string;
  narration: string | null;
  source_type: string;
  reverses_id: string | null;
  reversed_by_id: string | null;
  total: string;
  lines: JournalLine[] | null;
};

export type TrialBalance = {
  as_of: string;
  rows: { account_id: string; code: string; name: string; type: AccountType; group_name: string; debit: string; credit: string }[];
  total_debit: string;
  total_credit: string;
};

export const TYPE_LABEL: Record<AccountType, string> = {
  asset: "Assets",
  liability: "Liabilities",
  equity: "Equity",
  income: "Income",
  expense: "Expenses",
};

export const TIER_LABEL: Record<Tier, string> = {
  none: "Not on your plan",
  basic: "Basic accounting",
  advanced: "Advanced accounting",
};

const inr = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const money = (v: string | number) => (Number(v) === 0 ? "" : inr.format(Number(v)));
export const moneyAlways = (v: string | number) => inr.format(Number(v));

/** GST state codes (first two digits of a GSTIN). */
export const GST_STATES: [string, string][] = [
  ["01", "Jammu and Kashmir"], ["02", "Himachal Pradesh"], ["03", "Punjab"], ["04", "Chandigarh"],
  ["05", "Uttarakhand"], ["06", "Haryana"], ["07", "Delhi"], ["08", "Rajasthan"], ["09", "Uttar Pradesh"],
  ["10", "Bihar"], ["11", "Sikkim"], ["12", "Arunachal Pradesh"], ["13", "Nagaland"], ["14", "Manipur"],
  ["15", "Mizoram"], ["16", "Tripura"], ["17", "Meghalaya"], ["18", "Assam"], ["19", "West Bengal"],
  ["20", "Jharkhand"], ["21", "Odisha"], ["22", "Chhattisgarh"], ["23", "Madhya Pradesh"], ["24", "Gujarat"],
  ["26", "Dadra and Nagar Haveli and Daman and Diu"], ["27", "Maharashtra"], ["29", "Karnataka"], ["30", "Goa"],
  ["31", "Lakshadweep"], ["32", "Kerala"], ["33", "Tamil Nadu"], ["34", "Puducherry"],
  ["35", "Andaman and Nicobar Islands"], ["36", "Telangana"], ["37", "Andhra Pradesh"], ["38", "Ladakh"],
];

/** First day of the current Indian financial year (1 April). */
export function fyStart(today = new Date()): string {
  const y = today.getMonth() >= 3 ? today.getFullYear() : today.getFullYear() - 1;
  return `${y}-04-01`;
}

export type InvoiceLine = {
  line_no: number;
  description: string;
  hsn_sac: string | null;
  quantity: string;
  unit_code: string;
  unit_price: string;
  discount_percent: string;
  taxable_value: string;
  gst_rate: string;
  cgst: string;
  sgst: string;
  igst: string;
  account_id: string;
};

export type PaymentStatus = "draft" | "unpaid" | "part_paid" | "paid" | "overdue" | "cancelled";

export type Invoice = {
  id: string;
  number: string | null;
  status: "draft" | "issued" | "cancelled";
  kind: "tax_invoice" | "bill_of_supply";
  customer_id: string;
  customer_name: string;
  customer_gstin: string | null;
  billing_address: string | null;
  project_id: string | null;
  bom_id: string | null;
  invoice_date: string;
  due_date: string | null;
  place_of_supply: string;
  supply_type: "intra" | "inter";
  subtotal: string;
  cgst: string;
  sgst: string;
  igst: string;
  round_off: string;
  total: string;
  paid: string;
  credited: string;
  balance: string;
  payment_status: PaymentStatus;
  notes: string | null;
  cancel_reason: string | null;
  lines: InvoiceLine[] | null;
  currency_code: string;
  exchange_rate: string | null;
  foreign_total: string | null;
  foreign_balance: string | null;
  export_lut: string | null;
};

export type Bill = {
  id: string;
  number: string;
  status: "posted" | "cancelled";
  supplier_id: string;
  supplier_name: string;
  supplier_gstin: string | null;
  supplier_invoice_number: string;
  bill_date: string;
  due_date: string | null;
  itc_claimed: boolean;
  subtotal: string;
  cgst: string;
  sgst: string;
  igst: string;
  total: string;
  paid: string;
  credited: string;
  balance: string;
};

export type Expense = {
  id: string;
  number: string;
  status: "posted" | "cancelled";
  expense_date: string;
  account_id: string;
  paid_from_account_id: string;
  vendor_name: string | null;
  itc_claimed: boolean;
  amount: string;
  cgst: string;
  sgst: string;
  igst: string;
  total: string;
};

export type Settlement = {
  id: string;
  number: string;
  direction: "in" | "out";
  status: "posted" | "cancelled";
  party_id: string;
  party_name: string;
  settle_date: string;
  amount: string;
  allocated: string;
  unallocated: string;
  mode: string;
  reference: string | null;
  allocations: { document_id: string; document_number: string; amount: string }[];
};

export type PartyBalance = {
  party_id: string;
  name: string;
  billed: string;
  settled: string;
  balance: string;
  advance: string;
  ageing: Record<"current" | "1_30" | "31_60" | "61_90" | "over_90", string>;
  oldest_due: string | null;
};

export type GstSummary = {
  date_from: string;
  date_to: string;
  output: { cgst: string; sgst: string; igst: string };
  input: { cgst: string; sgst: string; igst: string };
  output_by_rate: { rate: string; taxable: string; cgst: string; sgst: string; igst: string }[];
  net_payable: string;
};

export type ProjectProfit = { project_id: string; name: string; income: string; costs: string; profit: string; margin_percent: string | null };

export type LedgerView = {
  account: Account;
  date_from: string;
  date_to: string;
  opening: string;
  closing: string;
  rows: { entry_id: string; number: string; entry_date: string; narration: string | null; description: string | null; debit: string; credit: string; balance: string }[];
};

export const PAY_STATUS: Record<PaymentStatus, [string, string]> = {
  draft: ["Draft", "bg-slate-100 text-slate-700 ring-slate-300"],
  unpaid: ["Unpaid", "bg-amber-50 text-amber-800 ring-amber-300"],
  part_paid: ["Part paid", "bg-sky-50 text-sky-800 ring-sky-300"],
  paid: ["Paid", "bg-emerald-50 text-emerald-800 ring-emerald-300"],
  overdue: ["Overdue", "bg-red-50 text-red-800 ring-red-300"],
  cancelled: ["Cancelled", "bg-slate-100 text-slate-500 ring-slate-300"],
};

export const GST_RATES = ["0", "0.25", "3", "5", "12", "18", "28", "40"];

export const MODES: [string, string][] = [
  ["bank_transfer", "Bank transfer (NEFT/RTGS/IMPS)"],
  ["upi", "UPI"],
  ["cheque", "Cheque"],
  ["cash", "Cash"],
  ["card", "Card"],
  ["other", "Other"],
];

export const today = () => new Date().toISOString().slice(0, 10);

export type NoteReason = "return" | "discount" | "price_change" | "deficiency" | "other";

export const NOTE_REASONS: [NoteReason, string][] = [
  ["return", "Goods returned"],
  ["discount", "Discount after sale"],
  ["price_change", "Price correction"],
  ["deficiency", "Short or faulty supply"],
  ["other", "Other"],
];

export type AdjustmentNote = {
  id: string;
  number: string;
  kind: "credit" | "debit";
  status: "posted" | "cancelled";
  invoice_id: string | null;
  bill_id: string | null;
  document_number: string;
  party_name: string;
  note_date: string;
  reason: NoteReason;
  gst_adjusted: boolean;
  subtotal: string;
  cgst: string;
  sgst: string;
  igst: string;
  total: string;
  applied: string;
  cancel_reason: string | null;
};

export type StatementGroup = { name: string; amount: string; accounts: { account_id: string | null; code: string; name: string; amount: string }[] };

export type ProfitAndLoss = {
  date_from: string;
  date_to: string;
  income: StatementGroup[];
  expenses: StatementGroup[];
  total_income: string;
  total_expenses: string;
  profit: string;
};

export type BalanceSheet = {
  as_of: string;
  assets: StatementGroup[];
  liabilities: StatementGroup[];
  equity: StatementGroup[];
  total_assets: string;
  total_liabilities: string;
  total_equity: string;
  unclosed_profit: string;
  balanced: boolean;
};

export type FlowLine = { group: string; inflow: string; outflow: string };

export type CashFlow = {
  date_from: string;
  date_to: string;
  opening: string;
  operating: FlowLine[];
  investing: FlowLine[];
  financing: FlowLine[];
  net_operating: string;
  net_investing: string;
  net_financing: string;
  closing: string;
};

export type YearClose = { fiscal_year: string; period_end: string; journal_entry_id: string | null; journal_number: string | null; profit: string; created_at: string };
export type YearCloseStatus = { closed: YearClose[]; next_to_close: string | null; lock_date: string | null };

export type GstReturnType = "GSTR1" | "GSTR1A" | "GSTR3B" | "CMP08" | "GSTR9" | "GSTR9C";
export const GST_RETURN_LABEL: Record<GstReturnType, string> = { GSTR1: "GSTR-1", GSTR1A: "GSTR-1A", GSTR3B: "GSTR-3B", CMP08: "CMP-08", GSTR9: "GSTR-9", GSTR9C: "GSTR-9C" };
export type FiledInfo = { status: "filed" | "amending"; arn: string | null; filed_on: string; updated_at: string };
export type GstCalendar = {
  fiscal_year: string;
  gst_registration: string;
  gst_filing: string | null;
  periods: { period: string; start: string; end: string; returns: Partial<Record<GstReturnType, string>>; filed: Partial<Record<GstReturnType, FiledInfo>> }[];
};
export type GstPrepared = {
  return_type: GstReturnType;
  period: string;
  start: string;
  end: string;
  filed: FiledInfo | null;
  summary: Record<string, unknown>;
  payload: Record<string, unknown>;
};
export type Gstr2bDoc = {
  id: string;
  supplier_gstin: string;
  supplier_name: string | null;
  doc_type: "invoice" | "credit_note" | "debit_note";
  doc_number: string;
  doc_date: string;
  taxable: string;
  igst: string;
  cgst: string;
  sgst: string;
  total: string;
  itc_available: boolean;
  reverse_charge: boolean;
  ims_action: "pending" | "accepted" | "rejected";
  ims_reason: string | null;
  bill_id: string | null;
  bill_number: string | null;
  status: "matched" | "mismatch" | "missing_in_books" | "note";
  differences: Record<string, string>;
};
type Heads = { igst: string; cgst: string; sgst: string };
export type Gstr2bRecon = {
  period: string;
  imported: boolean;
  documents: Gstr2bDoc[];
  missing_in_2b: { bill_id: string; number: string; supplier_name: string; supplier_gstin: string | null; supplier_invoice_number: string; bill_date: string; igst: string; cgst: string; sgst: string }[];
  counts: Record<string, number>;
  itc_2b: Heads;
  itc_books: Heads;
};
export const periodLabel = (code: string) => /^\d{4}-\d{2}$/.test(code) ? `FY ${code}` : new Date(Number(code.slice(2)), Number(code.slice(0, 2)) - 1, 1).toLocaleDateString("en-IN", { month: "short", year: "numeric" });

export type FixedAsset = {
  id: string;
  code: string;
  name: string;
  account_id: string;
  account_name: string;
  put_to_use: string;
  cost: string;
  salvage: string;
  method: "slm" | "wdv";
  rate: string;
  opening_depreciation: string;
  depreciated: string;
  accumulated: string;
  book_value: string;
  depreciated_through: string | null;
  status: "active" | "disposed";
  disposed_on: string | null;
  disposal_amount: string | null;
  disposal_journal_id: string | null;
  notes: string | null;
};

export type DepreciationRun = {
  id: string;
  through: string;
  amount: string;
  journal_entry_id: string;
  reversal_journal_id: string | null;
  lines: { asset_id: string; code: string; name: string; date_from: string; date_to: string; amount: string }[];
};

export type BankAccountRow = {
  id: string;
  code: string;
  name: string;
  book_balance: string;
  statement_lines: number;
  unmatched: number;
  last_statement_date: string | null;
};

export type StatementLine = {
  id: string;
  txn_date: string;
  description: string;
  reference: string | null;
  amount: string;
  balance: string | null;
  status: "unmatched" | "matched" | "ignored";
  journal_line_id: string | null;
  journal_number: string | null;
};

export type BankReconciliation = {
  account_id: string;
  as_of: string;
  book_balance: string;
  deposits_not_on_statement: string;
  payments_not_on_statement: string;
  statement_not_in_books: string;
  expected_statement_balance: string;
  statement_balance: string | null;
  difference: string | null;
  statement_lines: StatementLine[];
  book_lines: {
    journal_line_id: string;
    entry_id: string;
    number: string;
    entry_date: string;
    narration: string | null;
    description: string | null;
    amount: string;
  }[];
};

export type TdsSection = {
  key: string;
  label: string;
  act_reference: string;
  old_section: string;
  rate_individual: string;
  rate_other: string;
  no_pan_rate: string;
  threshold: string;
};

export type TdsEntry = {
  id: string;
  direction: "deducted" | "suffered";
  status: "posted" | "cancelled";
  number: string;
  document_id: string | null;
  document_number: string | null;
  section: string;
  act_reference: string;
  payment_code: string | null;
  party_name: string;
  pan: string | null;
  entry_date: string;
  quarter: string;
  base_amount: string;
  rate: string;
  amount: string;
  certificate: string | null;
  challan_id: string | null;
  due_date: string | null;
};

export type TdsChallan = {
  id: string;
  period: string;
  paid_on: string;
  amount: string;
  interest: string;
  challan_number: string;
  bsr_code: string;
  journal_entry_id: string;
  entries: number;
};

export type TdsRegister = {
  fiscal_year: string;
  deducted: TdsEntry[];
  suffered: TdsEntry[];
  challans: TdsChallan[];
  to_deposit: { period: string; amount: string; due_date: string; overdue: boolean }[];
  deducted_total: string;
  deposited_total: string;
  suffered_total: string;
};

/** Currencies offered for export invoices. */
export const CURRENCIES = ["INR", "USD", "EUR", "GBP", "AED", "SGD", "AUD", "CAD", "JPY", "SAR"];
