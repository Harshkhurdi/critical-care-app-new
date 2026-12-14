import type { NextConfig } from "next";

const apiBase = `http://127.0.0.1:${process.env.CRITICALCARE_API_PORT || "8775"}`;

const config: NextConfig = {
  devIndicators: false,
  experimental: { proxyClientMaxBodySize: 17 * 1024 * 1024 },
  async rewrites() {
    return [
      { source: "/backend/health", destination: `${apiBase}/health` },
      { source: "/backend/overview", destination: `${apiBase}/overview` },
      { source: "/backend/overview/summary", destination: `${apiBase}/overview/summary` },
      { source: "/backend/insights", destination: `${apiBase}/insights` },
      { source: "/backend/coverage/matrix", destination: `${apiBase}/coverage/matrix` },
      { source: "/backend/coverage/sources", destination: `${apiBase}/coverage/sources` },
      { source: "/backend/verification/jobs", destination: `${apiBase}/verification/jobs` },
      { source: "/backend/verification/gaps", destination: `${apiBase}/verification/gaps` },
      { source: "/backend/attachments", destination: `${apiBase}/attachments` },
      { source: "/backend/attachments/:path*", destination: `${apiBase}/attachments/:path*` },
      { source: "/backend/tenders", destination: `${apiBase}/tenders` },
      { source: "/backend/tenders/:id/evidence", destination: `${apiBase}/tenders/:id/evidence` },
      { source: "/backend/tenders/:id/documents", destination: `${apiBase}/tenders/:id/documents` },
      { source: "/backend/tenders/:id/review", destination: `${apiBase}/tenders/:id/review` },
      { source: "/backend/tenders/:id/verification", destination: `${apiBase}/tenders/:id/verification` },
      { source: "/backend/tenders/:id/pipeline", destination: `${apiBase}/tenders/:id/pipeline` },
      { source: "/backend/tenders/:id/calendar.ics", destination: `${apiBase}/tenders/:id/calendar.ics` },
      { source: "/backend/tenders/export", destination: `${apiBase}/tenders/export` },
      { source: "/backend/tenders/search", destination: `${apiBase}/tenders/search` },
      { source: "/backend/tenders/import", destination: `${apiBase}/tenders/import` },
      { source: "/backend/tenders/:id", destination: `${apiBase}/tenders/:id` },
      { source: "/backend/pipeline", destination: `${apiBase}/pipeline` },
      { source: "/backend/pipeline/:path*", destination: `${apiBase}/pipeline/:path*` },
      { source: "/backend/rate-contracts", destination: `${apiBase}/rate-contracts` },
      { source: "/backend/rate-contracts/refresh", destination: `${apiBase}/rate-contracts/refresh` },
      { source: "/backend/documents/:id/download", destination: `${apiBase}/documents/:id/download` },
      { source: "/backend/storage", destination: `${apiBase}/storage` },
      { source: "/backend/storage/:path*", destination: `${apiBase}/storage/:path*` },
      { source: "/backend/scans", destination: `${apiBase}/scans` },
      { source: "/backend/scans/latest", destination: `${apiBase}/scans/latest` },
      { source: "/backend/scans/schedule", destination: `${apiBase}/scans/schedule` },
      { source: "/backend/scans/history", destination: `${apiBase}/scans/history` },
      { source: "/backend/scans/:id/report", destination: `${apiBase}/scans/:id/report` },
      { source: "/backend/scans/:id/actions", destination: `${apiBase}/scans/:id/actions` },
      { source: "/backend/assistance", destination: `${apiBase}/assistance` },
      { source: "/backend/assistance/sources/:sourceKey/launch", destination: `${apiBase}/assistance/sources/:sourceKey/launch` },
      { source: "/backend/assistance/:id/actions", destination: `${apiBase}/assistance/:id/actions` },
      { source: "/backend/assistance/:id/launch-captcha", destination: `${apiBase}/assistance/:id/launch-captcha` },
      { source: "/backend/assistance/:id/retry", destination: `${apiBase}/assistance/:id/retry` },
      { source: "/backend/assistance/:id/session", destination: `${apiBase}/assistance/:id/session` },
    ];
  },
};

export default config;
