import { promises as fs } from "fs";
import path from "path";
import { NextRequest, NextResponse } from "next/server";

const CONTENT_TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".csv": "text/csv; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".txt": "text/plain; charset=utf-8"
};

export async function GET(_request: NextRequest, context: { params: Promise<{ file: string[] }> }) {
  const params = await context.params;
  const relative = params.file.join("/");
  const normalized = path.normalize(relative);
  if (normalized.startsWith("..") || path.isAbsolute(normalized)) {
    return NextResponse.json({ ok: false, message: "Invalid output path." }, { status: 400 });
  }

  const filePath = path.join(process.cwd(), "outputs", normalized);
  try {
    const body = await fs.readFile(filePath);
    const ext = path.extname(filePath).toLowerCase();
    return new NextResponse(body, {
      headers: {
        "content-type": CONTENT_TYPES[ext] || "application/octet-stream",
        "cache-control": "no-store"
      }
    });
  } catch {
    return NextResponse.json({ ok: false, message: "Output file not found." }, { status: 404 });
  }
}
