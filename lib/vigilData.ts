import { promises as fs } from "fs";
import path from "path";

export type AnyRow = Record<string, string>;

export type TurfScore = {
  generated_at: string;
  address_id: string;
  address: string;
  neighborhood: string;
  lat: string;
  lon: string;
  current_status: string;
  event_type: string;
  score: string;
  score_band: string;
  signal_count: string;
  last_checked_at: string;
  top_reasons: string;
  recommended_action: string;
};

export type VigilData = {
  generatedAt: string;
  files: Array<{ name: string; exists: boolean; updatedAt: string; size: number }>;
  turfScores: TurfScore[];
  neighborhoods: AnyRow[];
  predictions: AnyRow[];
  sourceHits: AnyRow[];
  evidence: AnyRow[];
  reviewQueue: AnyRow[];
  availabilityEvents: AnyRow[];
  leadReadiness: AnyRow[];
  qualifiedLeads: AnyRow[];
  fieldSummary: AnyRow[];
  scoreCalibration: AnyRow[];
  sourceRuns: AnyRow[];
  arcgisLayers: AnyRow[];
  sourceCoverage: AnyRow[];
  qualificationGaps: AnyRow[];
  acquisitionTargets: AnyRow[];
  magicSummary: AnyRow[];
  providerFreshnessSummary: AnyRow[];
  frontierInstallSummary: AnyRow[];
  frontierInstallZones: AnyRow[];
  frontierZoneDoors: AnyRow[];
  frontierPublicSignalSummary: AnyRow[];
  frontierPublicSignals: AnyRow[];
  providerCheckPlan: AnyRow[];
  providerResultCaptures: AnyRow[];
  availabilityChecks: AnyRow[];
  providerFreshLeads: AnyRow[];
  kineticFreshLeads: AnyRow[];
  frontierFreshLeads: AnyRow[];
  kineticCheckQueue: AnyRow[];
  frontierCheckQueue: AnyRow[];
  providerFreshNeighborhoods: AnyRow[];
  providerWatchZones: AnyRow[];
  universeProfileSummary: AnyRow[];
  universeCellProfiles: AnyRow[];
  duplicateSuspects: AnyRow[];
  addressProfiles: AnyRow[];
  nuclearDoors: AnyRow[];
  goodDoors: AnyRow[];
  needsProviderCheck: AnyRow[];
  blockedDoors: AnyRow[];
  watchDoors: AnyRow[];
  needsPropertyTruth: AnyRow[];
  dataSpineSummary: AnyRow[];
  sourceRegistry: AnyRow[];
  sourceSnapshots: AnyRow[];
  sourceDiffEvents: AnyRow[];
  territoryFabric: AnyRow[];
  territoryCoverage: AnyRow[];
  maxDataJobs: AnyRow[];
  maxDataJobRuns: AnyRow[];
  operatorActions: AnyRow[];
  maxDataWorkerSummary: AnyRow[];
  coverageGaps: AnyRow[];
  neighborhoodClearance: AnyRow[];
  pipelineJobs: AnyRow[];
  dataStreamSummary: AnyRow[];
  dataStreamRuns: AnyRow[];
};

