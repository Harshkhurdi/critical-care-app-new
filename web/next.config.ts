import type { NextConfig } from "next";

const config: NextConfig = {
  devIndicators: false,
  experimental: { proxyClientMaxBodySize: 17 * 1024 * 1024 },
  async rewrites() {
    return [
      { source: "/backend/health", destination: "http://127.0.0.1:8765/health" },
      { source: "/backend/overview", destination: "http://127.0.0.1:8765/overview" },
      { source: "/backend/insights", destination: "http://127.0.0.1:8765/insights" },
      { source: "/backend/coverage/matrix", destination: "http://127.0.0.1:8765/coverage/matrix" },
      { source: "/backend/coverage/sources", destination: "http://127.0.0.1:8765/coverage/sources" },
      { source: "/backend/verification/jobs", destination: "http://127.0.0.1:8765/verification/jobs" },
      { source: "/backend/verification/gaps", destination: "http://127.0.0.1:8765/verification/gaps" },
      { source: "/backend/attachments", destination: "http://127.0.0.1:8765/attachments" },
      { source: "/backend/attachments/:path*", destination: "http://127.0.0.1:8765/attachments/:path*" },
      { source: "/backend/tenders/:id/evidence", destination: "http://127.0.0.1:8765/tenders/:id/evidence" },
      { source: "/backend/tenders/:id/documents", destination: "http://127.0.0.1:8765/tenders/:id/documents" },
      { source: "/backend/tenders/:id/review", destination: "http://127.0.0.1:8765/tenders/:id/review" },
      { source: "/backend/tenders/:id/verification", destination: "http://127.0.0.1:8765/tenders/:id/verification" },
      { source: "/backend/tenders/export", destination: "http://127.0.0.1:8765/tenders/export" },
      { source: "/backend/tenders/search", destination: "http://127.0.0.1:8765/tenders/search" },
      { source: "/backend/tenders/import", destination: "http://127.0.0.1:8765/tenders/import" },
      { source: "/backend/documents/:id/download", destination: "http://127.0.0.1:8765/documents/:id/download" },
      { source: "/backend/storage", destination: "http://127.0.0.1:8765/storage" },
      { source: "/backend/storage/:path*", destination: "http://127.0.0.1:8765/storage/:path*" },
      { source: "/backend/scans", destination: "http://127.0.0.1:8765/scans" },
      { source: "/backend/scans/latest", destination: "http://127.0.0.1:8765/scans/latest" },
      { source: "/backend/scans/schedule", destination: "http://127.0.0.1:8765/scans/schedule" },
      { source: "/backend/scans/history", destination: "http://127.0.0.1:8765/scans/history" },
      { source: "/backend/scans/:id/report", destination: "http://127.0.0.1:8765/scans/:id/report" },
      { source: "/backend/scans/:id/actions", destination: "http://127.0.0.1:8765/scans/:id/actions" },
      { source: "/backend/assistance", destination: "http://127.0.0.1:8765/assistance" },
      { source: "/backend/assistance/:id/actions", destination: "http://127.0.0.1:8765/assistance/:id/actions" },
    ];
  },
};

export default config;
