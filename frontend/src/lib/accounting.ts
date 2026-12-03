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
