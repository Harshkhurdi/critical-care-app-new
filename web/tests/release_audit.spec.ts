import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

test.describe.serial("Release Verification Gate (Live Full-App Audit)", () => {
  test("navigates across all 12 live views with zero page, console, or HTTP >= 400 errors", async ({ page }) => {
    test.setTimeout(60_000);

    const pageErrors: string[] = [];
    const consoleErrors: string[] = [];
    const httpErrors: string[] = [];

    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("response", (res) => {
      if (res.status() >= 400) {
        httpErrors.push(`${res.status()} ${res.url()}`);
      }
    });

    const nav = page.getByRole("navigation", { name: "Workspace navigation" });

    // 1. #overview
    const initialOverview = page.waitForResponse(
      (res) =>
        (res.url().endsWith("/backend/overview/summary") || res.url().endsWith("/backend/overview")) &&
        res.ok(),
    );
    await page.goto("/#overview");
    await initialOverview;
    await expect(page.getByRole("heading", { level: 1, name: "Overview", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "System readiness", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Source coverage", exact: true })).toBeVisible();

    // 2. #tenders
    const tendersLoad = page.waitForResponse(
      (res) => res.url().includes("/backend/tenders?") && res.ok(),
    );
    await nav.getByRole("link", { name: "Tenders", exact: true }).click();
    await tendersLoad;
    await expect(page.getByRole("heading", { level: 1, name: "Tenders", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Tender register", exact: true })).toBeVisible();
    await expect(page.getByRole("tablist", { name: "Tender status" })).toBeVisible();

    // 3. #pipeline
    const pipelineLoad = page.waitForResponse(
      (res) => res.url().endsWith("/backend/pipeline/summary") && res.ok(),
    );
    await nav.getByRole("link", { name: /^Bid Pipeline/ }).click();
    await pipelineLoad;
    await expect(page.getByRole("heading", { level: 1, name: "Bid Pipeline", exact: true })).toBeVisible();
    const pipelineMetrics = page.getByRole("region", { name: "Bid pipeline metrics" });
    await expect(pipelineMetrics).toBeVisible();
    await expect(pipelineMetrics.locator(".metric-value").first()).not.toHaveText("—");

    // 4. #rate-contracts
    const rateContractsLoad = page.waitForResponse(
      (res) => res.url().includes("/backend/rate-contracts?") && res.ok(),
    );
    await nav.getByRole("link", { name: "Rate Contracts", exact: true }).click();
    await rateContractsLoad;
    await expect(page.getByRole("heading", { level: 1, name: "Rate Contracts", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Rate Contracts (HMSCL)", exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "Rate contract summary metrics" })).toBeVisible();

    // 5. #scan-monitor
    const attachmentsLoad = page.waitForResponse(
      (res) => res.url().includes("/backend/attachments?") && res.ok(),
    );
    await nav.getByRole("link", { name: /^Scan Monitor/ }).click();
    await attachmentsLoad;
    await expect(page.getByRole("heading", { level: 1, name: "Scan Monitor", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Scan controls", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Verification Workspace", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Linked procurement files", exact: true })).toBeVisible();

    // 6. #review-queue
    const reviewLoad = page.waitForResponse(
      (res) => res.url().includes("/backend/tenders?") && res.url().includes("status=review") && res.ok(),
    );
    await nav.getByRole("link", { name: /^Review Queue/ }).click();
    await reviewLoad;
    await expect(page.getByRole("heading", { level: 1, name: "Review Queue", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Verification Workspace", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Review candidates", exact: true })).toBeVisible();

    // 7. #assistance
    const assistanceLoad = page.waitForResponse(
      (res) => res.url().endsWith("/backend/assistance") && res.ok(),
    );
    await nav.getByRole("link", { name: /^Human Assistance/ }).click();
    await assistanceLoad;
    await expect(page.getByRole("heading", { level: 1, name: "Human Assistance", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "CAPTCHA tasks", exact: true })).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "On-Demand Interactive Portal Checks", exact: true }),
    ).toBeVisible();

    // 8. #institutions
    const institutionsCoverageLoad = page.waitForResponse(
      (res) => res.url().endsWith("/backend/coverage/sources") && res.ok(),
    );
    await nav.getByRole("link", { name: "Institutions", exact: true }).click();
    await institutionsCoverageLoad;
    await expect(page.getByRole("heading", { level: 1, name: "Institutions", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Institution directory", exact: true })).toBeVisible();
    await expect(page.locator(".inst-list, .empty").first()).toBeVisible();

    // 9. #coverage
    const coverageMatrixLoad = page.waitForResponse(
      (res) => res.url().endsWith("/backend/coverage/matrix") && res.ok(),
    );
    await nav.getByRole("link", { name: "Coverage & Recovery", exact: true }).click();
    await coverageMatrixLoad;
    await expect(page.getByRole("heading", { level: 1, name: "Coverage & Recovery", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Regional equipment coverage", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Source Health & Recovery", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Official source registry", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Required procurement sources", exact: true })).toBeVisible();

    // 10. #activity
    await nav.getByRole("link", { name: "Activity", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Activity", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Scan activity", exact: true })).toBeVisible();

    // 11. #insights
    const insightsLoad = page.waitForResponse(
      (res) => res.url().endsWith("/backend/insights?days=30") && res.ok(),
    );
    await nav.getByRole("link", { name: "Insights", exact: true }).click();
    await insightsLoad;
    await expect(page.getByRole("heading", { level: 1, name: "Insights", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "By equipment group", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "By delivery region", exact: true })).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "Source yield and scan outcomes", exact: true }),
    ).toBeVisible();

    // 12. #settings
    const storageLoad = page.waitForResponse(
      (res) => res.url().endsWith("/backend/storage") && res.ok(),
    );
    const scheduleLoad = page.waitForResponse(
      (res) => res.url().endsWith("/backend/scans/schedule") && res.ok(),
    );
    await nav.getByRole("link", { name: "Settings", exact: true }).click();
    await Promise.all([storageLoad, scheduleLoad]);
    await expect(page.getByRole("heading", { level: 1, name: "Settings", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Appearance", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Storage and backups", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Scheduled scans", exact: true })).toBeVisible();

    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
    expect(httpErrors).toEqual([]);
  });

  test("verifies GET /backend/tenders/{id} and Overview KPI drill-down scopes", async ({ page, request }) => {
    const listResp = await request.get("/backend/tenders?page=1&page_size=5");
    expect(listResp.ok()).toBe(true);
    const listData = (await listResp.json()) as {
      items: { key: string; id: string; buckets: string[] }[];
    };
    expect(listData.items.length).toBeGreaterThan(0);

    const first = listData.items[0];
    const detailResp = await request.get(`/backend/tenders/${encodeURIComponent(first.key)}`);
    expect(detailResp.status()).toBe(200);
    const detail = (await detailResp.json()) as { key: string; id: string; buckets: string[] };
    expect(detail.key).toBe(first.key);
    expect(detail.id).toBe(first.id);
    expect(Array.isArray(detail.buckets)).toBe(true);

    const missingResp = await request.get("/backend/tenders/00000000-0000-0000-0000-000000000000");
    expect(missingResp.status()).toBe(404);

    const pageErrors: string[] = [];
    const consoleErrors: string[] = [];
    const httpErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("response", (res) => {
      if (res.status() >= 400) httpErrors.push(`${res.status()} ${res.url()}`);
    });

    await page.goto("/#overview");
    await expect(page.getByRole("heading", { level: 1, name: "Overview", exact: true })).toBeVisible();

    // Confirmed equipment KPI drill-down (#tenders?scope=confirmed)
    const confirmedResp = page.waitForResponse(
      (res) => res.url().includes("/backend/tenders?") && res.url().includes("scope=confirmed") && res.ok(),
    );
    await page.locator('a[href="#tenders?scope=confirmed"]').click();
    await confirmedResp;
    await expect(page).toHaveURL(/#tenders\?scope=confirmed$/);
    await expect(page.getByText("Confirmed qualifying equipment (all regions)", { exact: true })).toBeVisible();

    // Direct URL drill-down (#tenders?bucket=discovered&scope=recently_discovered)
    const recentResp = page.waitForResponse(
      (res) =>
        res.url().includes("/backend/tenders?") &&
        res.url().includes("scope=recently_discovered") &&
        res.ok(),
    );
    await page.goto("/#tenders?bucket=discovered&scope=recently_discovered");
    await recentResp;
    await expect(page.getByText("Discovered in the past 7 days", { exact: true })).toBeVisible();

    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
    expect(httpErrors).toEqual([]);
  });

  test("verifies Bid Pipeline 4-card KPI strip, stage board, and .ics/CSV exports cleanly", async ({
    page,
    request,
  }) => {
    test.setTimeout(30_000);

    const listResp = await request.get("/backend/tenders?page=1&page_size=10&status=discovered");
    expect(listResp.ok()).toBe(true);
    const listData = (await listResp.json()) as {
      items: { key: string; id: string; title: string }[];
    };
    expect(listData.items.length).toBeGreaterThan(0);

    // Choose the last entry in the page so concurrent bid_pipeline.spec.ts (items[0]) stays isolated
    const target = listData.items[listData.items.length - 1];
    expect(target.key).toBeTruthy();

    const originalResp = await request.get(`/backend/tenders/${encodeURIComponent(target.key)}/pipeline`);
    expect(originalResp.ok()).toBe(true);
    const original = await originalResp.json();

    const pageErrors: string[] = [];
    const consoleErrors: string[] = [];
    const httpErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("response", (res) => {
      if (res.status() >= 400) httpErrors.push(`${res.status()} ${res.url()}`);
    });

    try {
      const seedResp = await request.patch(`/backend/tenders/${encodeURIComponent(target.key)}/pipeline`, {
        headers: { "Content-Type": "application/json" },
        data: {
          pipeline_stage: "shortlisted",
          emd_amount_inr: 75000,
          emd_exempt: false,
          estimated_value_inr: 1200000,
          quoted_value_inr: null,
          pre_bid_meeting_at: null,
          pre_bid_location: null,
          assigned_owner: null,
          internal_notes: "Release audit temporary pipeline check",
          costing_notes: null,
          checklist_json: {
            tech_specs_checked: true,
            oem_maf_ready: false,
            emd_arranged: false,
            boq_priced: false,
            docs_uploaded: false,
          },
        },
      });
      expect(seedResp.ok()).toBe(true);

      await page.goto("/#pipeline");
      await expect(page.getByRole("heading", { level: 1, name: "Bid Pipeline", exact: true })).toBeVisible();

      const metrics = page.getByRole("region", { name: "Bid pipeline metrics" });
      await expect(metrics.getByRole("heading", { name: "Active Tracked Bids", exact: true })).toBeVisible();
      await expect(metrics.getByRole("heading", { name: "EMD Committed", exact: true })).toBeVisible();
      await expect(metrics.getByRole("heading", { name: "Active Pipeline Value", exact: true })).toBeVisible();
      await expect(metrics.getByRole("heading", { name: "Upcoming 7d Milestones", exact: true })).toBeVisible();
      await expect(metrics.locator(".metric-value").first()).not.toHaveText("—");
      await expect(metrics.locator(".metric-value").first()).not.toHaveText("0");

      const notedSection = page.getByRole("region", { name: "Noted tenders" });
      await expect(notedSection).toBeVisible();
      const card = notedSection.locator("article.pipeline-card").filter({ hasText: target.id }).first();
      await expect(card).toBeVisible();
      await expect(card.getByRole("button", { name: target.title, exact: true })).toBeVisible();

      // Verify stage filter tab interaction
      await page.getByRole("button", { name: /^Noted/ }).click();
      await expect(card).toBeVisible();

      // Verify bundle .ics export link
      const bundleDownloadPromise = page.waitForEvent("download");
      await page.locator('.pipeline-export-actions a[href="/backend/pipeline/calendar.ics"]').click();
      const bundleDownload = await bundleDownloadPromise;
      expect(bundleDownload.suggestedFilename().endsWith(".ics")).toBe(true);
      const bundleIcs = await readFile((await bundleDownload.path())!, "utf8");
      expect(bundleIcs).toContain("BEGIN:VCALENDAR");
      expect(bundleIcs).toContain("END:VCALENDAR");

      // Verify bundle CSV export link
      const csvDownloadPromise = page.waitForEvent("download");
      await page.locator('.pipeline-export-actions a[href="/backend/pipeline/export.csv"]').click();
      const csvDownload = await csvDownloadPromise;
      expect(csvDownload.suggestedFilename().endsWith(".csv")).toBe(true);
      const csvText = await readFile((await csvDownload.path())!, "utf8");
      expect(csvText).toContain("Bid Number,Title");
      expect(csvText).toContain(target.id);

      // Verify per-tender .ics export link on the pipeline card
      const singleDownloadPromise = page.waitForEvent("download");
      await card.locator(`a[href="/backend/tenders/${encodeURIComponent(target.key)}/calendar.ics"]`).click();
      const singleDownload = await singleDownloadPromise;
      expect(singleDownload.suggestedFilename().endsWith(".ics")).toBe(true);
      const singleIcs = await readFile((await singleDownload.path())!, "utf8");
      expect(singleIcs).toContain("BEGIN:VCALENDAR");
      expect(singleIcs).toContain("BEGIN:VEVENT");
      expect(singleIcs).toContain("END:VCALENDAR");

      expect(pageErrors).toEqual([]);
      expect(consoleErrors).toEqual([]);
      expect(httpErrors).toEqual([]);
    } finally {
      const restoreResp = await request.patch(`/backend/tenders/${encodeURIComponent(target.key)}/pipeline`, {
        headers: { "Content-Type": "application/json" },
        data: {
          pipeline_stage: original.pipeline_stage ?? "none",
          emd_amount_inr: original.emd_amount_inr ?? null,
          emd_exempt: Boolean(original.emd_exempt),
          estimated_value_inr: original.estimated_value_inr ?? null,
          quoted_value_inr: original.quoted_value_inr ?? null,
          pre_bid_meeting_at: original.pre_bid_meeting_at ?? null,
          pre_bid_location: original.pre_bid_location ?? null,
          assigned_owner: original.assigned_owner ?? null,
          internal_notes: original.internal_notes ?? null,
          costing_notes: original.costing_notes ?? null,
          checklist_json: original.checklist_json ?? {
            tech_specs_checked: false,
            oem_maf_ready: false,
            emd_arranged: false,
            boq_priced: false,
            docs_uploaded: false,
          },
        },
      });
      expect(restoreResp.ok()).toBe(true);
    }
  });
});
