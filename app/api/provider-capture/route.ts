import { promises as fs } from "fs";
import path from "path";
import { NextRequest, NextResponse } from "next/server";
import { parseCsv } from "@/lib/vigilData";

export const dynamic = "force-dynamic";

type ProviderCaptureBody = Record<string, string | number | boolean | null | undefined>;

const CAPTURE_HEADERS = [
  "captured_at",
  "checked_at",
  "batch_id",
  "address_id",
  "provider_id",
  "provider",
  "status",
  "runner_status",
  "source",
  "source_file",
  "check_url",
  "address",
  "city",
  "state",
  "zip",
  "notes"
];

const EXPORT_HEADERS = [
  "checked_at",
  "batch_id",
  "address_id",
  "provider_id",
  "provider",
  "result_status",
  "runner_status",
  "source",
  "check_url",
  "address",
  "city",
  "state",
  "zip",
  "result_notes"
];

const AVAILABILITY_HEADERS = ["checked_at", "address_id", "provider", "status", "source", "notes"];

const PLAN_HEADERS = [
  "generated_at",
  "batch_id",
  "rank",
  "provider_id",
  "provider",
  "address_id",
  "address",
  "city",
  "state",
  "zip",
  "route_cell",
  "lat",
  "lon",
  "priority_score",
  "check_url",
  "check_method",
  "runner_status",
  "result_status",
  "result_notes"
];

const AVAILABILITY_STATUSES = new Set(["yes", "no", "coming_soon", "address_not_found", "unknown"]);
const CAPTURE_STATUSES = new Set([
  ...AVAILABILITY_STATUSES,
  "blocked_or_rate_limited",
  "captcha",
  "network_error",
  "needs_review"
]);

export async function POST(request: NextRequest) {
  const body = (await request.json().catch(() => ({}))) as ProviderCaptureBody;
  const addressId = value(body.address_id);
  const providerId = normalizeProviderId(value(body.provider_id) || value(body.provider));
  const status = normalizeStatus(value(body.status));
  if (!addressId || !providerId || !status) {
    return NextResponse.json(
      { ok: false, message: "address_id, provider/provider_id, and a supported status are required." },
      { status: 400 }
    );
  }

  const now = new Date().toISOString().slice(0, 19);
  const checkedAt = value(body.checked_at) || now;
  const provider = value(body.provider) || providerName(providerId);
  const notes = value(body.notes || body.result_notes);
  const sourceFile = "provider_workbench_results.csv";
  const source = "provider_capture_workbench";

  const captureRow = {
    captured_at: now,
    checked_at: checkedAt,
    batch_id: value(body.batch_id),
    address_id: addressId,
    provider_id: providerId,
    provider,
    status,
    runner_status: AVAILABILITY_STATUSES.has(status) ? "captured" : status,
    source,
    source_file: sourceFile,
    check_url: value(body.check_url),
    address: value(body.address),
    city: value(body.city),
    state: value(body.state),
    zip: value(body.zip),
    notes
  };

  const exportRow = {
    checked_at: checkedAt,
    batch_id: captureRow.batch_id,
    address_id: addressId,
    provider_id: providerId,
    provider,
    result_status: status,
    runner_status: captureRow.runner_status,
    source,
    check_url: captureRow.check_url,
    address: captureRow.address,
    city: captureRow.city,
    state: captureRow.state,
    zip: captureRow.zip,
    result_notes: notes
  };

  const root = process.cwd();
  const capturePath = path.join(root, "data", "provider_result_captures.csv");
  const exportPath = path.join(root, "data", "provider_exports", sourceFile);
  const availabilityPath = path.join(root, "data", "availability_checks.csv");
  const planPath = path.join(root, "outputs", "provider_check_plan.csv");

  const captureRows = await readRows(capturePath);
  captureRows.push(captureRow);
  await writeRows(capturePath, CAPTURE_HEADERS, captureRows);

  const exportRows = await readRows(exportPath);
  exportRows.push(exportRow);
  await writeRows(exportPath, EXPORT_HEADERS, exportRows);

  let availabilityRowsWritten = 0;
  if (AVAILABILITY_STATUSES.has(status)) {
    const availabilityRows = await readRows(availabilityPath);
    const availabilityRow = {
      checked_at: checkedAt,
      address_id: addressId,
      provider,
      status,
      source,
      notes
    };
    const key = rowKey(availabilityRow, AVAILABILITY_HEADERS);
    if (!availabilityRows.some((row) => rowKey(row, AVAILABILITY_HEADERS) === key)) {
      availabilityRows.push(availabilityRow);
      availabilityRows.sort((a, b) =>
        `${a.checked_at || ""}|${a.address_id || ""}|${a.provider || ""}`.localeCompare(
          `${b.checked_at || ""}|${b.address_id || ""}|${b.provider || ""}`
        )
      );
      await writeRows(availabilityPath, AVAILABILITY_HEADERS, availabilityRows);
      availabilityRowsWritten = 1;
    }
  }

  await markPlanRow(planPath, addressId, providerId, status, notes);

  return NextResponse.json({
    ok: true,
    captureRowsWritten: 1,
    exportRowsWritten: 1,
    availabilityRowsWritten,
    status
  });
}

