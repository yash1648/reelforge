import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link2, Sparkles, Upload } from "lucide-react";
import { useState } from "react";
import { api, mediaUrl } from "../lib/api";
import { CAPTION_PRESETS, LAYOUT_OPTIONS, PROFILE_OPTIONS } from "../lib/types";
import { useStudioStore } from "../store/studioStore";
import { Badge, Button, Panel, fmtBytes, fmtTime } from "./ui";

export function ImportView() {
  const qc = useQueryClient();
  const { selectedProjectId, selectProject, selectJob, setPage } = useStudioStore();
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.listProjects });
  const providers = useQuery({ queryKey: ["providers"], queryFn: api.listProviders });

  const [sourceMode, setSourceMode] = useState<"local" | "youtube">("local");
  const [localPath, setLocalPath] = useState("");
  const [youtubeUrl, setYoutubeUrl] = useState("");
  const [confirmRights, setConfirmRights] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [provider, setProvider] = useState("baseline");
  const [providerModel, setProviderModel] = useState("");
  const [quality, setQuality] = useState<"fast" | "balanced" | "maximum">("balanced");
  const [profile, setProfile] = useState("auto");
  const [intensity, setIntensity] = useState<"minimal" | "balanced" | "dynamic">("balanced");
  const [framing, setFraming] = useState("smart");
  const [preset, setPreset] = useState("clean_minimal");
  const [count, setCount] = useState(2);
  const [minSec, setMinSec] = useState(8);
  const [maxSec, setMaxSec] = useState(35);
  const [encoder, setEncoder] = useState("auto");
  const [device, setDevice] = useState("auto");
  const [fallbackPolicy, setFallbackPolicy] = useState("deterministic");
  const [transcriptPath, setTranscriptPath] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const activeProject =
    projects.data?.find((p) => p.id === selectedProjectId) ?? projects.data?.[0] ?? null;

  const uploadMut = useMutation({
    mutationFn: async (file: File) => {
      let pid = activeProject?.id;
      if (!pid) {
        const created = await api.createProject(file.name.replace(/\.[^.]+$/, ""));
        pid = created.id;
        selectProject(pid);
      }
      return api.importFile(pid, file);
    },
    onSuccess: () => {
      setErrorMsg(null);
      qc.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  const localMut = useMutation({
    mutationFn: async () => {
      let pid = activeProject?.id;
      if (!pid) {
        const created = await api.createProject("Local Import");
        pid = created.id;
        selectProject(pid);
      }
      return api.importLocal(pid, localPath.trim());
    },
    onSuccess: () => {
      setErrorMsg(null);
      qc.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  const looksLikeYouTubeUrl = (() => {
    try {
      const u = new URL(youtubeUrl.trim());
      return (
        u.protocol === "https:" &&
        ["youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"].includes(
          u.hostname.toLowerCase(),
        )
      );
    } catch {
      return false;
    }
  })();

  const canGenerate =
    sourceMode === "youtube"
      ? looksLikeYouTubeUrl && confirmRights
      : Boolean(activeProject?.source_id);

  const genMut = useMutation({
    mutationFn: () => {
      const base = {
        project_id: activeProject?.id ?? null,
        minimum: minSec,
        maximum: maxSec,
        count,
        framing,
        caption_preset: preset,
        profile,
        intensity,
        encoder,
        device,
        provider,
        provider_model: providerModel,
        quality,
        fallback_policy: fallbackPolicy,
        transcript: transcriptPath.trim() || null,
        no_director: provider === "baseline",
      };
      if (sourceMode === "youtube") {
        if (!looksLikeYouTubeUrl) throw new Error("Enter a valid HTTPS YouTube URL.");
        if (!confirmRights)
          throw new Error("Confirm that downloading and processing this video is permitted.");
        return api.createJob({
          ...base,
          youtube_url: youtubeUrl.trim(),
          confirm_remote_rights: true,
        });
      }
      if (!activeProject?.source_id) throw new Error("Import a source video first.");
      return api.createJob({
        ...base,
        source_id: activeProject.source_id,
      });
    },
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["jobs"] });
      qc.invalidateQueries({ queryKey: ["projects"] });
      if (res.job_id) selectJob(res.job_id, 1);
      setPage("jobs");
    },
    onError: (e: Error) => setErrorMsg(e.message),
  });

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Import & Generate</h1>
        <p className="mt-1 text-sm text-[var(--rf-muted)]">
          Import local footage securely and configure deterministic or local AI reel generation.
        </p>
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-2.5 text-sm text-red-300">
          {errorMsg}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Panel title="1. Source Video">
          <div className="space-y-4">
            <div>
              <label className="mb-1 block text-xs text-[var(--rf-muted)]" htmlFor="active-proj">
                Target Project
              </label>
              <select
                id="active-proj"
                value={activeProject?.id ?? ""}
                onChange={(e) => selectProject(e.target.value || null)}
                className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
              >
                <option value="">Create new project on import</option>
                {(projects.data ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex gap-1 rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] p-1">
              <button
                type="button"
                onClick={() => setSourceMode("local")}
                className={`flex-1 rounded-md px-3 py-1.5 text-xs font-medium cursor-pointer transition-colors ${
                  sourceMode === "local"
                    ? "bg-[var(--rf-surface)] text-[var(--rf-text)]"
                    : "text-[var(--rf-muted)] hover:text-[var(--rf-text)]"
                }`}
              >
                Local File
              </button>
              <button
                type="button"
                onClick={() => setSourceMode("youtube")}
                className={`flex flex-1 items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium cursor-pointer transition-colors ${
                  sourceMode === "youtube"
                    ? "bg-[var(--rf-surface)] text-[var(--rf-text)]"
                    : "text-[var(--rf-muted)] hover:text-[var(--rf-text)]"
                }`}
              >
                <Link2 className="h-3.5 w-3.5" /> YouTube URL
              </button>
            </div>

            {sourceMode === "local" ? (
              <>
                <div
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragOver(true);
                  }}
                  onDragLeave={() => setDragOver(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDragOver(false);
                    const f = e.dataTransfer.files?.[0];
                    if (f) uploadMut.mutate(f);
                  }}
                  className={`rounded-xl border-2 border-dashed p-6 text-center transition-colors ${
                    dragOver
                      ? "border-[var(--rf-accent)] bg-[var(--rf-accent-soft)]"
                      : "border-[var(--rf-border)] bg-[var(--rf-elevated)]/40"
                  }`}
                >
                  <Upload className="mx-auto h-6 w-6 text-[var(--rf-muted)]" />
                  <p className="mt-2 text-sm font-medium">Drop MP4, MOV, MKV, or WebM here</p>
                  <p className="mt-1 text-xs text-[var(--rf-muted)]">
                    Copied into managed local storage and validated with ffprobe (2 GiB max).
                  </p>
                  <label className="mt-3 inline-flex h-8 cursor-pointer items-center rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 text-xs font-medium hover:bg-[var(--rf-hover)]">
                    Choose File
                    <input
                      type="file"
                      accept="video/mp4,video/quicktime,video/webm,video/x-matroska"
                      className="sr-only"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (f) uploadMut.mutate(f);
                      }}
                    />
                  </label>
                </div>

                <div className="flex gap-2">
                  <input
                    value={localPath}
                    onChange={(e) => setLocalPath(e.target.value)}
                    placeholder="Or enter local path (e.g. evidence/corpus/01_talking_head.mp4)"
                    className="flex-1 rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-xs"
                  />
                  <Button
                    size="sm"
                    onClick={() => localMut.mutate()}
                    disabled={!localPath.trim() || localMut.isPending}
                  >
                    Import Path
                  </Button>
                </div>
              </>
            ) : (
              <div className="space-y-3 rounded-xl border border-[var(--rf-border)] bg-[var(--rf-elevated)]/40 p-4">
                <div>
                  <label
                    className="mb-1 block text-xs text-[var(--rf-muted)]"
                    htmlFor="youtube-url-input"
                  >
                    YouTube URL
                  </label>
                  <input
                    id="youtube-url-input"
                    type="url"
                    value={youtubeUrl}
                    onChange={(e) => setYoutubeUrl(e.target.value)}
                    placeholder="https://www.youtube.com/watch?v=..."
                    className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                  />
                  {youtubeUrl.trim() && !looksLikeYouTubeUrl && (
                    <p className="mt-1 text-xs text-red-400">
                      Only HTTPS youtube.com or youtu.be video URLs are supported.
                    </p>
                  )}
                </div>
                <label className="flex cursor-pointer items-start gap-2 text-xs text-[var(--rf-muted)]">
                  <input
                    type="checkbox"
                    checked={confirmRights}
                    onChange={(e) => setConfirmRights(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span>
                    I own this video or have permission to download and process it locally.
                  </span>
                </label>
                <p className="text-[11px] text-[var(--rf-dim)]">
                  Downloaded via isolated yt-dlp + DNS-pinned public-IP proxy into your ReelForge
                  workspace, merged with FFmpeg, verified with ffprobe, and processed directly into
                  reels. Reuses cached downloads when available.
                </p>
              </div>
            )}

            {sourceMode === "local" && activeProject?.source && (
              <div className="space-y-2 rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] p-3">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium truncate">{activeProject.source.original_name}</span>
                  <Badge tone="ok">ffprobe verified</Badge>
                </div>
                <video
                  src={mediaUrl(`/api/v1/sources/${activeProject.source.id}/stream`)}
                  preload="metadata"
                  controls
                  className="aspect-video w-full rounded-md bg-black"
                />
                <div className="tnum grid grid-cols-3 gap-2 text-xs text-[var(--rf-muted)]">
                  <span>{activeProject.source.width}×{activeProject.source.height}</span>
                  <span>{fmtTime(activeProject.source.duration_s)} · {activeProject.source.fps} fps</span>
                  <span>{activeProject.source.video_codec}/{activeProject.source.audio_codec} · {fmtBytes(activeProject.source.size_bytes)}</span>
                </div>
              </div>
            )}
          </div>
        </Panel>

        <Panel title="2. Generation Settings">
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">AI Provider</label>
                <select
                  value={provider}
                  onChange={(e) => setProvider(e.target.value)}
                  className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                >
                  <option value="baseline">Deterministic (No LLM)</option>
                  <option value="ollama">Ollama (Local)</option>
                  <option value="compatible">OpenAI-Compatible API</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">Quality Mode</label>
                <select
                  value={quality}
                  onChange={(e) => setQuality(e.target.value as "fast" | "balanced" | "maximum")}
                  className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                >
                  <option value="fast">Fast</option>
                  <option value="balanced">Balanced</option>
                  <option value="maximum">Maximum</option>
                </select>
              </div>
            </div>

            {provider !== "baseline" && (
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">Model Name</label>
                <input
                  value={providerModel}
                  onChange={(e) => setProviderModel(e.target.value)}
                  placeholder="e.g. qwen2.5:3b"
                  className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                />
              </div>
            )}

            <div className="flex flex-wrap gap-1.5">
              {(providers.data ?? []).map((p) => (
                <Badge
                  key={p.name}
                  tone={p.authorized && p.available ? "ok" : p.authorized ? "warn" : "muted"}
                >
                  {p.name}: {!p.authorized ? "disabled" : p.available ? "ready" : "offline"}
                </Badge>
              ))}
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">Content Profile</label>
                <select
                  value={profile}
                  onChange={(e) => setProfile(e.target.value)}
                  className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                >
                  {PROFILE_OPTIONS.map((p) => (
                    <option key={p} value={p}>{p}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">Editing Intensity</label>
                <select
                  value={intensity}
                  onChange={(e) => setIntensity(e.target.value as "minimal" | "balanced" | "dynamic")}
                  className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                >
                  <option value="minimal">Minimal</option>
                  <option value="balanced">Balanced</option>
                  <option value="dynamic">Dynamic</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">Caption Preset</label>
                <select
                  value={preset}
                  onChange={(e) => setPreset(e.target.value)}
                  className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                >
                  {CAPTION_PRESETS.map((c) => (
                    <option key={c.id} value={c.id}>{c.label}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">Framing Layout</label>
                <select
                  value={framing}
                  onChange={(e) => setFraming(e.target.value)}
                  className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                >
                  {LAYOUT_OPTIONS.map((l) => (
                    <option key={l} value={l}>{l}</option>
                  ))}
                </select>
              </div>
            </div>

            <div className="grid grid-cols-3 gap-3">
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">Reels</label>
                <input
                  type="number"
                  min={1}
                  max={20}
                  value={count}
                  onChange={(e) => setCount(Number(e.target.value))}
                  className="tnum w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">Min (s)</label>
                <input
                  type="number"
                  min={1}
                  max={180}
                  value={minSec}
                  onChange={(e) => setMinSec(Number(e.target.value))}
                  className="tnum w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">Max (s)</label>
                <input
                  type="number"
                  min={1}
                  max={180}
                  value={maxSec}
                  onChange={(e) => setMaxSec(Number(e.target.value))}
                  className="tnum w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                />
              </div>
            </div>

            <div className="grid grid-cols-3 gap-3">
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">Encoder</label>
                <select
                  value={encoder}
                  onChange={(e) => setEncoder(e.target.value)}
                  className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2 py-2 text-xs"
                >
                  <option value="auto">auto</option>
                  <option value="h264_nvenc">h264_nvenc</option>
                  <option value="libx264">libx264</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">ASR Device</label>
                <select
                  value={device}
                  onChange={(e) => setDevice(e.target.value)}
                  className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2 py-2 text-xs"
                >
                  <option value="auto">auto</option>
                  <option value="cuda">cuda</option>
                  <option value="cpu">cpu</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-[var(--rf-muted)]">Fallback</label>
                <select
                  value={fallbackPolicy}
                  onChange={(e) => setFallbackPolicy(e.target.value)}
                  className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2 py-2 text-xs"
                >
                  <option value="deterministic">deterministic</option>
                  <option value="strict">strict</option>
                </select>
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs text-[var(--rf-muted)]">
                Optional Transcript JSON (skips ASR)
              </label>
              <input
                value={transcriptPath}
                onChange={(e) => setTranscriptPath(e.target.value)}
                placeholder="Optional path to validated microsecond transcript.json"
                className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-xs"
              />
            </div>

            <Button
              variant="primary"
              className="w-full"
              disabled={!canGenerate || genMut.isPending}
              onClick={() => genMut.mutate()}
            >
              <Sparkles className="h-4 w-4" />
              {genMut.isPending
                ? "Starting Job..."
                : sourceMode === "youtube"
                  ? "Download & Generate Reels"
                  : "Generate Reels"}
            </Button>
          </div>
        </Panel>
      </div>
    </div>
  );
}
