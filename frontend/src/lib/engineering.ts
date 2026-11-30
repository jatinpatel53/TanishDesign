// Types for the string check API (mirrors backend/app/engineering/schemas.py).

export type RunStatus = "pass" | "warning" | "incomplete" | "fail" | "unsupported";
export type Severity = "info" | "warning" | "fail" | "incomplete";

export type Finding = {
  rule_id: string;
  severity: Severity;
  title: string;
  explanation: string;
  remediation: string | null;
  mppt: number | null;
  trace: Record<string, unknown>;
};

export type RunSummary = {
  id: string;
  revision_number: number;
  status: RunStatus;
  calculation_type: string;
  engine_version: string;
  ruleset_id: string;
  ruleset_version: string;
  inverter_name: string | null;
  origin: "api" | "batch";
  created_by_name: string | null;
  created_at: string;
};

export type MpptRow = {
  mppt: number;
  modules_per_string: number;
  strings: number;
  string_voc_cold_v?: string;
  string_vmp_hot_v?: string;
  string_vmp_cold_v?: string;
  mppt_isc_hot_a?: string;
  mppt_imp_a?: string;
};

export type Run = RunSummary & {
  method: string;
  request: {
    inverter_product_id: string;
    inverter_spec_version_id: string;
    inverter_count: number;
    mppts: { mppt: number; modules_per_string: number; strings: number }[];
    conditions: { min_cell_temp_c: string | null; max_cell_temp_c: string | null; note: string | null };
  };
  input_snapshot: Record<string, unknown>;
  outputs: {
    mppts: MpptRow[];
    modules_connected: number;
    dc_capacity_kwp?: string;
    dc_ac_ratio?: string;
    module_voc_cold_v?: string;
    module_vmp_hot_v?: string;
    module_vmp_cold_v?: string;
    module_isc_hot_a?: string;
  };
  findings: Finding[];
  assumptions: string[];
  rerun_of: string | null;
};

export const STATUS_LABEL: Record<RunStatus, string> = {
  pass: "Pass",
  warning: "Pass with warnings",
  incomplete: "Incomplete",
  fail: "Fail",
  unsupported: "Not supported",
};

export const STATUS_STYLE: Record<RunStatus | Severity, string> = {
  pass: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  info: "bg-emerald-50 text-emerald-800 ring-emerald-200",
  warning: "bg-amber-50 text-amber-900 ring-amber-200",
  incomplete: "bg-slate-100 text-slate-700 ring-slate-300",
  unsupported: "bg-slate-100 text-slate-700 ring-slate-300",
  fail: "bg-red-50 text-red-800 ring-red-200",
};

export const SEVERITY_LABEL: Record<Severity, string> = {
  info: "OK",
  warning: "Warning",
  incomplete: "Missing data",
  fail: "Fail",
};

/** Worst first, so the things to fix are at the top. */
export const SEVERITY_ORDER: Record<Severity, number> = { fail: 0, incomplete: 1, warning: 2, info: 3 };