const OUTPUT_FILES = [
  "vigil-radar.html",
  "turf_scores.csv",
  "neighborhood_scores.csv",
  "predicted_activation_zones.csv",
  "latest_source_hits.csv",
  "source_runs.csv",
  "source_coverage.csv",
  "qualification_gaps.csv",
  "acquisition_targets.csv",
  "magic_summary.csv",
  "magic-machine.html",
  "provider_freshness_summary.csv",
  "frontier_install_summary.csv",
  "frontier_install_zones.csv",
  "frontier_zone_doors.csv",
  "frontier-install-map.html",
  "frontier_public_signal_summary.csv",
  "frontier_public_signals.csv",
  "frontier-public-signals.html",
  "provider_check_summary.csv",
  "provider_endpoint_probe.csv",
  "provider_check_plan.csv",
  "provider-check-runner.html",
  "data_stream_summary.csv",
  "data_stream_runs.csv",
  "data-streams.html",
  "arcgis_parcel_import_summary.csv",
  "provider_fresh_leads.csv",
  "kinetic_fresh_leads.csv",
  "frontier_fresh_leads.csv",
  "kinetic_check_queue.csv",
  "frontier_check_queue.csv",
  "provider_fresh_neighborhoods.csv",
  "provider_watch_zones.csv",
  "fresh-fiber.html",
  "universe_profile_summary.csv",
  "universe_cell_profiles.csv",
  "duplicate_suspects.csv",
  "address_profiles.csv",
  "nuclear_doors.csv",
  "good_doors.csv",
  "needs_provider_check.csv",
  "blocked_doors.csv",
  "watch_doors.csv",
  "needs_property_truth.csv",
  "universe-profiles.html",
  "data_spine_summary.csv",
  "source_registry.csv",
  "source_snapshots.csv",
  "source_diff_events.csv",
  "territory_fabric.csv",
  "territory_coverage.csv",
  "max_data_jobs.csv",
  "max_data_job_runs.csv",
  "operator_actions.csv",
  "max_data_worker_summary.csv",
  "operator-actions.html",
  "coverage_gaps.csv",
  "data-spine.html",
  "provider_result_template.csv",
  "neighborhood_clearance.csv",
  "cleared_neighborhoods.csv",
  "neighborhood-clearance.html",
  "pipeline_jobs.csv",
  "source-coverage.html",
  "evidence-dashboard.html",
  "evidence_review_queue.csv",
  "availability_check_queue.csv",
  "lead_readiness.csv",
  "qualified_lead_packages.csv",
  "lead-readiness.html",
  "city_fiber_serviceable.csv",
  "field_outcome_summary.csv",
  "score_calibration.csv",
  "arcgis_layers.csv",
  "turf-packages.html",
  "availability-checker.html"
];

const DATA_FILES = ["evidence.csv", "availability_checks.csv", "provider_result_captures.csv", "provider_exports/provider_workbench_results.csv"];

export const rootDir = process.cwd();
export const outputDir = path.join(rootDir, "outputs");
export const dataDir = path.join(rootDir, "data");

