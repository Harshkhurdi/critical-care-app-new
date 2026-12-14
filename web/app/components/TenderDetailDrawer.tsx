"use client";

import { ArrowUpRight, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { labelOf, safeSource } from "../dashboard-ui";
import {
  deadlineNote,
  displayedDeadline,
  formattedDate,
  submissionTime,
  tenderIsListingOnly,
} from "../lib/format";
import type { Dimension, Tender } from "../lib/types";
import { TenderEvidence } from "../tender-evidence";
import {
  DispositionExplanation,
  TenderLifecycle,
  TenderReasons,
  verificationLabel,
} from "../tender-visibility";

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
        onClose();
      }
      pressedOutside = false;
    };

    dialog.addEventListener("pointerdown", onPointerDown);
    dialog.addEventListener("pointerup", onPointerUp);
    return () => {
      dialog.removeEventListener("pointerdown", onPointerDown);
      dialog.removeEventListener("pointerup", onPointerUp);
    };
  }, [onClose]);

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
        <div>
          <h2 id="tender-detail-title">{tender.title}</h2>
          <div className="tender-drawer-meta-bar">
            <code className="cell-mono">{tender.id}</code>
            <TenderLifecycle
              buckets={tender.buckets}
              primaryDisposition={tender.primary_disposition}
            />
          </div>
        </div>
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
      </header>

      <DispositionExplanation explanation={tender.disposition_explanation} />
      {tender.synthesized_title ? (
        <p className="tender-context">Short label generated from the official listing.</p>
      ) : null}
      {deadlineNote(tender) ? <p className="tender-context">{deadlineNote(tender)}</p> : null}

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

      {tender.key ? (
        <TenderEvidence
          tenderId={tender.key}
          regions={regions}
          key={tender.key}
          onChanged={onChanged}
        />
      ) : null}
    </dialog>
  );
}
