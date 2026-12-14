"use client";

import { ArrowUpRight, CalendarPlus, Check, Sparkles, X } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useId, useRef, useState } from "react";
import { InlineBanner, labelOf, safeSource } from "../dashboard-ui";
import {
  ApiError,
  PIPELINE_STAGE_OPTIONS,
  fetchTenderPipeline,
  formatInr,
  isAbortError,
  isoToIstDatetimeLocal,
  istDatetimeLocalToIso,
  normalizeDisplayStage,
  notifyPipelineUpdated,
  pipelineStageLabel,
  tenderCalendarUrl,
  updateTenderPipeline,
} from "../lib/api";
import {
  deadlineNote,
  displayedDeadline,
  formattedDate,
  submissionTime,
  tenderIsListingOnly,
} from "../lib/format";
import type {
  BidChecklist,
  Dimension,
  PipelineStage,
  Tender,
  TenderPipelinePatch,
  TenderPipelineRecord,
} from "../lib/types";
import { TenderEvidence } from "../tender-evidence";
import {
  DispositionExplanation,
  TenderLifecycle,
  TenderReasons,
  verificationLabel,
} from "../tender-visibility";

const CHECKLIST_ITEMS: ReadonlyArray<{ key: keyof BidChecklist; label: string }> = [
  { key: "tech_specs_checked", label: "Tech Specs Checked" },
  { key: "oem_maf_ready", label: "OEM / MAF Ready" },
  { key: "emd_arranged", label: "EMD Arranged" },
  { key: "boq_priced", label: "BOQ Priced" },
  { key: "docs_uploaded", label: "Uploaded on Portal" },
];

type PipelineFormState = {
  stage: PipelineStage;
  emdAmount: string;
  emdExempt: boolean;
  estimatedValue: string;
  quotedValue: string;
  preBidLocal: string;
  preBidLocation: string;
  assignedOwner: string;
  internalNotes: string;
  costingNotes: string;
  checklist: Required<BidChecklist>;
};

function emptyChecklist(raw?: BidChecklist | null): Required<BidChecklist> {
  return {
    tech_specs_checked: Boolean(raw?.tech_specs_checked),
    oem_maf_ready: Boolean(raw?.oem_maf_ready),
    emd_arranged: Boolean(raw?.emd_arranged),
    boq_priced: Boolean(raw?.boq_priced),
    docs_uploaded: Boolean(raw?.docs_uploaded),
  };
}

function initialFormFromTender(tender: Tender): PipelineFormState {
  const summary = tender.pipeline;
  return {
    stage: summary?.pipeline_stage ?? "none",
    emdAmount: summary?.emd_amount_inr != null ? String(summary.emd_amount_inr) : "",
    emdExempt: Boolean(summary?.emd_exempt),
    estimatedValue: summary?.estimated_value_inr != null ? String(summary.estimated_value_inr) : "",
    quotedValue: summary?.quoted_value_inr != null ? String(summary.quoted_value_inr) : "",
    preBidLocal: isoToIstDatetimeLocal(summary?.pre_bid_meeting_at),
    preBidLocation: "",
    assignedOwner: summary?.assigned_owner ?? "",
    internalNotes: "",
    costingNotes: "",
    checklist: emptyChecklist(),
  };
}

function formFromRecord(record: TenderPipelineRecord): PipelineFormState {
  return {
    stage: record.pipeline_stage ?? "none",
    emdAmount: record.emd_amount_inr != null ? String(record.emd_amount_inr) : "",
    emdExempt: Boolean(record.emd_exempt),
    estimatedValue: record.estimated_value_inr != null ? String(record.estimated_value_inr) : "",
    quotedValue: record.quoted_value_inr != null ? String(record.quoted_value_inr) : "",
    preBidLocal: isoToIstDatetimeLocal(record.pre_bid_meeting_at),
    preBidLocation: record.pre_bid_location ?? "",
    assignedOwner: record.assigned_owner ?? "",
    internalNotes: record.internal_notes ?? "",
    costingNotes: record.costing_notes ?? "",
    checklist: emptyChecklist(record.checklist_json),
  };
}