export async function loadVigilData(): Promise<VigilData> {
  const [
    turfScores,
    neighborhoods,
    predictions,
    sourceHits,
    sourceRuns,
    sourceCoverage,
    qualificationGaps,
    acquisitionTargets,
    magicSummary,
    providerFreshnessSummary,
    frontierInstallSummary,
    frontierInstallZones,
    frontierZoneDoors,
    frontierPublicSignalSummary,
    frontierPublicSignals,
    providerCheckPlan,
    providerResultCaptures,
    availabilityChecks,
    providerFreshLeads,
    kineticFreshLeads,
    frontierFreshLeads,
    kineticCheckQueue,
    frontierCheckQueue,
    providerFreshNeighborhoods,
    providerWatchZones,
    universeProfileSummary,
    universeCellProfiles,
    duplicateSuspects,
    addressProfiles,
    nuclearDoors,
    goodDoors,
    needsProviderCheck,
    blockedDoors,
    watchDoors,
    needsPropertyTruth,
    dataSpineSummary,
    sourceRegistry,
    sourceSnapshots,
    sourceDiffEvents,
    territoryFabric,
    territoryCoverage,
    maxDataJobs,
    maxDataJobRuns,
    operatorActions,
    maxDataWorkerSummary,
    coverageGaps,
    neighborhoodClearance,
    pipelineJobs,
    dataStreamSummary,
    dataStreamRuns,
    evidence,
    reviewQueue,
    availabilityEvents,
    leadReadiness,
    qualifiedLeads,
    fieldSummary,
    scoreCalibration,
    arcgisLayers,
    files
  ] = await Promise.all([
    readCsv<TurfScore>(path.join(outputDir, "turf_scores.csv"), 2000),
    readCsv(path.join(outputDir, "neighborhood_scores.csv")),
    readCsv(path.join(outputDir, "predicted_activation_zones.csv")),
    readCsv(path.join(outputDir, "latest_source_hits.csv")),
    readCsv(path.join(outputDir, "source_runs.csv")),
    readCsv(path.join(outputDir, "source_coverage.csv")),
    readCsv(path.join(outputDir, "qualification_gaps.csv")),
    readCsv(path.join(outputDir, "acquisition_targets.csv")),
    readCsv(path.join(outputDir, "magic_summary.csv")),
    readCsv(path.join(outputDir, "provider_freshness_summary.csv")),
    readCsv(path.join(outputDir, "frontier_install_summary.csv")),
    readCsv(path.join(outputDir, "frontier_install_zones.csv"), 1000),
    readCsv(path.join(outputDir, "frontier_zone_doors.csv"), 1000),
    readCsv(path.join(outputDir, "frontier_public_signal_summary.csv")),
    readCsv(path.join(outputDir, "frontier_public_signals.csv"), 1000),
    readCsv(path.join(outputDir, "provider_check_plan.csv"), 1000),
    readCsv(path.join(dataDir, "provider_result_captures.csv"), 1000),
    readCsv(path.join(dataDir, "availability_checks.csv"), 2000),
    readCsv(path.join(outputDir, "provider_fresh_leads.csv"), 1000),
    readCsv(path.join(outputDir, "kinetic_fresh_leads.csv"), 1000),
    readCsv(path.join(outputDir, "frontier_fresh_leads.csv"), 1000),
    readCsv(path.join(outputDir, "kinetic_check_queue.csv"), 1000),
    readCsv(path.join(outputDir, "frontier_check_queue.csv"), 1000),
    readCsv(path.join(outputDir, "provider_fresh_neighborhoods.csv"), 1000),
    readCsv(path.join(outputDir, "provider_watch_zones.csv"), 1000),
    readCsv(path.join(outputDir, "universe_profile_summary.csv")),
    readCsv(path.join(outputDir, "universe_cell_profiles.csv"), 1000),
    readCsv(path.join(outputDir, "duplicate_suspects.csv"), 1000),
    readCsv(path.join(outputDir, "address_profiles.csv"), 1000),
    readCsv(path.join(outputDir, "nuclear_doors.csv"), 1000),
    readCsv(path.join(outputDir, "good_doors.csv"), 1000),
    readCsv(path.join(outputDir, "needs_provider_check.csv"), 1000),
    readCsv(path.join(outputDir, "blocked_doors.csv"), 1000),
    readCsv(path.join(outputDir, "watch_doors.csv"), 1000),
    readCsv(path.join(outputDir, "needs_property_truth.csv"), 1000),
    readCsv(path.join(outputDir, "data_spine_summary.csv")),
    readCsv(path.join(outputDir, "source_registry.csv")),
    readCsv(path.join(outputDir, "source_snapshots.csv")),
    readCsv(path.join(outputDir, "source_diff_events.csv")),
    readCsv(path.join(outputDir, "territory_fabric.csv"), 500),
    readCsv(path.join(outputDir, "territory_coverage.csv"), 2000),
    readCsv(path.join(outputDir, "max_data_jobs.csv"), 1200),
    readCsv(path.join(outputDir, "max_data_job_runs.csv"), 1200),
    readCsv(path.join(outputDir, "operator_actions.csv"), 200),
    readCsv(path.join(outputDir, "max_data_worker_summary.csv")),
    readCsv(path.join(outputDir, "coverage_gaps.csv"), 1200),
    readCsv(path.join(outputDir, "neighborhood_clearance.csv")),
    readCsv(path.join(outputDir, "pipeline_jobs.csv")),
    readCsv(path.join(outputDir, "data_stream_summary.csv")),
    readCsv(path.join(outputDir, "data_stream_runs.csv"), 400),
    readCsv(path.join(dataDir, "evidence.csv")),
    readCsv(path.join(outputDir, "evidence_review_queue.csv")),
    readCsv(path.join(outputDir, "availability_events.csv")),
    readCsv(path.join(outputDir, "lead_readiness.csv"), 2000),
    readCsv(path.join(outputDir, "qualified_lead_packages.csv")),
    readCsv(path.join(outputDir, "field_outcome_summary.csv")),
    readCsv(path.join(outputDir, "score_calibration.csv")),
    readCsv(path.join(outputDir, "arcgis_layers.csv")),
    inspectFiles()
  ]);

  return {
    generatedAt: new Date().toISOString(),
    files,
    turfScores,
    neighborhoods,
    predictions,
    sourceHits,
    evidence,
    reviewQueue,
    availabilityEvents,
    leadReadiness,
    qualifiedLeads,
    fieldSummary,
    scoreCalibration,
    sourceRuns,
    sourceCoverage,
    qualificationGaps,
    acquisitionTargets,
    magicSummary,
    providerFreshnessSummary,
    frontierInstallSummary,
    frontierInstallZones,
    frontierZoneDoors,
    frontierPublicSignalSummary,
    frontierPublicSignals,
    providerCheckPlan,
    providerResultCaptures,
    availabilityChecks,
    providerFreshLeads,
    kineticFreshLeads,
    frontierFreshLeads,
    kineticCheckQueue,
    frontierCheckQueue,
    providerFreshNeighborhoods,
    providerWatchZones,
    universeProfileSummary,
    universeCellProfiles,
    duplicateSuspects,
    addressProfiles,
    nuclearDoors,
    goodDoors,
    needsProviderCheck,
    blockedDoors,
    watchDoors,
    needsPropertyTruth,
    dataSpineSummary,
    sourceRegistry,
    sourceSnapshots,
    sourceDiffEvents,
    territoryFabric,
    territoryCoverage,
    maxDataJobs,
    maxDataJobRuns,
    operatorActions,
    maxDataWorkerSummary,
    coverageGaps,
    neighborhoodClearance,
    pipelineJobs,
    dataStreamSummary,
    dataStreamRuns,
    arcgisLayers
  };
}

