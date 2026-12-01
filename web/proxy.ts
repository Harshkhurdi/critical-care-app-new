import { NextResponse, type NextRequest } from "next/server";

export function proxy(request: NextRequest) {
  const host = request.headers.get("host")?.toLowerCase();
  if (host !== "127.0.0.1:3000" && host !== "localhost:3000") {
    return NextResponse.json({ detail: "This dashboard is available on localhost." }, { status: 400 });
  }
  return NextResponse.next();
}

export const config = { matcher: ["/", "/backend/:path*"] };