function parseNumericPreview(raw: string): number | null {
  const cleaned = raw.replace(/,/g, "").trim();
  if (!cleaned) return null;
  const num = Number(cleaned);
  return Number.isFinite(num) && num >= 0 ? num : null;
}

function parseOptionalRupees(raw: string, fieldLabel: string): { value: number | null; error?: string } {
  const cleaned = raw.replace(/,/g, "").trim();
  if (!cleaned) return { value: null };
  const num = Number(cleaned);
  if (!Number.isFinite(num) || num < 0) {
    return { value: null, error: `${fieldLabel} must be a non-negative amount in INR.` };
  }
  return { value: Math.round(num * 100) / 100 };
}

export function TenderDetailDrawer({
  tender,
  regions,
  onClose,
  onChanged,
  onOpenPrimary,
}: {
  tender: Tender;
  regions: Dimension[];
  onClose: () => void;
  onChanged: () => void;
  onOpenPrimary?: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const userEditedRef = useRef(false);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const formIdPrefix = useId();
  const tenderKey = tender.key ?? null;

  const [form, setForm] = useState<PipelineFormState>(() => initialFormFromTender(tender));
  const [suggestedEmd, setSuggestedEmd] = useState<number | null>(null);
  const [suggestedPreBidAt, setSuggestedPreBidAt] = useState<string | null>(null);
  const [pipelineLoading, setPipelineLoading] = useState<boolean>(Boolean(tenderKey));
  const [pipelineLoadError, setPipelineLoadError] = useState<string>("");
  const [pipelineReloadNonce, setPipelineReloadNonce] = useState(0);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [savedConfirmed, setSavedConfirmed] = useState(false);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (!dialog.open) {
      dialog.showModal();
    }

    // Light-dismiss pointerdown/pointerup fallback when native closedby="any" is unsupported
    let pressedOutside = false;
    const isOutside = (event: PointerEvent) => {
      const rect = dialog.getBoundingClientRect();
      return (
        event.clientX < rect.left ||
        event.clientX > rect.right ||
        event.clientY < rect.top ||
        event.clientY > rect.bottom
      );
    };
    const onPointerDown = (event: PointerEvent) => {
      pressedOutside = isOutside(event);
    };
    const onPointerUp = (event: PointerEvent) => {
      if (pressedOutside && isOutside(event)) {
        dialog.close();
        onCloseRef.current();
      }
      pressedOutside = false;
    };

    dialog.addEventListener("pointerdown", onPointerDown);
    dialog.addEventListener("pointerup", onPointerUp);
    return () => {
      dialog.removeEventListener("pointerdown", onPointerDown);
      dialog.removeEventListener("pointerup", onPointerUp);
    };
  }, []);

  useEffect(() => {
    userEditedRef.current = false;
    setForm(initialFormFromTender(tender));
    setSuggestedEmd(null);
    setSuggestedPreBidAt(null);
    setSaveError("");
    setSavedConfirmed(false);
    setDirty(false);
    setPipelineLoadError("");

    if (!tenderKey) {
      setPipelineLoading(false);
      return;
    }

    const controller = new AbortController();
    setPipelineLoading(true);

    void fetchTenderPipeline(tenderKey, controller.signal)
      .then((record) => {
        if (controller.signal.aborted) return;
        if (!userEditedRef.current) {
          setForm(formFromRecord(record));
          setDirty(false);
        }
        setSuggestedEmd(
          typeof record.suggested_emd_inr === "number" && Number.isFinite(record.suggested_emd_inr)
            ? record.suggested_emd_inr
            : null,
        );
        setSuggestedPreBidAt(record.suggested_pre_bid_at ?? null);
        setPipelineLoadError("");
      })
      .catch((error) => {
        if (controller.signal.aborted || isAbortError(error)) return;
        if (error instanceof ApiError && error.status === 404) {
          setPipelineLoadError("");
          return;
        }
        setPipelineLoadError(
          error instanceof Error
            ? error.message
            : "Could not load saved bid pipeline details for this tender.",
        );
      })
      .finally(() => {
        if (!controller.signal.aborted) setPipelineLoading(false);
      });

    return () => controller.abort();
    // Only re-fetch when the tender identity or explicit retry counter changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tenderKey, pipelineReloadNonce]);

  const updateField = useCallback(
    <K extends keyof PipelineFormState>(field: K, value: PipelineFormState[K]) => {
      userEditedRef.current = true;
      setForm((prev) => ({ ...prev, [field]: value }));
      setDirty(true);
      setSavedConfirmed(false);
      setSaveError("");
    },
    [],
  );

  const toggleChecklist = useCallback((key: keyof BidChecklist, checked: boolean) => {
    userEditedRef.current = true;
    setForm((prev) => ({
      ...prev,
      checklist: {
        ...prev.checklist,
        [key]: checked,
      },
    }));
    setDirty(true);
    setSavedConfirmed(false);
    setSaveError("");
  }, []);

  async function handleSavePipeline(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tenderKey || saving) return;

    const emdParsed = parseOptionalRupees(form.emdAmount, "EMD Amount");
    if (emdParsed.error) {
      setSaveError(emdParsed.error);
      return;
    }
    const estParsed = parseOptionalRupees(form.estimatedValue, "Estimated Value");
    if (estParsed.error) {
      setSaveError(estParsed.error);
      return;
    }
    const quotedParsed = parseOptionalRupees(form.quotedValue, "Quoted Value");
    if (quotedParsed.error) {
      setSaveError(quotedParsed.error);
      return;
    }

    const patch: TenderPipelinePatch = {
      pipeline_stage: form.stage,
      emd_amount_inr: emdParsed.value,
      emd_exempt: form.emdExempt,
      estimated_value_inr: estParsed.value,
      quoted_value_inr: quotedParsed.value,
      pre_bid_meeting_at: istDatetimeLocalToIso(form.preBidLocal),
      pre_bid_location: form.preBidLocation.trim() || null,
      assigned_owner: form.assignedOwner.trim() || null,
      internal_notes: form.internalNotes.trim() || null,
      costing_notes: form.costingNotes.trim() || null,
      checklist_json: { ...form.checklist },
    };

    setSaving(true);
    setSaveError("");
    setSavedConfirmed(false);
    try {
      const updated = await updateTenderPipeline(tenderKey, patch);
      setForm(formFromRecord(updated));
      setSuggestedEmd(
        typeof updated.suggested_emd_inr === "number" && Number.isFinite(updated.suggested_emd_inr)
          ? updated.suggested_emd_inr
          : suggestedEmd,
      );
      setSuggestedPreBidAt(updated.suggested_pre_bid_at ?? suggestedPreBidAt);
      setDirty(false);
      setSavedConfirmed(true);
      notifyPipelineUpdated();
      onChanged();
    } catch (error) {
      setSaveError(
        error instanceof Error ? error.message : "Failed to save bid pipeline tracking details.",
      );
    } finally {
      setSaving(false);
    }
  }

  const checklistCompleted = CHECKLIST_ITEMS.reduce(
    (sum, item) => sum + (form.checklist[item.key] ? 1 : 0),
    0,
  );
  const emdPreview = parseNumericPreview(form.emdAmount);
  const estimatedPreview = parseNumericPreview(form.estimatedValue);
  const quotedPreview = parseNumericPreview(form.quotedValue);
  const preBidPreviewIso = istDatetimeLocalToIso(form.preBidLocal);

  const url = safeSource(tender.url);
  const submissionSource = safeSource(tender.submission_window_url ?? null);
  const clarifications = (tender.clarifications ?? []).filter(
    (entry) => Boolean(entry.question || entry.text),
  );

  const details: [string, string | number | null | undefined][] = [
    [tenderIsListingOnly(tender) ? "Provisional listing reference" : "Tender ID", tender.id],
    ["Equipment", tender.category],
    ["Buyer", tender.buyer],
    ["Institution", tender.institution],
    ...(tender.watchlist_buyer ? ([["Watchlist buyer", tender.watchlist_buyer]] as [string, string][]) : []),
    ["Region", tender.region ?? "Region unverified"],
    ["Quantity", tender.quantity ?? "Quantity unknown"],
    ["Published", tender.published ? formattedDate(tender.published) : "Publication date unknown"],
    ["Deadline", displayedDeadline(tender)],
    ...(tender.procurement_stage ? ([["Procurement stage", tender.procurement_stage]] as [string, string][]) : []),
    ...(tender.gte_reported_closing
      ? ([["GTE listing closing time", tender.gte_reported_closing]] as [string, string][])
      : []),
    ...(tender.original_closing_under_review
      ? ([
          [
            "Document closing under review",
            /^\d{4}-\d{2}-\d{2}$/.test(tender.original_closing_under_review)
              ? formattedDate(tender.original_closing_under_review)
              : submissionTime(tender.original_closing_under_review),
          ],
        ] as [string, string][])
      : []),
    ...(tender.submission_opens_at && tender.submission_closes_at
      ? ([
          ["Published submission opens", submissionTime(tender.submission_opens_at)],
          ["Published submission closes", submissionTime(tender.submission_closes_at)],
          [
            "Submission window checked",
            tender.submission_window_checked_at
              ? submissionTime(tender.submission_window_checked_at)
              : null,
          ],
        ] as [string, string | null][])
      : []),
    ...(tender.primary_disposition
      ? ([["Primary disposition", labelOf(tender.primary_disposition)]] as [string, string][])
      : []),
    ["Equipment verification", verificationLabel(tender.dimensions?.equipment ?? tender.equipment_verification)],
    [
      "Delivery region verification",
      verificationLabel(tender.dimensions?.geography ?? tender.geography_verification),
    ],
    ["Deadline verification", verificationLabel(tender.deadline_verification)],
    ...(tender.dimensions?.lifecycle
      ? ([["Lifecycle stage", labelOf(tender.dimensions.lifecycle)]] as [string, string][])
      : []),
    ...(tender.dimensions?.workflow
      ? ([["Workflow state", labelOf(tender.dimensions.workflow)]] as [string, string][])
      : []),
    ...(tender.dimensions?.legal
      ? ([["Legal verification", labelOf(tender.dimensions.legal)]] as [string, string][])
      : []),
    ["Source", tender.source],
    ["Last checked", tender.checked ? formattedDate(tender.checked) : "Pending official check"],
  ];

  const emdId = `${formIdPrefix}-emd`;
  const emdExemptId = `${formIdPrefix}-emd-exempt`;
  const estimatedId = `${formIdPrefix}-estimated`;
  const quotedId = `${formIdPrefix}-quoted`;
  const preBidId = `${formIdPrefix}-prebid`;
  const preBidLocationId = `${formIdPrefix}-prebid-location`;
  const ownerId = `${formIdPrefix}-owner`;
  const internalNotesId = `${formIdPrefix}-internal-notes`;
  const costingNotesId = `${formIdPrefix}-costing-notes`;
  const pipelineHeadingId = `${formIdPrefix}-pipeline-heading`;

  return (
    <dialog
      ref={dialogRef}
      className="tender-dialog tender-drawer"
      onCancel={(event) => {
        event.preventDefault();
        dialogRef.current?.close();
        onClose();
      }}
      aria-labelledby="tender-detail-title"
    >
      <header>
        <div style={{ minInlineSize: 0, flex: 1 }}>
          <h2 id="tender-detail-title">{tender.title}</h2>
          <div className="tender-drawer-meta-bar">
            <code className="cell-mono">{tender.id}</code>
            <TenderLifecycle
              buckets={tender.buckets}
              primaryDisposition={tender.primary_disposition}
            />
            {form.stage !== "none" ? (
              <span className={`badge badge-stage-${form.stage}`}>
                <span className="status-dot" aria-hidden="true" />
                {pipelineStageLabel(form.stage)}
              </span>
            ) : null}
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flex: "none" }}>
          {tenderKey ? (
            <a
              href={tenderCalendarUrl(tenderKey)}
              download
              className="button button-sm"
            >
              <CalendarPlus size={14} aria-hidden />
              Add to Calendar (.ics)
            </a>
          ) : null}
          <button
            className="icon-button"
            type="button"
            aria-label="Close tender details"
            onClick={() => {
              dialogRef.current?.close();
              onClose();
            }}
          >
            <X size={19} aria-hidden />
          </button>
        </div>
      </header>

      <DispositionExplanation explanation={tender.disposition_explanation} />
      {tender.synthesized_title ? (
        <p className="tender-context">Short label generated from the official listing.</p>
      ) : null}
      {deadlineNote(tender) ? <p className="tender-context">{deadlineNote(tender)}</p> : null}

      <div className="tender-drawer-links">
        {url ? (
          <a className="button scan-primary" href={url} target="_blank" rel="noreferrer">
            Open official notice
            <ArrowUpRight size={15} aria-hidden />
          </a>
        ) : null}
        {submissionSource ? (
          <a className="button" href={submissionSource} target="_blank" rel="noreferrer">
            Official submission window
            <ArrowUpRight size={15} aria-hidden />
          </a>
        ) : null}
        {onOpenPrimary ? (
          <button className="button" type="button" onClick={onOpenPrimary}>
            Open primary review
          </button>
        ) : null}
      </div>

      {tenderKey ? (
        <section className="pipeline-drawer-section" aria-labelledby={pipelineHeadingId}>
          <div className="pipeline-drawer-header">
            <h3 id={pipelineHeadingId}>Bid Status &amp; Notes</h3>
            {pipelineLoading ? (
              <span className="tender-context" role="status">
                Loading saved status…
              </span>
            ) : form.stage !== "none" ? (
              <span className={`badge badge-stage-${form.stage}`}>
                <span className="status-dot" aria-hidden="true" />
                {pipelineStageLabel(form.stage)}
              </span>
            ) : (
              <span className="tender-context">Not set</span>
            )}
          </div>

          {pipelineLoadError ? (
            <InlineBanner
              tone="warn"
              title="Could not load saved bid status"
              detail={pipelineLoadError}
              onRetry={() => setPipelineReloadNonce((n) => n + 1)}
            />
          ) : null}

          <form onSubmit={(e) => void handleSavePipeline(e)} aria-labelledby={pipelineHeadingId} style={{ display: "grid", gap: 14 }}>
            <div style={{ display: "grid", gap: 6 }}>
              <span style={{ fontSize: 12, fontWeight: 600, color: "var(--soft-text)" }}>
                Bid Status
              </span>
              <div className="stage-pill-group" role="group" aria-label="Bid status">
                {PIPELINE_STAGE_OPTIONS.map((opt) => {
                  const normalizedStage = normalizeDisplayStage(form.stage);
                  const active = normalizedStage === opt.value;
                  return (
                    <button
                      key={opt.value}
                      type="button"
                      className={`stage-pill${active ? " is-active" : ""}`}
                      aria-pressed={active}
                      onClick={() => {
                        if (normalizedStage !== opt.value) {
                          updateField("stage", opt.value);
                        }
                      }}
                    >
                      {opt.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="commercial-field">
              <label htmlFor={internalNotesId}>Notes</label>
              <textarea
                id={internalNotesId}
                name="internal_notes"
                rows={2}
                placeholder="Quick notes, pricing reminders, follow-up actions…"
                value={form.internalNotes}
                onChange={(e) => updateField("internalNotes", e.target.value)}
              />
            </div>

            <details className="drawer-optional-details">
              <summary>
                <span>Commercial details, pre-bid &amp; checklist (optional)</span>
                {checklistCompleted > 0 ? (
                  <span className="checklist-progress-badge">
                    {checklistCompleted} / {CHECKLIST_ITEMS.length}
                  </span>
                ) : null}
              </summary>
              <div style={{ display: "grid", gap: 14 }}>
                <div className="commercial-grid">
                  <div className="commercial-field">
                    <label htmlFor={emdId}>EMD Amount (₹)</label>
                    <input
                      id={emdId}
                      name="emd_amount_inr"
                      type="number"
                      inputMode="decimal"
                      min="0"
                      step="any"
                      placeholder={form.emdExempt ? "Exempt from EMD" : "e.g. 150000"}
                      disabled={form.emdExempt}
                      style={form.emdExempt ? { opacity: 0.55 } : undefined}
                      value={form.emdAmount}
                      onChange={(e) => updateField("emdAmount", e.target.value)}
                    />
                    {!form.emdExempt && emdPreview != null ? (
                      <small className="tender-context">INR preview: {formatInr(emdPreview)}</small>
                    ) : null}
                    <label className="checkbox-inline" htmlFor={emdExemptId}>
                      <input
                        id={emdExemptId}
                        name="emd_exempt"
                        type="checkbox"
                        checked={form.emdExempt}
                        onChange={(e) => updateField("emdExempt", e.target.checked)}
                      />
                      EMD Exempt (MSME / Startup / Govt. waiver)
                    </label>
                    {suggestedEmd != null && !form.emdExempt && !form.emdAmount.trim() ? (
                      <button
                        type="button"
                        className="suggestion-chip"
                        onClick={() => updateField("emdAmount", String(suggestedEmd))}
                      >
                        <Sparkles size={12} aria-hidden />
                        Apply detected from NIT: {formatInr(suggestedEmd)}
                      </button>
                    ) : null}
                  </div>

                  <div className="commercial-field">
                    <label htmlFor={estimatedId}>Estimated Value (₹)</label>
                    <input
                      id={estimatedId}
                      name="estimated_value_inr"
                      type="number"
                      inputMode="decimal"
                      min="0"
                      step="any"
                      placeholder="e.g. 4500000"
                      value={form.estimatedValue}
                      onChange={(e) => updateField("estimatedValue", e.target.value)}
                    />
                    {estimatedPreview != null ? (
                      <small className="tender-context">INR preview: {formatInr(estimatedPreview)}</small>
                    ) : null}
                  </div>

                  <div className="commercial-field">
                    <label htmlFor={quotedId}>Quoted Value (₹)</label>
                    <input
                      id={quotedId}
                      name="quoted_value_inr"
                      type="number"
                      inputMode="decimal"
                      min="0"
                      step="any"
                      placeholder="e.g. 4250000"
                      value={form.quotedValue}
                      onChange={(e) => updateField("quotedValue", e.target.value)}
                    />
                    {quotedPreview != null ? (
                      <small className="tender-context">INR preview: {formatInr(quotedPreview)}</small>
                    ) : null}
                  </div>

                  <div className="commercial-field">
                    <label htmlFor={preBidId}>Pre-Bid Meeting Date &amp; Time (IST)</label>
                    <input
                      id={preBidId}
                      name="pre_bid_meeting_at"
                      type="datetime-local"
                      value={form.preBidLocal}
                      onChange={(e) => updateField("preBidLocal", e.target.value)}
                    />
                    <small className="tender-context">
                      {preBidPreviewIso ? submissionTime(preBidPreviewIso) : "Asia/Kolkata (+05:30)"}
                    </small>
                    {suggestedPreBidAt && !form.preBidLocal.trim() ? (
                      <button
                        type="button"
                        className="suggestion-chip"
                        onClick={() => updateField("preBidLocal", isoToIstDatetimeLocal(suggestedPreBidAt))}
                      >
                        <Sparkles size={12} aria-hidden />
                        Apply detected from NIT: {submissionTime(suggestedPreBidAt)}
                      </button>
                    ) : null}
                  </div>

                  <div className="commercial-field">
                    <label htmlFor={preBidLocationId}>Pre-Bid Location</label>
                    <input
                      id={preBidLocationId}
                      name="pre_bid_location"
                      type="text"
                      maxLength={240}
                      placeholder="Conference hall / VC link"
                      value={form.preBidLocation}
                      onChange={(e) => updateField("preBidLocation", e.target.value)}
                    />
                  </div>

                  <div className="commercial-field">
                    <label htmlFor={ownerId}>Assigned Owner</label>
                    <input
                      id={ownerId}
                      name="assigned_owner"
                      type="text"
                      maxLength={120}
                      placeholder="e.g. Sales / Bid Manager"
                      value={form.assignedOwner}
                      onChange={(e) => updateField("assignedOwner", e.target.value)}
                    />
                  </div>
                </div>

                <div style={{ display: "grid", gap: 8 }}>
                  <div className="checklist-header">
                    <span>Bid-Prep Checklist</span>
                    <span className="checklist-progress-badge">
                      {checklistCompleted} / {CHECKLIST_ITEMS.length}
                    </span>
                  </div>
                  <div className="checklist-grid">
                    {CHECKLIST_ITEMS.map((item) => (
                      <label key={item.key} className="checklist-item">
                        <input
                          type="checkbox"
                          name={`checklist_${item.key}`}
                          checked={form.checklist[item.key]}
                          onChange={(e) => toggleChecklist(item.key, e.target.checked)}
                        />
                        <span>{item.label}</span>
                      </label>
                    ))}
                  </div>
                </div>

                <div className="commercial-field">
                  <label htmlFor={costingNotesId}>Costing / Margin Notes</label>
                  <textarea
                    id={costingNotesId}
                    name="costing_notes"
                    rows={2}
                    placeholder="OEM landed cost, CMC/AMC allowance, target margin…"
                    value={form.costingNotes}
                    onChange={(e) => updateField("costingNotes", e.target.value)}
                  />
                </div>
              </div>
            </details>

            <div className="save-bar">
              <div style={{ minInlineSize: 0 }}>
                {saveError ? (
                  <p role="alert" style={{ color: "var(--danger)", fontSize: 12.5, fontWeight: 600 }}>
                    {saveError}
                  </p>
                ) : savedConfirmed && !dirty ? (
                  <span className="save-status-badge" role="status">
                    <Check size={14} aria-hidden />
                    Saved
                  </span>
                ) : dirty ? (
                  <span className="tender-context" role="status">
                    Unsaved changes
                  </span>
                ) : null}
              </div>
              <div className="save-bar-actions">
                <a
                  href={tenderCalendarUrl(tenderKey)}
                  download
                  className="button button-sm"
                >
                  <CalendarPlus size={14} aria-hidden />
                  Add to Calendar (.ics)
                </a>
                <button
                  type="submit"
                  className="button scan-primary"
                  disabled={saving || pipelineLoading}
                >
                  {saving ? "Saving…" : "Save Tracking"}
                </button>
              </div>
            </div>
          </form>
        </section>
      ) : null}

      <dl>
        {details.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd className={label.includes("ID") || label.includes("reference") ? "cell-mono" : undefined}>
              {value ?? "Unknown"}
            </dd>
          </div>
        ))}
      </dl>

      <TenderReasons reasons={tender.verification_reasons} />

      {clarifications.length > 0 ? (
        <section className="tender-reasons-section">
          <h3>Buyer clarifications</h3>
          <ul className="tender-reasons">
            {clarifications.map((item, index) => {
              const link = safeSource(item.source_url);
              return (
                <li key={`${index}:${item.question ?? item.text}`}>
                  <span>{item.question ?? item.text}</span>
                  {link ? (
                    <>
                      {" "}
                      <a className="text-link" href={link} target="_blank" rel="noreferrer">
                        {item.label || "Official reference"}
                        <ArrowUpRight size={13} aria-hidden />
                      </a>
                    </>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}

      {tenderKey ? (
        <TenderEvidence
          tenderId={tenderKey}
          regions={regions}
          key={tenderKey}
          onChanged={onChanged}
        />
      ) : null}
    </dialog>
  );
}
