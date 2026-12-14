import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

test("tracks bid status (Noted/Quoted/Won/Lost) across reload and exports RFC 5545 .ics", async ({
  page,
  request,
}) => {
  test.setTimeout(30_000);

  const listResp = await request.get("/backend/tenders?page=1&page_size=10&status=discovered");
  expect(listResp.ok()).toBe(true);
  const listData = await listResp.json();
  expect(listData.items.length).toBeGreaterThan(0);

  const target = listData.items[0] as {
    key: string;
    id: string;
    title: string;
  };
  expect(target.key).toBeTruthy();

  const originalResp = await request.get(`/backend/tenders/${encodeURIComponent(target.key)}/pipeline`);
  expect(originalResp.ok()).toBe(true);
  const original = await originalResp.json();

  const pageErrors: string[] = [];
  const consoleErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });

  try {
    // Ensure clean starting state for deterministic UI flow
    const resetStart = await request.patch(`/backend/tenders/${encodeURIComponent(target.key)}/pipeline`, {
      headers: { "Content-Type": "application/json" },
      data: {
        pipeline_stage: "none",
        emd_amount_inr: null,
        emd_exempt: false,
        estimated_value_inr: null,
        quoted_value_inr: null,
        pre_bid_meeting_at: null,
        pre_bid_location: null,
        assigned_owner: null,
        internal_notes: null,
        costing_notes: null,
        checklist_json: {
          tech_specs_checked: false,
          oem_maf_ready: false,
          emd_arranged: false,
          boq_priced: false,
          docs_uploaded: false,
        },
      },
    });
    expect(resetStart.ok()).toBe(true);

    // 1. Mark tender as "Noted" directly from Tenders table selector
    await page.goto("/#tenders");
    await expect(page.getByRole("heading", { name: "Tenders", exact: true })).toBeVisible();
    const searchBox = page.getByRole("textbox", { name: "Search tenders or IDs" });
    await searchBox.fill(target.id);
    const titleButton = page.getByRole("button", { name: target.title, exact: true }).first();
    await expect(titleButton).toBeVisible();

    const row = titleButton.locator("xpath=ancestor::tr");
    const statusSelect = row.locator("select.bid-status-select");
    await expect(statusSelect).toBeVisible();
    const notedPatch = page.waitForResponse(
      (res) =>
        res.url().includes(`/backend/tenders/${target.key}/pipeline`) &&
        res.request().method() === "PATCH" &&
        res.ok(),
    );
    await statusSelect.selectOption("shortlisted");
    await notedPatch;
    await expect(statusSelect).toHaveValue("shortlisted");

    // 2. Open Tender Detail Drawer, switch to "Quoted", add notes & optional pre-bid, save
    await titleButton.click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText("Bid Status & Notes")).toBeVisible();

    await dialog.getByRole("button", { name: "Quoted", exact: true }).click();
    await dialog.getByLabel("Notes", { exact: true }).fill("Submitted quote with ICU compliance matrix.");

    // Expand optional commercial details to verify pre-bid .ics export
    await dialog.getByText("Commercial details, pre-bid & checklist (optional)").click();
    await dialog.getByLabel("Pre-Bid Meeting Date & Time (IST)").fill("2026-12-22T11:30");

    const saveResp = page.waitForResponse(
      (res) =>
        res.url().includes(`/backend/tenders/${target.key}/pipeline`) &&
        res.request().method() === "PATCH" &&
        res.ok(),
    );
    await dialog.getByRole("button", { name: "Save Tracking" }).click();
    await saveResp;
    await expect(dialog.locator(".save-status-badge")).toContainText("Saved");

    // 3. Download tender .ics from drawer and validate RFC 5545 content
    const downloadPromise = page.waitForEvent("download");
    await dialog.getByRole("link", { name: /Add to Calendar/i }).first().click();
    const download = await downloadPromise;
    expect(download.suggestedFilename().endsWith(".ics")).toBe(true);
    const icsPath = await download.path();
    expect(icsPath).toBeTruthy();
    const icsText = await readFile(icsPath!, "utf8");
    expect(icsText).toContain("BEGIN:VCALENDAR");
    expect(icsText).toContain("VERSION:2.0");
    expect(icsText).toContain("BEGIN:VEVENT");
    expect(icsText).toContain("BEGIN:VALARM");
    expect(icsText).toContain("TRIGGER:-PT48H");
    expect(icsText).toContain("Pre-Bid Meeting");
    expect(icsText).toContain("END:VCALENDAR");

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);

    // 4. Reload directly into #pipeline and confirm Quoted status persisted
    await page.goto("/#pipeline");
    await expect(page.getByRole("heading", { name: "Bid Pipeline", exact: true })).toBeVisible();
    const pipelineTitle = page.getByRole("button", { name: target.title, exact: true }).first();
    await expect(pipelineTitle).toBeVisible();

    const cardSelect = page.locator(".pipeline-card select.bid-status-select").first();
    await expect(cardSelect).toHaveValue("submitted");

    // Re-open drawer from pipeline and assert saved status & notes survived reload
    await pipelineTitle.click();
    const reopened = page.getByRole("dialog");
    await expect(reopened).toBeVisible();
    await expect(reopened.getByRole("button", { name: "Quoted", exact: true })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(reopened.getByLabel("Notes", { exact: true })).toHaveValue(
      "Submitted quote with ICU compliance matrix.",
    );

    // 5. Verify pipeline bundle .ics & CSV export endpoints
    const bundleIcs = await request.get("/backend/pipeline/calendar.ics");
    expect(bundleIcs.ok()).toBe(true);
    const bundleText = await bundleIcs.text();
    expect(bundleText).toContain("BEGIN:VCALENDAR");
    expect(bundleText).toContain("END:VCALENDAR");

    const csvResp = await request.get("/backend/pipeline/export.csv");
    expect(csvResp.ok()).toBe(true);
    const csvText = await csvResp.text();
    expect(csvText).toContain("Bid Number,Title");
    expect(csvText).toContain(target.id);

    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
  } finally {
    await request.patch(`/backend/tenders/${encodeURIComponent(target.key)}/pipeline`, {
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
  }
});
