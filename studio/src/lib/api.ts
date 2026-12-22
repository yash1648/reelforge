import type {
  AssetRecord,
  CacheStats,
  CreativeTimeline,
  HardwareReport,
  JobSummary,
  Project,
  ProviderStatus,
  ReelItem,
  UserSettings,
} from "./types";

export function getSessionToken(): string {
  const meta = document.querySelector<HTMLMetaElement>('meta[name="reelforge-session"]');
  if (meta?.content) return meta.content;
  const fromSession = sessionStorage.getItem("rf_session_token");
  if (fromSession) return fromSession;
  return "";
}

export function setSessionToken(token: string): void {
  sessionStorage.setItem("rf_session_token", token.trim());
}

export function mediaUrl(path: string): string {
  const token = getSessionToken();
  const sep = path.includes("?") ? "&" : "?";
  return token ? `${path}${sep}token=${encodeURIComponent(token)}` : path;
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getSessionToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, { ...init, headers });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) msg = String(body.detail);
    } catch {
      // ignore non-json error body
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => fetch("/api/v1/health").then((r) => r.json()),
  session: () => req<{ authenticated: boolean; version: string }>("/api/v1/session"),

  // Projects
  listProjects: () => req<Project[]>("/api/v1/projects"),
  createProject: (name: string, description = "") =>
    req<Project>("/api/v1/projects", {
      method: "POST",
      body: JSON.stringify({ name, description }),
    }),
  deleteProject: (id: string) =>
    req<{ deleted: boolean }>(`/api/v1/projects/${id}`, { method: "DELETE" }),
  importFile: (projectId: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<Record<string, unknown>>(`/api/v1/projects/${projectId}/import`, {
      method: "POST",
      body: fd,
    });
  },
  importLocal: (projectId: string, path: string) =>
    req<Record<string, unknown>>(`/api/v1/projects/${projectId}/import-local`, {
      method: "POST",
      body: JSON.stringify({ path }),
    }),

  // Jobs
  listJobs: () => req<JobSummary[]>("/api/v1/jobs"),
  getJob: (id: string) => req<JobSummary & Record<string, unknown>>(`/api/v1/jobs/${id}`),
  createJob: (payload: Record<string, unknown>) =>
    req<{ ticket: string; job_id: string | null; state: string }>("/api/v1/jobs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  cancelJob: (id: string) => req<JobSummary>(`/api/v1/jobs/${id}/cancel`, { method: "POST" }),
  recoverJob: (id: string) => req<JobSummary>(`/api/v1/jobs/${id}/recover`, { method: "POST" }),

  // Reels & Timeline
  listReels: (jobId: string) => req<ReelItem[]>(`/api/v1/jobs/${jobId}/reels`),
  saveTimeline: (jobId: string, reelIndex: number, creative: CreativeTimeline, note: string) =>
    req<{ saved: boolean; revision: number; creative: CreativeTimeline }>(
      `/api/v1/jobs/${jobId}/reels/${reelIndex}/timeline`,
      { method: "PUT", body: JSON.stringify({ creative, note }) },
    ),
  rerenderReel: (jobId: string, reelIndex: number) =>
    req<{ rerendered: boolean; encoder: string; quality_report: Record<string, unknown> }>(
      `/api/v1/jobs/${jobId}/reels/${reelIndex}/rerender`,
      { method: "POST" },
    ),
  exportReel: (jobId: string, reelIndex: number, acknowledgeWarnings: boolean) =>
    req<{
      export_dir: string;
      exported_files: string[];
      classification: string;
      auto_published: boolean;
    }>(`/api/v1/jobs/${jobId}/reels/${reelIndex}/export`, {
      method: "POST",
      body: JSON.stringify({ acknowledge_warnings: acknowledgeWarnings }),
    }),

  // Providers / Models / Hardware / Cache / Settings
  listProviders: () => req<ProviderStatus[]>("/api/v1/providers"),
  listProviderModels: (name: string) =>
    req<Array<{ name: string; size_bytes?: number }>>(`/api/v1/providers/${name}/models`),
  modelsStatus: () => req<Record<string, unknown>>("/api/v1/models"),
  hardware: (smoke = false) => req<HardwareReport>(`/api/v1/hardware?smoke=${smoke}`),
  cacheStatus: () => req<CacheStats>("/api/v1/cache"),
  pruneCache: (maxMb: number, dryRun = false) =>
    req<Record<string, unknown>>("/api/v1/cache/prune", {
      method: "POST",
      body: JSON.stringify({ max_mb: maxMb, dry_run: dryRun }),
    }),
  getSettings: () => req<UserSettings>("/api/v1/settings"),
  saveSettings: (patch: Partial<UserSettings>) =>
    req<UserSettings>("/api/v1/settings", { method: "PUT", body: JSON.stringify(patch) }),

  // Assets
  listAssets: (q = "") => req<AssetRecord[]>(`/api/v1/assets${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  uploadAsset: (fd: FormData) => req<AssetRecord>("/api/v1/assets", { method: "POST", body: fd }),
  deleteAsset: (id: string) =>
    req<{ deleted: boolean }>(`/api/v1/assets/${id}`, { method: "DELETE" }),

  // Feedback
  listFeedback: (jobId?: string) =>
    req<Array<Record<string, unknown>>>(
      `/api/v1/feedback${jobId ? `?job_id=${encodeURIComponent(jobId)}` : ""}`,
    ),
  addFeedback: (payload: Record<string, unknown>) =>
    req<{ id: string; saved: boolean }>("/api/v1/feedback", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
