import { NextResponse, type NextRequest } from "next/server";

function resolveWebPort(): string {
  const raw = (process.env.CRITICALCARE_WEB_PORT ?? "").trim();
  if (/^\d+$/.test(raw)) {
    const port = Number(raw);
    if (port >= 1 && port <= 65535) return String(port);
  }
  return "3010";
}

export function proxy(request: NextRequest) {
  const port = resolveWebPort();
  const host = request.headers.get("host")?.toLowerCase();
  if (host !== `127.0.0.1:${port}` && host !== `localhost:${port}`) {
    return NextResponse.json({ detail: "This dashboard is available on localhost." }, { status: 400 });
  }
  return NextResponse.next();
}

export const config = { matcher: ["/", "/backend/:path*"] };