function value(input: unknown) {
  return String(input ?? "").trim();
}

function normalizeProviderId(input: string) {
  const text = input.toLowerCase();
  if (text.includes("frontier")) return "frontier";
  if (text.includes("kinetic") || text.includes("windstream")) return "kinetic";
  return text;
}

function providerName(providerId: string) {
  if (providerId === "frontier") return "Frontier Fiber";
  if (providerId === "kinetic") return "Kinetic by Windstream";
  return providerId;
}

function normalizeStatus(input: string) {
  const text = input.trim().toLowerCase().replace(/\s+/g, "_").replace(/-/g, "_");
  const aliases: Record<string, string> = {
    y: "yes",
    available: "yes",
    serviceable: "yes",
    fiber: "yes",
    n: "no",
    unavailable: "no",
    not_available: "no",
    not_serviceable: "no",
    comingsoon: "coming_soon",
    preorder: "coming_soon",
    pre_order: "coming_soon",
    planned: "coming_soon",
    not_found: "address_not_found",
    bad_address: "address_not_found",
    blocked: "blocked_or_rate_limited",
    rate_limited: "blocked_or_rate_limited",
    bot_protected: "blocked_or_rate_limited"
  };
  const normalized = aliases[text] || text;
  return CAPTURE_STATUSES.has(normalized) ? normalized : "";
}

async function readRows(filePath: string) {
  try {
    const raw = await fs.readFile(filePath, "utf8");
    return parseCsv(raw);
  } catch {
    return [];
  }
}

async function writeRows(filePath: string, headers: string[], rows: Array<Record<string, string>>) {
  await fs.mkdir(path.dirname(filePath), { recursive: true });
  const csv = [headers.join(","), ...rows.map((row) => headers.map((header) => csvCell(row[header] || "")).join(","))].join("\n") + "\n";
  await fs.writeFile(filePath, csv, "utf8");
}

async function markPlanRow(filePath: string, addressId: string, providerId: string, status: string, notes: string) {
  const rows = await readRows(filePath);
  if (!rows.length) return;
  let changed = false;
  const nextRows = rows.map((row) => {
    if (row.address_id !== addressId || normalizeProviderId(row.provider_id || row.provider || "") !== providerId) return row;
    changed = true;
    return {
      ...row,
      runner_status: AVAILABILITY_STATUSES.has(status) ? "captured" : status,
      result_status: status,
      result_notes: notes
    };
  });
  if (changed) await writeRows(filePath, PLAN_HEADERS, nextRows);
}

function rowKey(row: Record<string, string>, headers: string[]) {
  return headers.map((header) => row[header] || "").join("|");
}

function csvCell(value: string) {
  if (!/[",\n\r]/.test(value)) return value;
  return `"${value.replace(/"/g, '""')}"`;
}