async function inspectFiles() {
  const entries = await Promise.all(
    [...OUTPUT_FILES.map((name) => ({ name, dir: outputDir })), ...DATA_FILES.map((name) => ({ name, dir: dataDir }))].map(
      async ({ name, dir }) => {
        const filePath = path.join(dir, name);
        try {
          const stat = await fs.stat(filePath);
          return {
            name,
            exists: true,
            updatedAt: stat.mtime.toISOString(),
            size: stat.size
          };
        } catch {
          return {
            name,
            exists: false,
            updatedAt: "",
            size: 0
          };
        }
      }
    )
  );
  return entries;
}

export async function readCsv<T extends AnyRow = AnyRow>(filePath: string, limit?: number): Promise<T[]> {
  try {
    if (limit !== undefined && limit <= 0) return [];
    const raw = limit ? await readCsvPrefix(filePath, limit) : await fs.readFile(filePath, "utf8");
    const rows = parseCsv(raw) as T[];
    return limit ? rows.slice(0, limit) : rows;
  } catch {
    return [];
  }
}

async function readCsvPrefix(filePath: string, limit: number) {
  const handle = await fs.open(filePath, "r");
  const chunks: Buffer[] = [];
  const buffer = Buffer.alloc(256 * 1024);
  let bytesReadTotal = 0;
  let newlineCount = 0;
  let truncated = false;

  try {
    while (newlineCount <= limit) {
      const result = await handle.read(buffer, 0, buffer.length, bytesReadTotal);
      if (result.bytesRead === 0) break;
      const chunk = Buffer.from(buffer.subarray(0, result.bytesRead));
      chunks.push(chunk);
      bytesReadTotal += result.bytesRead;
      for (const byte of chunk) {
        if (byte === 10) newlineCount += 1;
      }
      if (bytesReadTotal >= 8 * 1024 * 1024) {
        truncated = true;
        break;
      }
    }
  } finally {
    await handle.close();
  }

  let raw = Buffer.concat(chunks).toString("utf8");
  if (truncated || newlineCount > limit) {
    const lastNewline = raw.lastIndexOf("\n");
    if (lastNewline > 0) raw = raw.slice(0, lastNewline + 1);
  }
  return raw;
}

export function parseCsv(raw: string): AnyRow[] {
  const rows = parseCsvRows(raw.replace(/^\uFEFF/, ""));
  if (rows.length === 0) return [];
  const headers = rows[0].map((header) => header.trim());
  return rows
    .slice(1)
    .filter((row) => row.some((value) => value.trim()))
    .map((row) => {
      const item: AnyRow = {};
      headers.forEach((header, index) => {
        item[header] = row[index] ?? "";
      });
      return item;
    });
}

function parseCsvRows(raw: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;

  for (let index = 0; index < raw.length; index += 1) {
    const char = raw[index];
    const next = raw[index + 1];

    if (quoted) {
      if (char === '"' && next === '"') {
        field += '"';
        index += 1;
      } else if (char === '"') {
        quoted = false;
      } else {
        field += char;
      }
      continue;
    }

    if (char === '"') {
      quoted = true;
    } else if (char === ",") {
      row.push(field);
      field = "";
    } else if (char === "\n") {
      row.push(field.replace(/\r$/, ""));
      rows.push(row);
      row = [];
      field = "";
    } else {
      field += char;
    }
  }

  if (field.length > 0 || row.length > 0) {
    row.push(field.replace(/\r$/, ""));
    rows.push(row);
  }

  return rows;
}

export function numberValue(value: string | number | undefined) {
  const parsed = Number(value ?? 0);
  return Number.isFinite(parsed) ? parsed : 0;
}
