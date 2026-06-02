import { execFile } from "child_process";
import path from "path";
import { NextRequest, NextResponse } from "next/server";

const COMMANDS: Record<string, string> = {
  all: "Run-All.ps1",
  hardTruthSweep: "Run-HardTruthSweep.ps1",
  maxDataRefresh: "Run-MaxDataRefresh.ps1",
  frontierPublicSignals: "Discover-FrontierPublicSignals.ps1",
  providerFreshness: "Build-ProviderFreshness.ps1",
  frontierInstallZones: "Build-FrontierInstallZones.ps1",
  providerCaptureRefresh: "Run-ProviderCaptureRefresh.ps1",
  providerCheckPlan: "Build-ProviderCheckPlan.ps1",
  universeProfiles: "Build-UniverseProfiles.ps1",
  quick: "Run-LocalRefresh.ps1",
  local: "Run-LocalRefresh.ps1",
  dispatchRefresh: "Run-DispatchRefresh.ps1",
  dataStreams: "Run-DataStreams.ps1",
  intelligence: "Build-Intelligence.ps1",
  cityFiber: "Import-CityFiberServiceable.ps1",
  marketQuality: "Import-MarketQuality.ps1",
  arcgisParcels: "Import-ArcGisParcels.ps1",
  parcelCsv: "Import-ParcelCsv.ps1",
  providerResults: "Import-ProviderResults.ps1",
  overtureAddresses: "Import-OvertureAddresses.ps1",
  overtureTiles: "Import-OvertureTiles.ps1",
  addressBackfill: "Run-AddressUniverseBackfill.ps1",
  addressBackfillFast: "Run-AddressUniverseBackfillFast.ps1",
  fullMachineLoop: "Run-FullMachineLoop.ps1",
  loop: "Run-VigilLoop.ps1",
  warehouse: "Initialize-TruthWarehouse.ps1",
  sources: "Scan-PublicSourcesFast.ps1",
  fullSources: "Update-VigilSources.ps1",
  evidence: "Build-Evidence.ps1",
  score: "Run-Vigil.ps1",
  predictions: "Predict-ActivationZones.ps1",
  leadReadiness: "Build-LeadReadiness.ps1",
  qualificationGaps: "Build-QualificationGaps.ps1",
  magicMachine: "Build-MagicMachine.ps1",
  dataSpine: "Build-DataSpine.ps1",
  maxDataJobs: "Run-MaxDataJobs.ps1",
  neighborhoodClearance: "Build-NeighborhoodClearance.ps1",
  sourceCoverage: "Build-SourceCoverage.ps1",
  supabaseSync: "Sync-Supabase.ps1",
  packages: "Build-TurfPackages.ps1",
  availabilityQueue: "New-AvailabilityQueue.ps1",
  dispatchPrep: "Build-DispatchPrep.ps1",
  outcomes: "Analyze-FieldOutcomes.ps1",
  operator: "Build-OperatorDashboard.ps1",
  arcgis: "Discover-ArcGisLayers.ps1"
};

export async function POST(request: NextRequest) {
  const body = (await request.json().catch(() => ({}))) as { command?: string };
  const script = COMMANDS[body.command || ""];
  if (!script) {
    return NextResponse.json({ ok: false, message: "Unknown VIGIL command." }, { status: 400 });
  }

  const scriptPath = path.join(process.cwd(), "scripts", script);
  const args = ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", scriptPath];
  const timeoutMs =
    body.command === "addressBackfill" ||
    body.command === "addressBackfillFast" ||
    body.command === "hardTruthSweep" ||
    body.command === "providerCaptureRefresh" ||
    body.command === "loop" ||
    body.command === "fullMachineLoop" ||
    body.command === "dataStreams" ||
    body.command === "maxDataRefresh"
      ? 1000 * 60 * 60 * 4
      : 1000 * 60 * 20;

  try {
    const result = await runPowerShell(args, timeoutMs);
    return NextResponse.json({ ok: true, script, ...result });
  } catch (error) {
    const err = error as { message?: string; stdout?: string; stderr?: string };
    return NextResponse.json(
      {
        ok: false,
        script,
        message: err.message || "PowerShell script failed.",
        stdout: err.stdout || "",
        stderr: err.stderr || ""
      },
      { status: 500 }
    );
  }
}

function runPowerShell(args: string[], timeoutMs: number) {
  return new Promise<{ stdout: string; stderr: string }>((resolve, reject) => {
    execFile(
      "powershell.exe",
      args,
      {
        cwd: process.cwd(),
        windowsHide: true,
        timeout: timeoutMs,
        maxBuffer: 1024 * 1024 * 16
      },
      (error, stdout, stderr) => {
        if (error) {
          reject(Object.assign(error, { stdout, stderr }));
          return;
        }
        resolve({ stdout, stderr });
      }
    );
  });
}
