"use client";

import {
  AlertTriangle,
  ArrowUpRight,
  Boxes,
  CheckCircle2,
  ChevronRight,
  ClipboardList,
  Database,
  FileSearch,
  Gauge,
  Layers3,
  Loader2,
  Map,
  Play,
  Radar,
  RadioTower,
  RefreshCw,
  Route,
  Zap,
  SatelliteDish,
  Search,
  Settings,
  ShieldCheck,
  Target,
  TerminalSquare,
  Users
} from "lucide-react";
import type { ComponentType, ReactNode } from "react";
import { useMemo, useState } from "react";
import type { AnyRow, TurfScore, VigilData } from "@/lib/vigilData";

type View = "command" | "frontier" | "fresh" | "capture" | "universe" | "spine" | "magic" | "hoods" | "radar" | "sources" | "evidence" | "predictions" | "leads" | "turf" | "field" | "settings";

const views: Array<{ id: View; label: string; icon: ComponentType<{ size?: number }> }> = [
  { id: "command", label: "Command", icon: Gauge },
  { id: "frontier", label: "Frontier", icon: Map },
  { id: "fresh", label: "Fresh Fiber", icon: Zap },
  { id: "capture", label: "Capture", icon: CheckCircle2 },
  { id: "universe", label: "Universe", icon: Map },
  { id: "spine", label: "Spine", icon: Database },
  { id: "magic", label: "Magic", icon: Target },
  { id: "hoods", label: "Hoods", icon: Route },
  { id: "radar", label: "Radar", icon: Radar },
  { id: "sources", label: "Sources", icon: SatelliteDish },
  { id: "evidence", label: "Evidence", icon: FileSearch },
  { id: "predictions", label: "Predictions", icon: RadioTower },
  { id: "leads", label: "Leads", icon: ShieldCheck },
  { id: "turf", label: "Turf", icon: Route },
  { id: "field", label: "Field", icon: Users },
  { id: "settings", label: "System", icon: Settings }
];

const commandGroups = [
  { id: "hardTruthSweep", label: "Hard truth sweep", icon: Target, note: "Run parcel truth, provider intake, freshness, door profiles, readiness, coverage, and dashboards." },
  { id: "dataStreams", label: "Data streams", icon: SatelliteDish, note: "Run the lane orchestrator: provider queues, public data, Census, imports, scoring, and status." },
  { id: "maxDataRefresh", label: "Max data refresh", icon: Radar, note: "Run address backfill, source scan, dispatch refresh, and data spine." },
  { id: "frontierPublicSignals", label: "Frontier public signals", icon: SatelliteDish, note: "Mine municipal/council/contractor Frontier construction notices." },
  { id: "frontierInstallZones", label: "Frontier install zones", icon: Map, note: "Rank Frontier-first install hot zones and build the map/worklist." },
  { id: "providerFreshness", label: "Fresh fiber", icon: Zap, note: "Build Kinetic and Frontier freshness leads, queues, and watch zones." },
  { id: "providerCaptureRefresh", label: "Capture refresh", icon: CheckCircle2, note: "Import saved provider captures, rebuild freshness, queues, profiles, and operator outputs." },
  { id: "providerCheckPlan", label: "Provider check plan", icon: CheckCircle2, note: "Probe Frontier/Kinetic pages and build the result-capture plan." },
  { id: "universeProfiles", label: "Universe profiles", icon: Map, note: "Build address profiles, duplicate audit, and route-cell coverage." },
  { id: "dataSpine", label: "Data spine", icon: Database, note: "Build territory fabric, source registry, snapshots, diffs, and max-data jobs." },
  { id: "maxDataJobs", label: "Gate max jobs", icon: ClipboardList, note: "Inspect the max-data queue and build the operator action board." },
  { id: "dispatchRefresh", label: "Dispatch refresh", icon: Users, note: "Export warehouse, score addresses, rebuild 10-rep batches." },
  { id: "intelligence", label: "SQLite brain", icon: Database, note: "Run native scoring, readiness, gap, and dispatch generation." },
  { id: "quick", label: "Quick refresh", icon: RefreshCw, note: "Rebuild evidence, scores, predictions, packages." },
  { id: "all", label: "Full source scan", icon: Play, note: "Slow crawl plus full rebuild." },
  { id: "cityFiber", label: "Import city fiber", icon: Layers3, note: "Pull public City Fiber serviceable locations." },
  { id: "marketQuality", label: "Import buyer data", icon: Gauge, note: "Pull Census ZIP income, owner-occupied, and remote-work signals." },
  { id: "arcgisParcels", label: "Import ArcGIS parcels", icon: Boxes, note: "Pull public Montgomery County parcel, owner, and property suppression truth." },
  { id: "parcelCsv", label: "Import parcels", icon: Boxes, note: "Normalize county parcel exports into owner/property suppression truth." },
  { id: "providerResults", label: "Import provider results", icon: CheckCircle2, note: "Append checked provider statuses into availability history." },
  { id: "overtureAddresses", label: "Import addresses", icon: Map, note: "Pull bulk Overture address points for scale." },
  { id: "overtureTiles", label: "Tile import", icon: Database, note: "Resume tiled all-address ingestion into SQLite." },
  { id: "addressBackfill", label: "Address backfill", icon: Map, note: "Run repeated Overture tile batches toward the full 180-mile universe." },
  { id: "addressBackfillFast", label: "Fast backfill", icon: Map, note: "Parallel Overture tile batches without giant CSV export every run." },
  { id: "fullMachineLoop", label: "Full machine loop", icon: Radar, note: "Fast backfill, provider imports, dispatch refresh, magic exports, dashboard." },
  { id: "loop", label: "Run loop", icon: Radar, note: "Run one always-on cycle: random address backfill, dispatch refresh, source scan." },
  { id: "warehouse", label: "Init warehouse", icon: Boxes, note: "Initialize SQLite and merge current CSV rows." },
  { id: "sources", label: "Fast source scan", icon: SatelliteDish, note: "Bounded public pages, PDF links, and GIS metadata." },
  { id: "fullSources", label: "Deep source scan", icon: FileSearch, note: "Slower crawl for deeper public-document hunting." },
  { id: "evidence", label: "Build evidence", icon: FileSearch, note: "Normalize source hits into confidence-weighted signals." },
  { id: "score", label: "Score turf", icon: Target, note: "Rebuild address and neighborhood scores." },
  { id: "predictions", label: "Predict zones", icon: RadioTower, note: "Find pre-knock and watch candidates." },
  { id: "leadReadiness", label: "Lead readiness", icon: ShieldCheck, note: "Block HOA/access risks and rank qualified leads." },
  { id: "qualificationGaps", label: "Gap report", icon: AlertTriangle, note: "Show which ZIPs still need parcel, buyer, or provider truth." },
  { id: "magicMachine", label: "Magic machine", icon: Target, note: "Build the ranked truth-acquisition plan and provider result template." },
  { id: "neighborhoodClearance", label: "Clear hoods", icon: Route, note: "Compile whole-neighborhood clearance status and pipeline jobs." },
  { id: "sourceCoverage", label: "Source coverage", icon: Database, note: "Show what is pulling, partial, missing, or needs export." },
  { id: "supabaseSync", label: "Sync Supabase", icon: Database, note: "Mirror current outputs to Supabase when credentials are configured." },
  { id: "packages", label: "Build packages", icon: ClipboardList, note: "Create rep-ready turf lists." },
  { id: "availabilityQueue", label: "Availability queue", icon: CheckCircle2, note: "Prepare direct provider check queue." },
  { id: "dispatchPrep", label: "Dispatch prep", icon: Users, note: "Split probe and provider-check batches for 10 slots." },
  { id: "outcomes", label: "Analyze field", icon: Users, note: "Update outcomes, experiments, and calibration." },
  { id: "arcgis", label: "Discover GIS", icon: Layers3, note: "List public ArcGIS services and layers." }
];

