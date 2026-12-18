import type { PipelineStage } from "./types";

export type TrackedPipelineStage = Exclude<PipelineStage, "none">;

export type PipelineStageMeta = {
  value: PipelineStage;
  label: string;
  description: string;
  active: boolean;
};

export const PIPELINE_STAGES_META: Readonly<Record<PipelineStage, PipelineStageMeta>> = {
  none: {
    value: "none",
    label: "Not set",
    description: "Not currently tracked in the bid pipeline.",
    active: false,
  },
  shortlisted: {
    value: "shortlisted",
    label: "Shortlisted",
    description: "Flagged for technical evaluation and bid/no-bid review.",
    active: true,
  },
  preparing_docs: {
    value: "preparing_docs",
    label: "Preparing Docs",
    description: "Active bid preparation: specs, OEM MAF, EMD, and BOQ.",
    active: true,
  },
  submitted: {
    value: "submitted",
    label: "Quoted",
    description: "Quote submitted on portal; awaiting closing or evaluation.",
    active: true,
  },
  won: {
    value: "won",
    label: "Won",
    description: "Contract or purchase order awarded.",
    active: false,
  },
  lost: {
    value: "lost",
    label: "Lost",
    description: "Bid not awarded or lost in evaluation.",
    active: false,
  },
  no_bid: {
    value: "no_bid",
    label: "No Bid",
    description: "Reviewed and intentionally declined to bid.",
    active: false,
  },
};

export const TRACKED_STAGE_ORDER: ReadonlyArray<TrackedPipelineStage> = [
  "shortlisted",
  "preparing_docs",
  "submitted",
  "won",
  "lost",
  "no_bid",
];

export const ACTIVE_TRACKED_STAGES: ReadonlyArray<TrackedPipelineStage> = [
  "shortlisted",
  "preparing_docs",
  "submitted",
];

export const ALL_PIPELINE_STAGE_OPTIONS: ReadonlyArray<PipelineStageMeta> = [
  PIPELINE_STAGES_META.none,
  ...TRACKED_STAGE_ORDER.map((stage) => PIPELINE_STAGES_META[stage]),
];

export function getPipelineStageMeta(stage?: PipelineStage | null): PipelineStageMeta {
  if (!stage || !(stage in PIPELINE_STAGES_META)) {
    return PIPELINE_STAGES_META.none;
  }
  return PIPELINE_STAGES_META[stage];
}

export function getPipelineStageLabel(stage?: PipelineStage | null): string {
  return getPipelineStageMeta(stage).label;
}

export function isTrackedPipelineStage(
  stage?: PipelineStage | null,
): stage is TrackedPipelineStage {
  return Boolean(stage && stage !== "none" && stage in PIPELINE_STAGES_META);
}
