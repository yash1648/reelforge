export type NavPage =
  | "dashboard"
  | "import"
  | "jobs"
  | "workspace"
  | "assets"
  | "hardware"
  | "settings"
  | "export";

export interface SourceInfo {
  id: string;
  project_id: string;
  original_name: string;
  managed_name: string;
  sha256: string;
  size_bytes: number;
  duration_s: number;
  width: number;
  height: number;
  fps: number;
  video_codec: string;
  audio_codec: string;
  created: number;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  created: number;
  updated: number;
  source_id: string | null;
  source: SourceInfo | null;
  job_ids: string[];
  reel_count?: number;
  latest_job_state?: string | null;
}

export interface JobSummary {
  id: string;
  state: "running" | "completed" | "failed" | "cancelled" | "interrupted";
  stage: string;
  created: number;
  updated: number;
  cancel: number;
  error: string | null;
  config: Record<string, unknown>;
  reel_count?: number;
  job_qa_issues?: string[];
  diagnostics?: { error: string; diagnostic: string } | null;
}

export interface QualityFinding {
  check_id: string;
  category: string;
  severity: "critical" | "error" | "warning" | "info";
  status: string;
  message: string;
  measured?: unknown;
  threshold?: unknown;
  timestamps_s?: number[];
  confidence?: number;
  remediation?: string;
}

export interface QualityCheck {
  id: string;
  category: string;
  status: string;
  score: number | null;
  findings: QualityFinding[];
  evidence?: Record<string, unknown>;
}

export interface QualityReport {
  schema_version: number;
  policy_version: string;
  classification: string;
  quality_index: number | null;
  category_scores: Record<string, number | null>;
  evidence_coverage: number;
  checks: QualityCheck[];
  findings: QualityFinding[];
  repair_history?: Array<{
    attempt: number;
    actions: Array<{ target: string; action: string; reason: string }>;
    resolved_findings: string[];
    remaining_findings: string[];
  }>;
  duration_ms?: number;
  note?: string;
}

export interface CreativeTimeline {
  duration_us: number;
  framing: string;
  caption_preset: string;
  editing_intensity: string;
  reduced_motion: boolean;
  text_layers: Array<{ text: string; start_us: number; end_us: number; kind?: string }>;
  graphic_layers: Array<{ kind: string; start_us: number; end_us: number; label?: string }>;
  overlay_layers: Array<{ asset_id: string; start_us: number; end_us: number; opacity?: number }>;
  effects: Array<{ kind: string; start_us: number; end_us: number; intensity?: number }>;
  transition_in: { kind: string; duration_us: number };
  transition_out: { kind: string; duration_us: number };
  audio: {
    target_lufs: number;
    true_peak_dbtp: number;
    highpass_hz?: number;
    compress: boolean;
    denoise: boolean;
    fade_in_ms?: number;
    fade_out_ms?: number;
    music_asset_id?: string | null;
    music_duck_db?: number;
  };
}

export interface ReelItem {
  reel_index: number;
  has_video: boolean;
  bundle: {
    classification?: string;
    quality_index?: number | null;
    profile?: string;
    source_interval_s?: { start: number; end: number; duration: number };
    ranking?: { score: number; reasons: string[] };
    publishing_metadata?: {
      title: string;
      description: string;
      hashtags: string[];
      auto_published: boolean;
    };
    director_decisions?: Record<string, unknown> | null;
    human_review_required?: boolean;
  } | null;
  quality_report: QualityReport | null;
  creative: CreativeTimeline | null;
}

export interface ProviderStatus {
  name: string;
  installed: boolean;
  authenticated: boolean;
  available: boolean;
  authorized: boolean;
  verified: boolean;
  reason?: string;
  endpoint?: string;
}

export interface AssetRecord {
  asset_id: string;
  kind: string;
  filename: string;
  sha256: string;
  size_bytes: number;
  license: string;
  provenance: string;
  tags: string[];
  duration_s?: number | null;
  width?: number | null;
  height?: number | null;
}

export interface HardwareReport {
  cpu_model: string;
  cpu_logical_cores: number;
  ram_total_mib: number;
  ram_available_mib: number;
  nvidia_gpu: {
    available: boolean;
    name: string;
    total_mib: number;
    used_mib: number;
    free_mib: number;
    utilization_pct: number;
  };
  dri_nodes: Array<{ path: string; vendor_id: string; device_id: string; vendor_name: string }>;
  ffmpeg_version: string;
  hw_encoders: Record<string, boolean>;
  hw_decoders: Record<string, boolean>;
  vaapi_device: string | null;
  ct2_cuda_compute_types: string[];
  ort_providers: string[];
  opencv_version: string;
}

export interface CacheStats {
  root: string;
  total_files: number;
  total_bytes: number;
  total_mb: number;
  categories: Array<{
    name: string;
    path: string;
    exists: boolean;
    file_count: number;
    total_bytes: number;
    oldest_mtime: number | null;
    newest_mtime: number | null;
  }>;
}

export interface UserSettings {
  provider: string;
  provider_url: string;
  provider_model: string;
  api_key_env: string;
  allow_remote_api: boolean;
  quality: "fast" | "balanced" | "maximum";
  fallback_policy: "deterministic" | "strict";
  default_framing: string;
  default_caption_preset: string;
  default_ranking_mode: string;
}

export const CAPTION_PRESETS = [
  { id: "clean_minimal", label: "Clean Minimal", desc: "Crisp high-contrast subtitles" },
  { id: "bold_kinetic", label: "Bold Kinetic", desc: "Punchy scale-pop word highlights" },
  { id: "podcast_highlight", label: "Podcast Highlight", desc: "Active word pill emphasis" },
  { id: "cinematic_minimal", label: "Cinematic Minimal", desc: "Refined tracked lower titles" },
  { id: "educational_highlight", label: "Educational Highlight", desc: "Key-term accent coloring" },
  { id: "documentary_clean", label: "Documentary Clean", desc: "Broadcast-style balanced pacing" },
  { id: "creator_punch", label: "Creator Punch", desc: "High-energy short-form framing" },
  { id: "tech_neon", label: "Tech Neon", desc: "Sharp dark-mode violet glow" },
] as const;

export const LAYOUT_OPTIONS = [
  "smart",
  "fit",
  "center",
  "face",
  "split_vertical",
  "pip",
  "group",
  "content_focus",
] as const;

export const PROFILE_OPTIONS = [
  "auto",
  "podcast",
  "interview",
  "educational",
  "storytelling",
  "creator",
  "cinematic",
  "tutorial",
] as const;
