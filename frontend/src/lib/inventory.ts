// Mirrors backend/app/inventory/router.py.
export type Warehouse = {
  id: string;
  code: string;
  name: string;
  city: string | null;
  state: string | null;
  is_active: boolean;
  created_at: string;
};

export type Balance = { warehouse_id: string; warehouse_code: string; warehouse_name: string; on_hand: string };

export type StockItem = {
  id: string;
  product_id: string | null;
  sku: string;
  name: string;
  unit_code: string;
  reorder_level: string | null;
  is_active: boolean;
  shared: boolean;
  partner_price: string | null;
  on_hand: string;
  below_reorder: boolean;
  balances: Balance[];
  created_at: string;
};

export type Movement = {
  id: string;
  warehouse_id: string;
  warehouse_code: string;
  item_id: string;
  item_sku: string;
  item_name: string;
  unit_code: string;
  kind: "receipt" | "issue" | "adjustment" | "transfer_out" | "transfer_in" | "reversal";
  quantity: string;
  balance_after: string;
  unit_cost: string | null;
  currency_code: string | null;
  reference: string | null;
  note: string | null;
  transfer_id: string | null;
  reverses_id: string | null;
  reversed_by_id: string | null;
  created_by_name: string;
  created_at: string;
};

export type MovementPage = { items: Movement[]; next_cursor: string | null };
export type Posted = { movements: Movement[]; replayed: boolean };

export const KIND_LABEL: Record<Movement["kind"], string> = {
  receipt: "Received",
  issue: "Issued",
  adjustment: "Adjusted",
  transfer_out: "Transfer out",
  transfer_in: "Transfer in",
  reversal: "Reversal",
};

export const UNIT_LABEL: Record<string, string> = { nos: "nos", set: "sets", m: "m", kg: "kg", lot: "lots" };

/** "12.500" → "12.5", "40.000" → "40". */
export function qty(v: string): string {
  const n = Number(v);
  return n.toLocaleString("en-IN", { maximumFractionDigits: 3 });
}

export const INVENTORY_WRITER_ROLES = new Set(["owner", "admin", "warehouse", "procurement"]);

export function newKey(): string {
  return `ui-${crypto.randomUUID()}`;
}
