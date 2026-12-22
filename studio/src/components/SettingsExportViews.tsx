import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Download, Moon, Sun, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api, mediaUrl } from "../lib/api";
import { CAPTION_PRESETS } from "../lib/types";
import { useStudioStore } from "../store/studioStore";
import { Badge, Button, Panel, classificationTone, fmtBytes } from "./ui";

export function SettingsView() {
  const qc = useQueryClient();
  const { theme, toggleTheme } = useStudioStore();
  const settings = useQuery({ queryKey: ["settings"], queryFn: api.getSettings });
  const cache = useQuery({ queryKey: ["cache"], queryFn: api.cacheStatus });

  const [provider, setProvider] = useState("baseline");
  const [quality, setQuality] = useState<"fast" | "balanced" | "maximum">("balanced");
  const [fallback, setFallback] = useState<"deterministic" | "strict">("deterministic");
  const [preset, setPreset] = useState("clean_minimal");
  const [maxMb, setMaxMb] = useState(512);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    if (settings.data) {
      setProvider(settings.data.provider);
      setQuality(settings.data.quality);
      setFallback(settings.data.fallback_policy);
      setPreset(settings.data.default_caption_preset);
    }
  }, [settings.data]);

  const saveMut = useMutation({
    mutationFn: () =>
      api.saveSettings({
        provider,
        quality,
        fallback_policy: fallback,
        default_caption_preset: preset,
      }),
    onSuccess: () => {
      setMsg("Settings saved (no plaintext secrets stored).");
      qc.invalidateQueries({ queryKey: ["settings"] });
    },
  });

  const pruneMut = useMutation({
    mutationFn: (dry: boolean) => api.pruneCache(maxMb, dry),
    onSuccess: (res) => {
      setMsg(JSON.stringify(res));
      qc.invalidateQueries({ queryKey: ["cache"] });
    },
  });

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Settings & Cache</h1>
          <p className="mt-1 text-sm text-[var(--rf-muted)]">
            Persistent non-secret defaults, theme, and safe cache pruning protecting active jobs.
          </p>
        </div>
        <Button size="sm" onClick={toggleTheme}>
          {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          {theme === "dark" ? "Light Theme" : "Dark Theme"}
        </Button>
      </div>

      {msg && (
        <div className="rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-xs">
          {msg}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
        <Panel title="Engine Defaults">
          <div className="space-y-3 text-sm">
            <div>
              <label className="mb-1 block text-xs text-[var(--rf-muted)]">Default Provider</label>
              <select
                value={provider}
                onChange={(e) => setProvider(e.target.value)}
                className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2"
              >
                <option value="baseline">baseline</option>
                <option value="ollama">ollama</option>
                <option value="compatible">compatible</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs text-[var(--rf-muted)]">Default Quality</label>
              <select
                value={quality}
                onChange={(e) => setQuality(e.target.value as "fast" | "balanced" | "maximum")}
                className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2"
              >
                <option value="fast">fast</option>
                <option value="balanced">balanced</option>
                <option value="maximum">maximum</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs text-[var(--rf-muted)]">Fallback Policy</label>
              <select
                value={fallback}
                onChange={(e) => setFallback(e.target.value as "deterministic" | "strict")}
                className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2"
              >
                <option value="deterministic">deterministic</option>
                <option value="strict">strict</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs text-[var(--rf-muted)]">Default Caption Preset</label>
              <select
                value={preset}
                onChange={(e) => setPreset(e.target.value)}
                className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2"
              >
                {CAPTION_PRESETS.map((c) => (
                  <option key={c.id} value={c.id}>{c.label}</option>
                ))}
              </select>
            </div>
            <Button variant="primary" onClick={() => saveMut.mutate()} disabled={saveMut.isPending}>
              Save Defaults
            </Button>
          </div>
        </Panel>

        <Panel title="Cache Storage">
          <div className="space-y-3 text-xs">
            <div className="tnum text-sm font-semibold">
              Total cached: {cache.data ? fmtBytes(cache.data.total_bytes) : "—"} (
              {cache.data?.total_files ?? 0} files)
            </div>
            <div className="space-y-1.5">
              {(cache.data?.categories ?? []).map((c) => (
                <div
                  key={c.name}
                  className="flex items-center justify-between rounded bg-[var(--rf-elevated)] px-2.5 py-1.5"
                >
                  <span className="font-mono">{c.name}</span>
                  <span className="tnum text-[var(--rf-muted)]">
                    {c.file_count} files · {fmtBytes(c.total_bytes)}
                  </span>
                </div>
              ))}
            </div>
            <div className="flex items-center gap-2 pt-2">
              <label className="text-[var(--rf-muted)]">Quota (MiB)</label>
              <input
                type="number"
                min={0}
                value={maxMb}
                onChange={(e) => setMaxMb(Number(e.target.value))}
                className="tnum w-24 rounded border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2 py-1"
              />
              <Button size="sm" onClick={() => pruneMut.mutate(true)}>Dry Run</Button>
              <Button size="sm" variant="danger" onClick={() => pruneMut.mutate(false)}>
                <Trash2 className="h-3.5 w-3.5" /> Prune
              </Button>
            </div>
          </div>
        </Panel>
      </div>
    </div>
  );
}

export function ExportView() {
  const { selectedJobId, selectJob } = useStudioStore();
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.listJobs });
  const completed = (jobs.data ?? []).filter((j) => j.state === "completed");
  const jobId = selectedJobId ?? completed[0]?.id ?? null;

  const reels = useQuery({
    queryKey: ["reels", jobId],
    queryFn: () => api.listReels(jobId!),
    enabled: Boolean(jobId),
  });
  const [ack, setAck] = useState<Record<number, boolean>>({});
  const [msg, setMsg] = useState<string | null>(null);

  const exportMut = useMutation({
    mutationFn: ({ idx, acknowledge }: { idx: number; acknowledge: boolean }) =>
      api.exportReel(jobId!, idx, acknowledge),
    onSuccess: (res) =>
      setMsg(`Exported to ${res.export_dir} (auto_published: ${String(res.auto_published)})`),
    onError: (e: Error) => setMsg(`Export blocked: ${e.message}`),
  });

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Export Center</h1>
          <p className="mt-1 text-sm text-[var(--rf-muted)]">
            Quality-gated local bundle export. Always sets <code>auto_published: false</code>.
          </p>
        </div>
        {completed.length > 0 && (
          <select
            value={jobId ?? ""}
            onChange={(e) => selectJob(e.target.value, 1)}
            className="tnum rounded-lg border border-[var(--rf-border)] bg-[var(--rf-surface)] px-3 py-2 text-xs"
          >
            {completed.map((j) => (
              <option key={j.id} value={j.id}>Job {j.id.slice(0, 12)}</option>
            ))}
          </select>
        )}
      </div>

      {msg && (
        <div className="rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-xs">
          {msg}
        </div>
      )}

      {!jobId ? (
        <Panel>
          <p className="text-sm text-[var(--rf-muted)]">No completed jobs ready for export.</p>
        </Panel>
      ) : (
        <div className="space-y-4">
          {(reels.data ?? []).map((r) => {
            const cls = r.quality_report?.classification ?? "unknown";
            const needsAck = ["human_review_required", "repair_failed", "rejected", "unknown"].includes(cls);
            return (
              <Panel
                key={r.reel_index}
                title={`Reel #${r.reel_index} — ${r.bundle?.publishing_metadata?.title || "Untitled"}`}
                actions={<Badge tone={classificationTone(cls)}>{cls}</Badge>}
              >
                <div className="space-y-3 text-xs">
                  {needsAck && (
                    <label className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-amber-300">
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                      <span className="flex-1">
                        Unresolved quality classification (<code>{cls}</code>). Acknowledge before
                        exporting.
                      </span>
                      <input
                        type="checkbox"
                        checked={Boolean(ack[r.reel_index])}
                        onChange={(e) =>
                          setAck((prev) => ({ ...prev, [r.reel_index]: e.target.checked }))
                        }
                      />
                    </label>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={needsAck && !ack[r.reel_index]}
                      onClick={() =>
                        exportMut.mutate({ idx: r.reel_index, acknowledge: Boolean(ack[r.reel_index]) })
                      }
                    >
                      <Download className="h-3.5 w-3.5" /> Export Bundle
                    </Button>
                    {["captions.srt", "captions.ass", "creative.json", "quality_report.json"].map((art) => (
                      <a
                        key={art}
                        href={mediaUrl(`/api/v1/jobs/${jobId}/reels/${r.reel_index}/artifact/${art}`)}
                        download={art}
                        className="inline-flex h-8 items-center rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2.5 hover:bg-[var(--rf-hover)]"
                      >
                        {art}
                      </a>
                    ))}
                  </div>
                </div>
              </Panel>
            );
          })}
        </div>
      )}
    </div>
  );
}