const bandTone: Record<string, string> = {
  hot: "hot",
  warm: "warm",
  watch: "watch",
  cold: "cold"
};

export function VigilCommandCenter({ initialData }: { initialData: VigilData }) {
  const [data, setData] = useState(initialData);
  const [view, setView] = useState<View>("command");
  const [query, setQuery] = useState("");
  const [running, setRunning] = useState("");
  const [runOutput, setRunOutput] = useState("");
  const [runError, setRunError] = useState("");
  const [captureDrafts, setCaptureDrafts] = useState<Record<string, { notes?: string }>>({});
  const [captureSaving, setCaptureSaving] = useState("");
  const [captureMessage, setCaptureMessage] = useState("");

  const metrics = useMemo(() => getMetrics(data), [data]);
  const topScores = useMemo(() => filteredScores(data.turfScores, query).slice(0, 120), [data.turfScores, query]);
  const hotScores = data.turfScores.filter((score) => score.score_band === "hot" || Number(score.score) >= 75);
  const latestFiles = data.files.filter((file) => file.exists).slice(0, 12);

  async function refreshData() {
    const response = await fetch("/api/data", { cache: "no-store" });
    if (response.ok) setData(await response.json());
  }

  async function runCommand(command: string) {
    setRunning(command);
    setRunError("");
    setRunOutput("");
    try {
      const response = await fetch("/api/run", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ command })
      });
      const result = await response.json();
      if (!response.ok || !result.ok) {
        setRunError(result.stderr || result.message || "Command failed.");
      } else {
        setRunOutput(result.stdout || "Command finished.");
      }
      await refreshData();
    } catch (error) {
      setRunError(error instanceof Error ? error.message : "Command failed.");
    } finally {
      setRunning("");
    }
  }

  function updateCaptureNotes(row: AnyRow, notes: string) {
    const key = captureKey(row);
    setCaptureDrafts((current) => ({ ...current, [key]: { ...current[key], notes } }));
  }

  async function saveProviderCapture(row: AnyRow, status: string) {
    const key = captureKey(row);
    setCaptureSaving(`${key}:${status}`);
    setCaptureMessage("");
    try {
      const response = await fetch("/api/provider-capture", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          ...row,
          status,
          notes: captureDrafts[key]?.notes || row.result_notes || ""
        })
      });
      const result = await response.json();
      if (!response.ok || !result.ok) {
        setCaptureMessage(result.message || "Capture save failed.");
      } else {
        setCaptureMessage(`Saved ${status} for ${row.provider || row.provider_id} at ${row.address || row.address_id}.`);
        await refreshData();
      }
    } catch (error) {
      setCaptureMessage(error instanceof Error ? error.message : "Capture save failed.");
    } finally {
      setCaptureSaving("");
    }
  }

  return (
    <main className="vigil-shell">
      <aside className="vigil-sidebar">
        <div className="vigil-brand">
          <div className="vigil-mark"><Radar size={27} /></div>
          <div>
            <strong>VIGIL</strong>
            <span>Field intelligence</span>
          </div>
        </div>

        <nav className="vigil-nav" aria-label="VIGIL sections">
          {views.map((item) => {
            const Icon = item.icon;
            return (
              <button key={item.id} className={view === item.id ? "active" : ""} onClick={() => setView(item.id)}>
                <Icon size={18} />
                <span>{item.label}</span>
                <ChevronRight size={15} />
              </button>
            );
          })}
        </nav>

        <section className="vigil-side-status">
          <p>Local loop</p>
          <strong>{metrics.readyFiles}/{data.files.length}</strong>
          <span>generated files ready</span>
        </section>
      </aside>

      <section className="vigil-main">
        <header className="vigil-topbar">
          <div>
            <p className="eyebrow">Dayton test market</p>
            <h1>{titleFor(view)}</h1>
          </div>
          <div className="vigil-top-actions">
            <label className="vigil-search">
              <Search size={17} />
              <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search address, signal, source..." />
            </label>
            <button className="icon-btn" onClick={refreshData} title="Refresh dashboard data">
              <RefreshCw size={18} />
            </button>
          </div>
        </header>

        {view === "command" && (
          <section className="vigil-view">
            <div className="kpi-grid">
              <Kpi label="Addresses scored" value={metrics.addressCount} tone="green" />
              <Kpi label="Hot turf" value={hotScores.length} tone="pink" />
              <Kpi label="Qualified leads" value={data.qualifiedLeads.length} tone="purple" />
              <Kpi label="Evidence rows" value={data.evidence.length} tone="gold" />
              <Kpi label="Review queue" value={data.reviewQueue.length} tone="red" />
            </div>

            <div className="command-layout">
              <Panel title="Pipeline Controls" note="Run the local engine without leaving the control room." action={<TerminalSquare size={18} />}>
                <div className="command-grid">
                  {commandGroups.map((command) => {
                    const Icon = command.icon;
                    const busy = running === command.id;
                    return (
                      <button key={command.id} className="command-card" onClick={() => runCommand(command.id)} disabled={Boolean(running)}>
                        <Icon size={21} />
                        <strong>{command.label}</strong>
                        <span>{command.note}</span>
                        {busy ? <Loader2 className="spin" size={17} /> : <Play size={17} />}
                      </button>
                    );
                  })}
                </div>
              </Panel>

              <Panel title="Run Console" note={running ? `Running ${running}...` : "Latest command output."}>
                <pre className={`run-console ${runError ? "error" : ""}`}>{runError || runOutput || "No command has run from this UI yet."}</pre>
              </Panel>
            </div>

            <div className="split-grid">
              <Panel title="Top Turf Now" note="Highest-scored addresses from the latest run." action={<Target size={18} />}>
                <ScoreList scores={data.turfScores.slice(0, 8)} />
              </Panel>
              <Panel title="System Outputs" note="Generated local artifacts." action={<Database size={18} />}>
                <FileList files={latestFiles} />
              </Panel>
            </div>
          </section>
        )}

        {view === "frontier" && (
          <section className="vigil-view">
            <div className="kpi-grid">
              {data.frontierInstallSummary.slice(0, 3).map((item) => (
                <Kpi
                  key={item.metric}
                  label={item.metric}
                  value={item.value || "0"}
                  tone={item.status === "active" || item.status === "ready" || item.status === "preferred" ? "green" : "gold"}
                />
              ))}
              <Kpi label="Frontier queue" value={data.frontierCheckQueue.length} tone="purple" />
              <Kpi label="Frontier fresh" value={data.frontierFreshLeads.length} tone="pink" />
            </div>
            <Panel title="Frontier Install Map" note="Hot zones for install hunting. Public signal plus Frontier check density plus door fit plus drive distance." action={<a className="panel-link" href="/api/output/frontier-install-map.html" target="_blank">Open map <ArrowUpRight size={14} /></a>}>
              <GenericTable
                rows={filterRows(data.frontierInstallZones, query).slice(0, 160)}
                columns={["rank", "heat_band", "city", "state", "zip", "distance_from_dayton_mi", "drive_band", "frontier_queue_count", "snapshot_gap_count", "owner_occupied_count", "single_family_count", "frontier_source_hit_count", "frontier_public_signal_count", "install_heat_score", "recommended_action", "why_this_zone"]}
              />
            </Panel>
            <div className="split-grid">
              <Panel title="First Doors To Baseline" note="Capture Frontier no/soon/not-found now so future yes is provably fresh.">
                <GenericTable
                  rows={filterRows(data.frontierZoneDoors, query).slice(0, 160)}
                  columns={["zone_rank", "door_rank", "address", "city", "zip", "distance_from_dayton_mi", "frontier_queue_rank", "door_score", "owner_occupied_status", "property_type", "recommended_action", "check_url"]}
                />
              </Panel>
              <Panel title="Frontier Fresh Leads" note="Only proven flips. Empty is honest until baseline checks start coming back.">
                <GenericTable
                  rows={filterRows(data.frontierFreshLeads, query).slice(0, 120)}
                  columns={["rank", "freshness_bucket", "freshness_age_hours", "address", "city", "zip", "previous_status", "current_status", "first_seen_available_at", "rep_action", "why_now"]}
                />
              </Panel>
            </div>
            <Panel title="Frontier Public Install Signals" note="Municipal notices, council packets, and contractor references. These steer the hunt; they are not confirmed sellable doors." action={<a className="panel-link" href="/api/output/frontier-public-signals.html" target="_blank">Open evidence <ArrowUpRight size={14} /></a>}>
              <GenericTable
                rows={filterRows(data.frontierPublicSignals, query).slice(0, 120)}
                columns={["confidence", "install_stage", "city", "state", "zip", "published_at", "freshness_hint", "title", "snippet", "url"]}
              />
            </Panel>
          </section>
        )}

        {view === "fresh" && (
          <section className="vigil-view">
            <div className="kpi-grid">
              {data.providerFreshnessSummary.slice(0, 7).map((item) => (
                <Kpi
                  key={item.metric}
                  label={item.metric}
                  value={item.value || "0"}
                  tone={item.status === "ready" ? "green" : item.status === "needs_checks" || item.status === "not_ready" || item.status === "thin" ? "red" : "gold"}
                />
              ))}
            </div>
            <Panel title="Fresh Provider Leads" note="Only Kinetic/Frontier rows with imported availability evidence. Money signal is new yes." action={<a className="panel-link" href="/api/output/fresh-fiber.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
              <GenericTable
                rows={filterRows(data.providerFreshLeads, query).slice(0, 160)}
                columns={["rank", "provider", "freshness_bucket", "freshness_age_hours", "address", "city", "zip", "previous_status", "current_status", "first_seen_available_at", "rep_action", "why_now"]}
              />
            </Panel>
            <div className="split-grid">
              <Panel title="Kinetic Check Queue" note="Work this repeatedly, then import results.">
                <GenericTable
                  rows={filterRows(data.kineticCheckQueue, query).slice(0, 120)}
                  columns={["queue_rank", "check_tier", "address", "city", "state", "zip", "route_cell", "priority_score", "last_status", "check_url"]}
                />
              </Panel>
              <Panel title="Frontier Check Queue" note="Work this repeatedly, then import results.">
                <GenericTable
                  rows={filterRows(data.frontierCheckQueue, query).slice(0, 120)}
                  columns={["queue_rank", "check_tier", "address", "city", "state", "zip", "route_cell", "priority_score", "last_status", "check_url"]}
                />
              </Panel>
            </div>
            <div className="split-grid">
              <Panel title="Provider Neighborhoods" note="Fresh dispatch cells and check-heavy cells by provider.">
                <GenericTable
                  rows={filterRows(data.providerFreshNeighborhoods, query).slice(0, 120)}
                  columns={["rank", "provider", "status", "route_cell", "city", "zip", "fresh_lead_count", "queue_count", "priority_score", "recommended_action", "details"]}
                />
              </Panel>
              <Panel title="Watch Zones" note="Areas that need first Kinetic/Frontier snapshots before they can become fresh leads.">
                <GenericTable
                  rows={filterRows(data.providerWatchZones, query).slice(0, 120)}
                  columns={["rank", "provider", "watch_type", "route_cell", "city", "zip", "queued_count", "priority_score", "recommended_action", "details"]}
                />
              </Panel>
            </div>
          </section>
        )}

        {view === "capture" && (
          <section className="vigil-view">
            <div className="kpi-grid">
              <Kpi label="Planned checks" value={data.providerCheckPlan.length} tone="gold" />
              <Kpi label="Captured rows" value={data.providerResultCaptures.length} tone="green" />
              <Kpi label="Availability history" value={data.availabilityChecks.length} tone="purple" />
              <Kpi label="Fresh flips" value={data.providerFreshLeads.length} tone="pink" />
              <Kpi label="Good doors" value={data.goodDoors.length + data.nuclearDoors.length} tone="green" />
            </div>
            <ProviderCaptureStation
              rows={filterRows(data.providerCheckPlan.length ? data.providerCheckPlan : [...data.kineticCheckQueue, ...data.frontierCheckQueue], query).slice(0, 160)}
              recentCaptures={data.providerResultCaptures.slice(-80).reverse()}
              drafts={captureDrafts}
              saving={captureSaving}
              message={captureMessage}
              onNotes={updateCaptureNotes}
              onSave={saveProviderCapture}
            />
            <Panel title="Refresh After A Batch" note="After saving several checks, run this to promote confirmed flips into fresh leads and door profiles.">
              <button className="primary-action" onClick={() => runCommand("providerCaptureRefresh")} disabled={Boolean(running)}>
                {running === "providerCaptureRefresh" ? <Loader2 className="spin" size={17} /> : <RefreshCw size={17} />}
                <span>{running === "providerCaptureRefresh" ? "Refreshing captures..." : "Import captures and rescore"}</span>
              </button>
            </Panel>
          </section>
        )}

        {view === "universe" && (
          <section className="vigil-view">
            <div className="kpi-grid">
              {data.universeProfileSummary.slice(0, 10).map((item) => (
                <Kpi
                  key={item.metric}
                  label={item.metric}
                  value={item.value || "0"}
                  tone={item.status === "clean" || item.status === "active" ? "green" : item.status === "missing" || item.status === "not_done" ? "red" : "gold"}
                />
              ))}
            </div>
            <Panel title="Address Profiles" note="Qualification profile base for the current universe. Full CSV is generated; dashboard shows the first slice." action={<a className="panel-link" href="/api/output/universe-profiles.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
              <GenericTable
                rows={filterRows(data.addressProfiles, query).slice(0, 120)}
                columns={["door_grade", "door_score", "profile_verdict", "address", "city", "zip", "provider_score", "freshness_score", "property_fit_score", "access_risk_score", "confidence", "next_needed_data", "profile_reasons"]}
              />
            </Panel>
            <div className="split-grid">
              <Panel title="Good Door Candidates" note="Best property-fit doors after provider truth. Empty is honest until fresh availability exists.">
                <GenericTable
                  rows={filterRows([...data.nuclearDoors, ...data.goodDoors], query).slice(0, 120)}
                  columns={["door_grade", "door_score", "profile_verdict", "address", "city", "zip", "frontier_status", "kinetic_status", "owner_occupied_status", "property_type", "confidence", "profile_reasons"]}
                />
              </Panel>
              <Panel title="Needs Provider Check" note="Strongest next work queue for creating Kinetic/Frontier snapshots.">
                <GenericTable
                  rows={filterRows(data.needsProviderCheck, query).slice(0, 120)}
                  columns={["door_score", "address", "city", "zip", "frontier_queue_rank", "kinetic_queue_rank", "parcel_status", "owner_occupied_status", "property_type", "recommended_action", "profile_reasons"]}
                />
              </Panel>
            </div>
            <Panel title="Blocked Doors" note="Known bad doors: owner/rental, commercial, HOA/access, duplicate, or readiness blockers.">
              <GenericTable
                rows={filterRows(data.blockedDoors, query).slice(0, 120)}
                columns={["door_score", "address", "city", "zip", "blockers", "owner_occupied_status", "property_type", "hoa_risk", "profile_reasons"]}
              />
            </Panel>
            <div className="split-grid">
              <Panel title="Route Cell Profiles" note="Coverage and missing truth by operational cell.">
                <GenericTable
                  rows={filterRows(data.universeCellProfiles, query).slice(0, 120)}
                  columns={["route_cell", "city", "state", "zip", "address_count", "frontier_queue_count", "kinetic_queue_count", "parcel_matched_count", "buyer_quality_count", "duplicate_suspect_count", "next_needed_data"]}
                />
              </Panel>
              <Panel title="Duplicate Suspects" note="Probable physical duplicates after stripping unit/suite/building tokens. Exact normalized duplicates are blocked.">
                <GenericTable
                  rows={filterRows(data.duplicateSuspects, query).slice(0, 120)}
                  columns={["risk", "address_count", "city", "state", "zip", "sample_addresses", "reason"]}
                />
              </Panel>
            </div>
          </section>
        )}

        {view === "spine" && (
          <section className="vigil-view">
            <div className="kpi-grid">
              {[...data.dataSpineSummary.slice(0, 4), ...data.maxDataWorkerSummary.slice(0, 4)].map((item) => (
                <Kpi
                  key={item.metric}
                  label={item.metric}
                  value={item.value || "0"}
                  tone={item.status === "ready" || item.status === "active" || item.status === "covered" ? "green" : item.status === "missing" || item.status === "blocked" || item.status === "not_ready" ? "red" : "gold"}
                />
              ))}
            </div>
            <Panel title="Territory Fabric" note="Every 250-mile coverage cell plus ZIP/city rollups. Blank cells are real pipeline gaps." action={<a className="panel-link" href="/api/output/data-spine.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
              <GenericTable
                rows={filterRows(data.territoryCoverage, query).slice(0, 180)}
                columns={["rank", "clearance_status", "unit_type", "label", "address_count", "data_completeness", "next_needed_data", "priority_score", "recommended_action"]}
              />
            </Panel>
            <div className="split-grid">
              <Panel title="Source Registry" note="Data lanes, freshness, rows, and whether a source changed.">
                <GenericTable
                  rows={filterRows(data.sourceRegistry, query).slice(0, 120)}
                  columns={["coverage_status", "category", "source_name", "automation_level", "row_count", "freshness_hours", "changed_since_last", "next_action"]}
                />
              </Panel>
              <Panel title="Max Data Jobs" note="Priority queue for turning coverage cells into cleared neighborhoods.">
                <GenericTable
                  rows={filterRows(data.maxDataJobs, query).slice(0, 120)}
                  columns={["priority", "job_type", "territory_id", "target_key", "command_hint", "why"]}
                />
              </Panel>
            </div>
            <Panel title="Operator Action Board" note="The executable gate. Blocked rows are missing keys/exports/field inputs." action={<a className="panel-link" href="/api/output/operator-actions.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
              <GenericTable
                rows={filterRows(data.operatorActions, query).slice(0, 80)}
                columns={["rank", "worker_status", "job_type", "job_count", "top_priority", "can_execute", "operator_needed", "command", "details"]}
              />
            </Panel>
            <div className="split-grid">
              <Panel title="Coverage Gaps" note="Highest-impact missing truth by territory.">
                <GenericTable
                  rows={filterRows(data.coverageGaps, query).slice(0, 120)}
                  columns={["rank", "gap_type", "label", "priority", "row_count", "fix_command", "details"]}
                />
              </Panel>
              <Panel title="Source Diffs" note="Sources whose snapshots changed since the last run.">
                <GenericTable
                  rows={filterRows(data.sourceDiffEvents, query).slice(0, 120)}
                  columns={["event_type", "source_id", "observed_at", "row_count", "details"]}
                />
              </Panel>
            </div>
            <Panel title="Max Job Runs" note="Per-job worker status after the latest gate run.">
              <GenericTable
                rows={filterRows(data.maxDataJobRuns, query).slice(0, 160)}
                columns={["worker_status", "db_status", "job_type", "territory_id", "target_key", "priority", "action", "details"]}
              />
            </Panel>
          </section>
        )}

        {view === "magic" && (
          <section className="vigil-view">
            <div className="kpi-grid">
              {data.magicSummary.slice(0, 8).map((item) => (
                <Kpi key={item.metric} label={item.metric} value={item.value || "0"} tone={item.status === "ready" || item.status === "strong" ? "green" : item.status === "missing" || item.status === "not_ready" ? "red" : "gold"} />
              ))}
            </div>
            <Panel title="Magic Machine Queue" note="Ranked truth-acquisition targets. Work this list until qualified leads exist." action={<a className="panel-link" href="/api/output/magic-machine.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
              <GenericTable
                rows={filterRows(data.acquisitionTargets, query).slice(0, 120)}
                columns={["rank", "zip", "address_count", "sample_cities", "next_needed_data", "priority_score", "recommended_action"]}
              />
            </Panel>
            <div className="split-grid">
              <Panel title="Truth Gaps" note="ZIP-level blocker map from the latest native brain run.">
                <GenericTable
                  rows={filterRows(data.qualificationGaps, query).slice(0, 80)}
                  columns={["zip", "address_count", "has_market_quality", "parcel_match_rate", "availability_yes_count", "qualified_count", "next_needed_data"]}
                />
              </Panel>
              <Panel title="Provider Results Template" note="Fill statuses from provider checks, then import provider results.">
                <FileList files={data.files.filter((file) => ["provider_result_template.csv", "provider_check_batches.csv", "availability_check_queue.csv"].includes(file.name))} />
              </Panel>
            </div>
          </section>
        )}

        {view === "hoods" && (
          <section className="vigil-view">
            <div className="kpi-grid">
              <Kpi label="Neighborhood cells" value={data.neighborhoodClearance.length} tone="green" />
              <Kpi label="Cleared cells" value={data.neighborhoodClearance.filter((row) => row.clearance_status?.startsWith("cleared")).length} tone="purple" />
              <Kpi label="Need provider" value={data.neighborhoodClearance.filter((row) => row.next_needed_data === "provider_results").length} tone="gold" />
              <Kpi label="Need parcels" value={data.neighborhoodClearance.filter((row) => row.next_needed_data === "parcel_export").length} tone="red" />
              <Kpi label="Queued jobs" value={data.pipelineJobs.length} tone="pink" />
            </div>
            <Panel title="Neighborhood Clearance" note="Whole route-cell neighborhoods with status, details, and next action." action={<a className="panel-link" href="/api/output/neighborhood-clearance.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
              <GenericTable
                rows={filterRows(data.neighborhoodClearance, query).slice(0, 160)}
                columns={["rank", "clearance_status", "label", "address_count", "data_completeness", "next_needed_data", "priority_score", "recommended_action", "details"]}
              />
            </Panel>
            <Panel title="Pipeline Jobs" note="The work queue the machine thinks should happen next.">
              <GenericTable
                rows={filterRows(data.pipelineJobs, query).slice(0, 160)}
                columns={["job_type", "territory_id", "target_key", "priority", "status", "due_at"]}
              />
            </Panel>
          </section>
        )}

        {view === "radar" && (
          <section className="vigil-view radar-layout">
            <Panel title="Signal Radar" note="Native control-room radar, fed by turf scores." action={<a className="panel-link" href="/api/output/vigil-radar.html" target="_blank">Legacy <ArrowUpRight size={14} /></a>}>
              <RadarMap scores={topScores} />
            </Panel>
            <Panel title="Ranked Addresses" note={`${topScores.length} rows shown.`}>
              <ScoreTable scores={topScores.slice(0, 40)} />
            </Panel>
          </section>
        )}

        {view === "sources" && (
          <section className="vigil-view">
            <Panel title="Data Streams" note="Always-on lane status: what is running, blocked, stale, or producing rows." action={<a className="panel-link" href="/api/output/data-streams.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
              <GenericTable rows={filterRows(data.dataStreamSummary, query).slice(0, 80)} columns={["status", "stream_id", "category", "automation_level", "output_rows", "next_action"]} />
            </Panel>
            <Panel title="Stream Runs" note="Recent worker executions with row counts and errors.">
              <GenericTable rows={data.dataStreamRuns.slice(-80).reverse()} columns={["completed_at", "status", "stream_id", "duration_sec", "output_rows", "message"]} />
            </Panel>
            <Panel title="Source Coverage" note="Honest status by data lane." action={<a className="panel-link" href="/api/output/source-coverage.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
              <GenericTable rows={filterRows(data.sourceCoverage, query).slice(0, 80)} columns={["coverage", "category", "source_name", "automation_level", "row_count", "lead_value", "user_needed"]} />
            </Panel>
            <div className="split-grid">
              <Panel title="Latest Source Hits" note="Fresh crawl results and public-document hits." action={<a className="panel-link" href="/api/output/source-dashboard.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
                <GenericTable rows={filterRows(data.sourceHits, query).slice(0, 60)} columns={["source_name", "signal_type", "strength", "neighborhood", "keyword", "title"]} />
              </Panel>
              <Panel title="Run Log" note="Source health and crawl errors.">
                <GenericTable rows={data.sourceRuns.slice(-40).reverse()} columns={["ran_at", "source_id", "status", "message"]} />
              </Panel>
            </div>
            <Panel title="ArcGIS Layers" note="Discovered public GIS services and layers.">
              <GenericTable rows={filterRows(data.arcgisLayers, query).slice(0, 80)} columns={["source_id", "service_name", "layer_id", "layer_name", "layer_type"]} />
            </Panel>
          </section>
        )}

        {view === "evidence" && (
          <section className="vigil-view">
            <div className="split-grid">
              <Panel title="Evidence Feed" note="Normalized source hits with confidence." action={<a className="panel-link" href="/api/output/evidence-dashboard.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
                <GenericTable rows={filterRows(data.evidence, query).slice(0, 80)} columns={["confidence", "reliability", "signal_type", "neighborhood", "source_id", "title"]} />
              </Panel>
              <Panel title="Needs Review" note="Low-confidence or unmapped evidence.">
                <GenericTable rows={filterRows(data.reviewQueue, query).slice(0, 80)} columns={["confidence", "signal_type", "source_id", "neighborhood", "title"]} />
              </Panel>
            </div>
          </section>
        )}

        {view === "predictions" && (
          <section className="vigil-view">
            <Panel title="Prediction Queue" note="Pre-knock candidates, not confirmed activations." action={<a className="panel-link" href="/api/output/prediction-dashboard.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
              <GenericTable rows={filterRows(data.predictions, query).slice(0, 120)} columns={["prediction_score", "predicted_window", "address", "neighborhood", "current_status", "supporting_signal_count", "recommended_action", "reasons"]} />
            </Panel>
          </section>
        )}

        {view === "turf" && (
          <section className="vigil-view">
            <div className="split-grid">
              <Panel title="Neighborhood Scores" note="Where the system sees clusters.">
                <GenericTable rows={data.neighborhoods.slice(0, 60)} columns={["neighborhood", "address_count", "avg_score", "max_score", "hot_count", "watch_count", "top_reasons"]} />
              </Panel>
              <Panel title="Availability Events" note="Direct provider status changes.">
                <GenericTable rows={data.availabilityEvents.slice(0, 80)} columns={["event_at", "address_id", "provider", "previous_status", "current_status", "event_type"]} />
              </Panel>
            </div>
            <Panel title="Turf Packages" note="Rep-ready packets from scored addresses." action={<a className="panel-link" href="/api/output/turf-packages.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
              <ScoreTable scores={topScores.slice(0, 80)} />
            </Panel>
          </section>
        )}

        {view === "leads" && (
          <section className="vigil-view">
            <div className="split-grid">
              <Panel title="Qualified Lead Packages" note="Only send/verify rows that passed blockers." action={<a className="panel-link" href="/api/output/lead-readiness.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
                <GenericTable rows={filterRows(data.qualifiedLeads, query).slice(0, 120)} columns={["readiness", "score", "confidence", "address", "city", "zip", "current_status", "next_action", "go_reasons", "warnings"]} />
              </Panel>
              <Panel title="Blocked Or Watch" note="HOA/access/commercial/no-availability blockers stay visible.">
                <GenericTable rows={filterRows(data.leadReadiness, query).filter((row) => row.readiness === "blocked" || row.readiness === "watch").slice(0, 120)} columns={["readiness", "score", "address", "current_status", "blocker_reasons", "warnings"]} />
              </Panel>
            </div>
          </section>
        )}

        {view === "field" && (
          <section className="vigil-view">
            <div className="split-grid">
              <Panel title="Field Outcomes" note="Does score actually produce sales?" action={<a className="panel-link" href="/api/output/field-dashboard.html" target="_blank">Open <ArrowUpRight size={14} /></a>}>
                <GenericTable rows={data.fieldSummary} columns={["group_type", "group_name", "avg_score", "doors_knocked", "contacts", "sales", "contact_rate", "close_rate", "sales_per_100_doors"]} />
              </Panel>
              <Panel title="Score Calibration" note="Are hot/warm/watch bands earning?">
                <GenericTable rows={data.scoreCalibration} columns={["score_band", "rows", "avg_score", "doors_knocked", "sales", "callbacks", "sales_per_100_doors"]} />
              </Panel>
            </div>
          </section>
        )}

        {view === "settings" && (
          <section className="vigil-view">
            <Panel title="Local Files" note="Everything stays on this machine unless you change it.">
              <FileList files={data.files} />
            </Panel>
            <Panel title="Useful Shortcuts" note="Open generated operator tools in a new tab.">
              <div className="shortcut-grid">
                <Shortcut href="/api/output/availability-checker.html" icon={CheckCircle2} label="Availability checker" />
                <Shortcut href="/api/output/fresh-fiber.html" icon={Zap} label="Fresh fiber" />
                <Shortcut href="/api/output/universe-profiles.html" icon={Map} label="Universe profiles" />
                <Shortcut href="/api/output/source-coverage.html" icon={Database} label="Source coverage" />
                <Shortcut href="/api/output/data-streams.html" icon={SatelliteDish} label="Data streams" />
                <Shortcut href="/api/output/data-spine.html" icon={Database} label="Data spine" />
                <Shortcut href="/api/output/operator-actions.html" icon={ClipboardList} label="Operator actions" />
                <Shortcut href="/api/output/lead-readiness.html" icon={ShieldCheck} label="Lead readiness" />
                <Shortcut href="/api/output/turf-packages.html" icon={ClipboardList} label="Turf packages" />
                <Shortcut href="/api/output/source-dashboard.html" icon={SatelliteDish} label="Source dashboard" />
                <Shortcut href="/api/output/evidence-dashboard.html" icon={ShieldCheck} label="Evidence dashboard" />
                <Shortcut href="/api/output/prediction-dashboard.html" icon={RadioTower} label="Prediction dashboard" />
                <Shortcut href="/api/output/magic-machine.html" icon={Target} label="Magic machine" />
                <Shortcut href="/api/output/neighborhood-clearance.html" icon={Route} label="Neighborhood clearance" />
                <Shortcut href="/api/output/vigil-radar.html" icon={Map} label="Legacy radar" />
              </div>
            </Panel>
          </section>
        )}
      </section>
    </main>
  );
}

function Kpi({ label, value, tone }: { label: string; value: string | number; tone: string }) {
  return (
    <article className={`kpi ${tone}`}>
      <span>{label}</span>
      <strong>{value}</strong>
    </article>
  );
}

const captureStatuses = [
  { id: "yes", label: "Yes" },
  { id: "no", label: "No" },
  { id: "coming_soon", label: "Soon" },
  { id: "address_not_found", label: "Bad Addr" },
  { id: "unknown", label: "Unknown" },
  { id: "blocked_or_rate_limited", label: "Blocked" }
];

function ProviderCaptureStation({
  rows,
  recentCaptures,
  drafts,
  saving,
  message,
  onNotes,
  onSave
}: {
  rows: AnyRow[];
  recentCaptures: AnyRow[];
  drafts: Record<string, { notes?: string }>;
  saving: string;
  message: string;
  onNotes: (row: AnyRow, notes: string) => void;
  onSave: (row: AnyRow, status: string) => void;
}) {
  return (
    <div className="capture-layout">
      <Panel title="Provider Result Capture" note="Open the provider check, record the observed answer, then refresh the batch. Fresh means a prior no/soon/not-found flipped to yes.">
        {message ? <div className={message.toLowerCase().includes("failed") ? "capture-message error" : "capture-message"}>{message}</div> : null}
        <div className="table-wrap capture-table">
          <table>
            <thead>
              <tr>
                <th>Provider</th>
                <th>Address</th>
                <th>ZIP</th>
                <th>Rank</th>
                <th>Check</th>
                <th>Result</th>
                <th>Notes</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const key = captureKey(row);
                return (
                  <tr key={key}>
                    <td>{row.provider || row.provider_id}</td>
                    <td>{row.address}</td>
                    <td>{row.zip}</td>
                    <td>{row.rank || row.queue_rank}</td>
                    <td>
                      {row.check_url ? (
                        <a className="mini-link" href={row.check_url} target="_blank">
                          Open <ArrowUpRight size={13} />
                        </a>
                      ) : (
                        ""
                      )}
                    </td>
                    <td>
                      <div className="capture-actions">
                        {captureStatuses.map((status) => (
                          <button
                            key={status.id}
                            onClick={() => onSave(row, status.id)}
                            disabled={Boolean(saving)}
                            className={status.id === "yes" ? "yes" : status.id === "no" ? "no" : ""}
                          >
                            {saving === `${key}:${status.id}` ? <Loader2 className="spin" size={13} /> : status.label}
                          </button>
                        ))}
                      </div>
                    </td>
                    <td>
                      <input
                        className="capture-note"
                        value={drafts[key]?.notes || ""}
                        onChange={(event) => onNotes(row, event.target.value)}
                        placeholder="Plan/result text, screenshot ref, caveat..."
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel title="Recent Captures" note="Saved observations. Availability statuses also append to data/availability_checks.csv.">
        <GenericTable
          rows={recentCaptures}
          columns={["captured_at", "provider", "status", "address", "city", "zip", "notes"]}
        />
      </Panel>
    </div>
  );
}

function Panel({ title, note, action, children }: { title: string; note?: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="panel">
      <header className="panel-head">
        <div>
          <h2>{title}</h2>
          {note ? <p>{note}</p> : null}
        </div>
        {action ? <div className="panel-action">{action}</div> : null}
      </header>
      <div className="panel-body">{children}</div>
    </section>
  );
}

function captureKey(row: AnyRow) {
  return `${row.provider_id || row.provider || "provider"}:${row.address_id || row.address || "address"}`;
}

function ScoreList({ scores }: { scores: TurfScore[] }) {
  if (scores.length === 0) return <Empty label="No turf scores yet. Run the pipeline." />;
  return (
    <div className="score-list">
      {scores.map((score) => (
        <article key={score.address_id}>
          <div>
            <strong>{score.address || score.address_id}</strong>
            <span>{score.neighborhood} · {score.recommended_action}</span>
          </div>
          <b className={bandTone[score.score_band] || "cold"}>{Math.round(Number(score.score || 0))}</b>
        </article>
      ))}
    </div>
  );
}

function ScoreTable({ scores }: { scores: TurfScore[] }) {
  if (scores.length === 0) return <Empty label="No address scores generated yet." />;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Score</th>
            <th>Address</th>
            <th>Area</th>
            <th>Status</th>
            <th>Action</th>
            <th>Reasons</th>
          </tr>
        </thead>
        <tbody>
          {scores.map((score) => (
            <tr key={score.address_id}>
              <td><span className={`score-pill ${bandTone[score.score_band] || "cold"}`}>{score.score}</span></td>
              <td>{score.address || score.address_id}</td>
              <td>{score.neighborhood}</td>
              <td>{score.current_status}</td>
              <td>{score.recommended_action}</td>
              <td>{score.top_reasons}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function GenericTable({ rows, columns }: { rows: AnyRow[]; columns: string[] }) {
  if (rows.length === 0) return <Empty label="No rows generated yet." />;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>{columns.map((column) => <th key={column}>{column.split("_").join(" ")}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={`${index}-${columns.map((column) => row[column]).join("-")}`}>
              {columns.map((column) => <td key={column}>{row[column] || ""}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function FileList({ files }: { files: VigilData["files"] }) {
  if (files.length === 0) return <Empty label="No generated files found." />;
  return (
    <div className="file-list">
      {files.map((file) => (
        <a key={file.name} href={file.exists ? `/api/output/${file.name}` : "#"} target={file.exists ? "_blank" : undefined} className={file.exists ? "" : "missing"}>
          <span>{file.exists ? <CheckCircle2 size={16} /> : <AlertTriangle size={16} />}</span>
          <div>
            <strong>{file.name}</strong>
            <em>{file.exists ? `${formatBytes(file.size)} · ${formatDate(file.updatedAt)}` : "not generated"}</em>
          </div>
        </a>
      ))}
    </div>
  );
}

function RadarMap({ scores }: { scores: TurfScore[] }) {
  const plotted = scores
    .map((score) => {
      const lat = Number(score.lat);
      const lon = Number(score.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
      const centerLat = 39.7589;
      const centerLon = -84.1916;
      const radiusMi = 18;
      const lonScale = 69 * Math.max(Math.cos((centerLat * Math.PI) / 180), 0.1);
      const dx = (lon - centerLon) * lonScale;
      const dy = (lat - centerLat) * 69;
      const distanceRatio = Math.sqrt(dx * dx + dy * dy) / radiusMi;
      if (distanceRatio > 1) return null;
      return {
        score,
        x: 50 + (dx / radiusMi) * 47,
        y: 50 - (dy / radiusMi) * 47,
        r: 1.3 + (Number(score.score || 0) / 100) * 3.1
      };
    })
    .filter(Boolean) as Array<{ score: TurfScore; x: number; y: number; r: number }>;

  return (
    <div className="radar-stage">
      <svg viewBox="0 0 100 100" role="img" aria-label="VIGIL radar">
        <circle cx="50" cy="50" r="48" className="radar-face" />
        {[12, 24, 36, 48].map((r) => <circle key={r} cx="50" cy="50" r={r} className="radar-ring" />)}
        <line x1="2" y1="50" x2="98" y2="50" className="radar-axis" />
        <line x1="50" y1="2" x2="50" y2="98" className="radar-axis" />
        <g className="radar-sweep">
          <path d="M50 50 L50 2 A48 48 0 0 1 62 3.6 Z" />
          <line x1="50" y1="50" x2="50" y2="2" />
        </g>
        {plotted.map(({ score, x, y, r }) => (
          <circle key={score.address_id} cx={x} cy={y} r={r} className={`radar-dot ${bandTone[score.score_band] || "cold"}`}>
            <title>{`${score.address} · ${score.score} · ${score.recommended_action}`}</title>
          </circle>
        ))}
      </svg>
      <div className="radar-legend">
        <span><i className="hot" />Hot</span>
        <span><i className="warm" />Warm</span>
        <span><i className="watch" />Watch</span>
        <span><i className="cold" />Cold</span>
      </div>
    </div>
  );
}

function Shortcut({ href, icon: Icon, label }: { href: string; icon: ComponentType<{ size?: number }>; label: string }) {
  return (
    <a className="shortcut" href={href} target="_blank">
      <Icon size={20} />
      <span>{label}</span>
      <ArrowUpRight size={15} />
    </a>
  );
}

function Empty({ label }: { label: string }) {
  return (
    <div className="empty">
      <Boxes size={22} />
      <span>{label}</span>
    </div>
  );
}

function getMetrics(data: VigilData) {
  return {
    addressCount: data.turfScores.length,
    readyFiles: data.files.filter((file) => file.exists).length
  };
}

function filteredScores(scores: TurfScore[], query: string) {
  const normalized = query.trim().toLowerCase();
  if (!normalized) return scores;
  return scores.filter((score) => JSON.stringify(score).toLowerCase().includes(normalized));
}

function filterRows(rows: AnyRow[], query: string) {
  const normalized = query.trim().toLowerCase();
  if (!normalized) return rows;
  return rows.filter((row) => JSON.stringify(row).toLowerCase().includes(normalized));
}

function titleFor(view: View) {
  const titles: Record<View, string> = {
    command: "Command center",
    frontier: "Frontier install zones",
    fresh: "Fresh fiber",
    capture: "Provider capture",
    universe: "Address universe",
    spine: "Data spine",
    magic: "Magic machine",
    hoods: "Neighborhood clearance",
    radar: "Radar sweep",
    sources: "Source intake",
    evidence: "Evidence review",
    predictions: "Prediction queue",
    leads: "Lead readiness",
    turf: "Turf packages",
    field: "Field outcomes",
    settings: "System control"
  };
  return titles[view];
}

function formatDate(value: string) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function formatBytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${Math.round(value / 1024)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}
