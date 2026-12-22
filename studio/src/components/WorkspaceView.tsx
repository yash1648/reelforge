import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Pause,
  Play,
  Redo2,
  RefreshCw,
  Save,
  Trash2,
  Undo2,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, mediaUrl } from "../lib/api";
import { CAPTION_PRESETS, type CreativeTimeline, LAYOUT_OPTIONS } from "../lib/types";
import { useStudioStore } from "../store/studioStore";
import { Badge, Button, Panel, classificationTone, fmtTime } from "./ui";

type TabId = "captions" | "creative" | "qa" | "feedback";

export function WorkspaceView() {
  const qc = useQueryClient();
  const { selectedJobId, selectedReelIndex, selectJob, selectReel, setPage } = useStudioStore();
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.listJobs });
  const completedJobs = (jobs.data ?? []).filter((j) => j.state === "completed");
  const jobId = selectedJobId ?? completedJobs[0]?.id ?? null;

  const reels = useQuery({
    queryKey: ["reels", jobId],
    queryFn: () => api.listReels(jobId!),
    enabled: Boolean(jobId),
  });

  const activeReel =
    reels.data?.find((r) => r.reel_index === selectedReelIndex) ?? reels.data?.[0] ?? null;

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [curTime, setCurTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [tab, setTab] = useState<TabId>("captions");
  const [zoom, setZoom] = useState(1);
  const [draft, setDraft] = useState<CreativeTimeline | null>(null);
  const [undoStack, setUndoStack] = useState<CreativeTimeline[]>([]);
  const [redoStack, setRedoStack] = useState<CreativeTimeline[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [videoBust, setVideoBust] = useState(0);

  // Feedback state
  const [fbDecision, setFbDecision] = useState<"accept" | "reject">("accept");
  const [fbHook, setFbHook] = useState(4);
  const [fbComp, setFbComp] = useState(4);
  const [fbFrame, setFbFrame] = useState(4);
  const [fbCap, setFbCap] = useState(4);
  const [fbReason, setFbReason] = useState("");
  const [fbNotes, setFbNotes] = useState("");

  useEffect(() => {
    if (activeReel?.creative) {
      setDraft(structuredClone(activeReel.creative));
      setUndoStack([]);
      setRedoStack([]);
    }
  }, [jobId, activeReel?.reel_index]);

  const applyEdit = (next: CreativeTimeline) => {
    if (draft) {
      setUndoStack((u) => [...u.slice(-24), draft]);
      setRedoStack([]);
    }
    setDraft(next);
  };

  const undo = () => {
    if (!undoStack.length || !draft) return;
    const prev = undoStack[undoStack.length - 1];
    setUndoStack((u) => u.slice(0, -1));
    setRedoStack((r) => [draft, ...r]);
    setDraft(prev);
  };

  const redo = () => {
    if (!redoStack.length || !draft) return;
    const next = redoStack[0];
    setRedoStack((r) => r.slice(1));
    setUndoStack((u) => [...u, draft]);
    setDraft(next);
  };

  const seek = (sec: number) => {
    if (!videoRef.current) return;
    videoRef.current.currentTime = Math.max(0, Math.min(duration || 9999, sec));
    setCurTime(videoRef.current.currentTime);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.tagName?.match(/INPUT|TEXTAREA|SELECT/)) return;
      if (e.code === "Space") {
        e.preventDefault();
        if (videoRef.current?.paused) videoRef.current.play();
        else videoRef.current?.pause();
      } else if (e.key.toLowerCase() === "j") {
        seek(curTime - 2);
      } else if (e.key.toLowerCase() === "l") {
        seek(curTime + 2);
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo();
        else undo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [curTime, duration, draft, undoStack, redoStack]);

  const saveMut = useMutation({
    mutationFn: () => {
      if (!jobId || !activeReel || !draft) throw new Error("No active reel");
      return api.saveTimeline(jobId, activeReel.reel_index, draft, "Studio timeline edit");
    },
    onSuccess: (res) => {
      setStatusMsg(`Saved timeline revision #${res.revision}`);
      qc.invalidateQueries({ queryKey: ["reels", jobId] });
    },
    onError: (e: Error) => setStatusMsg(`Save failed: ${e.message}`),
  });

  const rerenderMut = useMutation({
    mutationFn: async () => {
      if (!jobId || !activeReel || !draft) throw new Error("No active reel");
      await api.saveTimeline(jobId, activeReel.reel_index, draft, "Pre-rerender save");
      return api.rerenderReel(jobId, activeReel.reel_index);
    },
    onSuccess: (res) => {
      setVideoBust((v) => v + 1);
      setStatusMsg(`Re-rendered with ${res.encoder}`);
      qc.invalidateQueries({ queryKey: ["reels", jobId] });
    },
    onError: (e: Error) => setStatusMsg(`Re-render failed: ${e.message}`),
  });

  const fbMut = useMutation({
    mutationFn: () => {
      if (!jobId || !activeReel) throw new Error("No active reel");
      return api.addFeedback({
        job_id: jobId,
        candidate_idx: activeReel.reel_index - 1,
        decision: fbDecision,
        hook_rating: fbHook,
        completeness_rating: fbComp,
        framing_rating: fbFrame,
        caption_rating: fbCap,
        rejection_reason: fbReason,
        notes: fbNotes,
      });
    },
    onSuccess: () => {
      setStatusMsg("Human review saved locally to feedback.sqlite");
      setFbNotes("");
      setFbReason("");
    },
    onError: (e: Error) => setStatusMsg(`Feedback error: ${e.message}`),
  });

  if (!jobId || (!reels.isLoading && !reels.data?.length)) {
    return (
      <div className="mx-auto max-w-3xl p-8">
        <Panel title="No Generated Reels Yet">
          <p className="text-sm text-[var(--rf-muted)]">
            Import a source video and run a generation job to inspect reels, edit timelines, and
            review quality checks here.
          </p>
          <Button variant="primary" className="mt-4" onClick={() => setPage("import")}>
            Go to Import & Generate
          </Button>
        </Panel>
      </div>
    );
  }

  const clipDurS = (draft?.duration_us ?? (duration * 1_000_000)) / 1_000_000 || 1;
  const qrep = activeReel?.quality_report;

  return (
    <div className="flex h-[calc(100vh-3.5rem)] flex-col overflow-hidden">
      {/* Top workspace toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--rf-border)] bg-[var(--rf-surface)] px-4 py-2">
        <div className="flex items-center gap-2">
          <select
            aria-label="Select Job"
            value={jobId}
            onChange={(e) => selectJob(e.target.value, 1)}
            className="tnum rounded-md border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2.5 py-1 text-xs"
          >
            {completedJobs.map((j) => (
              <option key={j.id} value={j.id}>
                Job {j.id.slice(0, 10)} ({j.reel_count ?? 0} reels)
              </option>
            ))}
          </select>
          {qrep && (
            <Badge tone={classificationTone(qrep.classification)}>
              {qrep.classification}
              {qrep.quality_index != null ? ` · ${qrep.quality_index}` : ""}
            </Badge>
          )}
          {statusMsg && <span className="text-xs text-[var(--rf-muted)]">{statusMsg}</span>}
        </div>
        <div className="flex items-center gap-1.5">
          <Button size="sm" variant="ghost" onClick={undo} disabled={!undoStack.length} title="Undo">
            <Undo2 className="h-3.5 w-3.5" />
          </Button>
          <Button size="sm" variant="ghost" onClick={redo} disabled={!redoStack.length} title="Redo">
            <Redo2 className="h-3.5 w-3.5" />
          </Button>
          <Button size="sm" onClick={() => saveMut.mutate()} disabled={!draft || saveMut.isPending}>
            <Save className="h-3.5 w-3.5" /> Save
          </Button>
          <Button
            size="sm"
            variant="primary"
            onClick={() => rerenderMut.mutate()}
            disabled={!draft || rerenderMut.isPending}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${rerenderMut.isPending ? "animate-spin" : ""}`} />
            {rerenderMut.isPending ? "Rendering..." : "Re-render"}
          </Button>
        </div>
      </div>

      {/* Main 3-column studio grid */}
      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[220px_1fr_340px]">
        {/* Reel sidebar */}
        <aside className="overflow-y-auto border-r border-[var(--rf-border)] bg-[var(--rf-surface)] p-3">
          <div className="mb-2 text-xs font-semibold text-[var(--rf-muted)]">Generated Reels</div>
          <div className="space-y-2">
            {(reels.data ?? []).map((r) => {
              const sel = r.reel_index === activeReel?.reel_index;
              return (
                <button
                  key={r.reel_index}
                  onClick={() => selectReel(r.reel_index)}
                  className={`w-full rounded-lg border p-2.5 text-left transition-colors cursor-pointer ${
                    sel
                      ? "border-[var(--rf-accent)] bg-[var(--rf-accent-soft)]"
                      : "border-[var(--rf-border)] bg-[var(--rf-elevated)] hover:bg-[var(--rf-hover)]"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold">Reel #{r.reel_index}</span>
                    <Badge tone={classificationTone(r.quality_report?.classification)}>
                      {r.quality_report?.quality_index ?? "—"}
                    </Badge>
                  </div>
                  <p className="mt-1 line-clamp-2 text-xs text-[var(--rf-muted)]">
                    {r.bundle?.publishing_metadata?.title || "Untitled reel"}
                  </p>
                  {r.bundle?.source_interval_s && (
                    <p className="tnum mt-1 text-[11px] text-[var(--rf-dim)]">
                      {fmtTime(r.bundle.source_interval_s.start)} →{" "}
                      {fmtTime(r.bundle.source_interval_s.end)}
                    </p>
                  )}
                </button>
              );
            })}
          </div>
        </aside>

        {/* Central 9:16 preview */}
        <main className="flex min-h-0 flex-col items-center justify-center bg-[var(--rf-bg)] p-4">
          {activeReel?.has_video ? (
            <div className="flex h-full max-h-[540px] flex-col items-center gap-3">
              <video
                ref={videoRef}
                key={`${jobId}-${activeReel.reel_index}-${videoBust}`}
                src={mediaUrl(
                  `/api/v1/jobs/${jobId}/reels/${activeReel.reel_index}/video?v=${videoBust}`,
                )}
                preload="metadata"
                className="min-h-0 flex-1 rounded-xl border border-[var(--rf-border)] bg-black shadow-2xl"
                style={{ aspectRatio: "9/16" }}
                onPlay={() => setPlaying(true)}
                onPause={() => setPlaying(false)}
                onTimeUpdate={(e) => setCurTime(e.currentTarget.currentTime)}
                onLoadedMetadata={(e) => setDuration(e.currentTarget.duration)}
                controls
              />
              <div className="flex items-center gap-3">
                <Button
                  size="sm"
                  onClick={() => {
                    if (videoRef.current?.paused) videoRef.current.play();
                    else videoRef.current?.pause();
                  }}
                >
                  {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                  {playing ? "Pause" : "Play"}
                </Button>
                <span className="tnum text-xs text-[var(--rf-muted)]">
                  {fmtTime(curTime)} / {fmtTime(duration)}
                </span>
                <span className="text-[11px] text-[var(--rf-dim)]">
                  Heuristic score: {activeReel.bundle?.ranking?.score?.toFixed(2) ?? "—"} (not
                  virality)
                </span>
              </div>
            </div>
          ) : (
            <p className="text-sm text-[var(--rf-muted)]">Video artifact unavailable.</p>
          )}
        </main>

        {/* Right inspector */}
        <aside className="flex min-h-0 flex-col border-l border-[var(--rf-border)] bg-[var(--rf-surface)]">
          <div className="grid grid-cols-4 border-b border-[var(--rf-border)] text-xs font-medium">
            {(["captions", "creative", "qa", "feedback"] as TabId[]).map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className={`py-2.5 transition-colors cursor-pointer ${
                  tab === t
                    ? "border-b-2 border-[var(--rf-accent)] text-[var(--rf-text)]"
                    : "text-[var(--rf-muted)] hover:text-[var(--rf-text)]"
                }`}
              >
                {t === "qa" ? "QA" : t.charAt(0).toUpperCase() + t.slice(1)}
              </button>
            ))}
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto p-4 text-xs space-y-4">
            {tab === "captions" && draft && (
              <>
                <div>
                  <div className="mb-2 font-semibold">Caption Preset (8 shipped styles)</div>
                  <div className="grid grid-cols-1 gap-1.5">
                    {CAPTION_PRESETS.map((p) => (
                      <button
                        key={p.id}
                        onClick={() => applyEdit({ ...draft, caption_preset: p.id })}
                        className={`rounded-lg border px-3 py-2 text-left transition-colors cursor-pointer ${
                          draft.caption_preset === p.id
                            ? "border-[var(--rf-accent)] bg-[var(--rf-accent-soft)]"
                            : "border-[var(--rf-border)] bg-[var(--rf-elevated)] hover:bg-[var(--rf-hover)]"
                        }`}
                      >
                        <div className="font-medium">{p.label}</div>
                        <div className="text-[11px] text-[var(--rf-muted)]">{p.desc}</div>
                      </button>
                    ))}
                  </div>
                </div>
                <label className="flex items-center justify-between rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] p-2.5">
                  <span>Reduced Motion (accessibility)</span>
                  <input
                    type="checkbox"
                    checked={draft.reduced_motion}
                    onChange={(e) => applyEdit({ ...draft, reduced_motion: e.target.checked })}
                  />
                </label>
              </>
            )}

            {tab === "creative" && draft && (
              <>
                <div>
                  <label className="mb-1 block text-[var(--rf-muted)]">Adaptive Layout</label>
                  <select
                    value={draft.framing}
                    onChange={(e) => applyEdit({ ...draft, framing: e.target.value })}
                    className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2.5 py-2"
                  >
                    {LAYOUT_OPTIONS.map((l) => (
                      <option key={l} value={l}>{l}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-[var(--rf-muted)]">Editing Intensity</label>
                  <select
                    value={draft.editing_intensity}
                    onChange={(e) => applyEdit({ ...draft, editing_intensity: e.target.value })}
                    className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2.5 py-2"
                  >
                    <option value="minimal">minimal</option>
                    <option value="balanced">balanced</option>
                    <option value="dynamic">dynamic</option>
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="mb-1 block text-[var(--rf-muted)]">Target LUFS</label>
                    <input
                      type="number"
                      step={0.5}
                      min={-30}
                      max={-9}
                      value={draft.audio.target_lufs}
                      onChange={(e) =>
                        applyEdit({
                          ...draft,
                          audio: { ...draft.audio, target_lufs: Number(e.target.value) },
                        })
                      }
                      className="tnum w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2.5 py-1.5"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[var(--rf-muted)]">True Peak (dBTP)</label>
                    <input
                      type="number"
                      step={0.2}
                      min={-6}
                      max={-0.5}
                      value={draft.audio.true_peak_dbtp}
                      onChange={(e) =>
                        applyEdit({
                          ...draft,
                          audio: { ...draft.audio, true_peak_dbtp: Number(e.target.value) },
                        })
                      }
                      className="tnum w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2.5 py-1.5"
                    />
                  </div>
                </div>
                <div className="flex gap-3">
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={draft.audio.compress}
                      onChange={(e) =>
                        applyEdit({
                          ...draft,
                          audio: { ...draft.audio, compress: e.target.checked },
                        })
                      }
                    />
                    Compress
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={draft.audio.denoise}
                      onChange={(e) =>
                        applyEdit({
                          ...draft,
                          audio: { ...draft.audio, denoise: e.target.checked },
                        })
                      }
                    />
                    Denoise
                  </label>
                </div>
                <div>
                  <div className="mb-1 font-semibold">Transitions</div>
                  <div className="grid grid-cols-2 gap-2">
                    <select
                      value={draft.transition_in.kind}
                      onChange={(e) =>
                        applyEdit({
                          ...draft,
                          transition_in: { ...draft.transition_in, kind: e.target.value },
                        })
                      }
                      className="rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2 py-1.5"
                    >
                      <option value="hard_cut">in: hard_cut</option>
                      <option value="fade_black">in: fade_black</option>
                    </select>
                    <select
                      value={draft.transition_out.kind}
                      onChange={(e) =>
                        applyEdit({
                          ...draft,
                          transition_out: { ...draft.transition_out, kind: e.target.value },
                        })
                      }
                      className="rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2 py-1.5"
                    >
                      <option value="hard_cut">out: hard_cut</option>
                      <option value="fade_black">out: fade_black</option>
                    </select>
                  </div>
                </div>
                <div>
                  <div className="mb-1 font-semibold">Effects ({draft.effects.length})</div>
                  {draft.effects.length === 0 ? (
                    <p className="text-[var(--rf-muted)]">No effects applied.</p>
                  ) : (
                    <div className="space-y-1">
                      {draft.effects.map((ef, i) => (
                        <div
                          key={i}
                          className="flex items-center justify-between rounded bg-[var(--rf-elevated)] px-2 py-1.5"
                        >
                          <span className="tnum">
                            {ef.kind} · {fmtTime(ef.start_us / 1e6)}–{fmtTime(ef.end_us / 1e6)}
                          </span>
                          <button
                            onClick={() =>
                              applyEdit({
                                ...draft,
                                effects: draft.effects.filter((_, idx) => idx !== i),
                              })
                            }
                            aria-label={`Remove ${ef.kind}`}
                            className="text-red-400 hover:text-red-300 cursor-pointer"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </>
            )}

            {tab === "qa" && (
              <>
                {!qrep ? (
                  <p className="text-[var(--rf-muted)]">No QA report available for this reel.</p>
                ) : (
                  <>
                    <div className="flex items-center justify-between">
                      <Badge tone={classificationTone(qrep.classification)}>
                        {qrep.classification}
                      </Badge>
                      <span className="tnum text-[var(--rf-muted)]">
                        Coverage: {Math.round(qrep.evidence_coverage * 100)}%
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      {Object.entries(qrep.category_scores).map(([k, v]) => (
                        <div
                          key={k}
                          className="rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] p-2"
                        >
                          <div className="capitalize text-[var(--rf-muted)]">{k}</div>
                          <div className="tnum text-sm font-semibold">{v ?? "n/a"}</div>
                        </div>
                      ))}
                    </div>
                    <div>
                      <div className="mb-1.5 font-semibold">Findings ({qrep.findings.length})</div>
                      {qrep.findings.length === 0 ? (
                        <p className="flex items-center gap-1.5 text-emerald-400">
                          <CheckCircle2 className="h-3.5 w-3.5" /> No defects reported
                        </p>
                      ) : (
                        <div className="space-y-1.5">
                          {qrep.findings.map((f, i) => (
                            <div
                              key={i}
                              className="rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] p-2"
                            >
                              <div className="flex items-center justify-between">
                                <span className="font-mono text-[11px]">{f.check_id}</span>
                                <Badge tone={f.severity === "critical" || f.severity === "error" ? "err" : "warn"}>
                                  {f.severity}
                                </Badge>
                              </div>
                              <p className="mt-1 text-[var(--rf-muted)]">{f.message}</p>
                              {f.timestamps_s && f.timestamps_s.length > 0 && (
                                <button
                                  className="tnum mt-1 text-[var(--rf-accent-hover)] underline cursor-pointer"
                                  onClick={() => seek(f.timestamps_s![0])}
                                >
                                  Jump to {fmtTime(f.timestamps_s[0])}
                                </button>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                    {activeReel?.bundle?.ranking?.reasons && (
                      <div>
                        <div className="mb-1 font-semibold">Ranking Reasons (Heuristic)</div>
                        <div className="flex flex-wrap gap-1">
                          {activeReel.bundle.ranking.reasons.map((rs, i) => (
                            <Badge key={i}>{rs}</Badge>
                          ))}
                        </div>
                      </div>
                    )}
                  </>
                )}
              </>
            )}

            {tab === "feedback" && (
              <div className="space-y-3">
                <p className="text-[var(--rf-muted)]">
                  Record genuine human review locally in <code>feedback.sqlite</code>. No ratings
                  are fabricated.
                </p>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant={fbDecision === "accept" ? "primary" : "secondary"}
                    className="flex-1"
                    onClick={() => setFbDecision("accept")}
                  >
                    Accept
                  </Button>
                  <Button
                    size="sm"
                    variant={fbDecision === "reject" ? "danger" : "secondary"}
                    className="flex-1"
                    onClick={() => setFbDecision("reject")}
                  >
                    Reject
                  </Button>
                </div>
                {[
                  ["Hook", fbHook, setFbHook],
                  ["Completeness", fbComp, setFbComp],
                  ["Framing", fbFrame, setFbFrame],
                  ["Captions", fbCap, setFbCap],
                ].map(([label, val, setter]) => (
                  <label key={String(label)} className="flex items-center justify-between gap-2">
                    <span>{label as string}</span>
                    <input
                      type="range"
                      min={1}
                      max={5}
                      value={val as number}
                      onChange={(e) => (setter as (n: number) => void)(Number(e.target.value))}
                    />
                    <span className="tnum w-4 text-right">{val as number}</span>
                  </label>
                ))}
                {fbDecision === "reject" && (
                  <input
                    value={fbReason}
                    onChange={(e) => setFbReason(e.target.value)}
                    placeholder="Rejection reason"
                    className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2.5 py-1.5"
                  />
                )}
                <textarea
                  rows={2}
                  value={fbNotes}
                  onChange={(e) => setFbNotes(e.target.value)}
                  placeholder="Optional editorial notes..."
                  className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2.5 py-1.5"
                />
                <Button
                  size="sm"
                  variant="primary"
                  className="w-full"
                  onClick={() => fbMut.mutate()}
                  disabled={fbMut.isPending}
                >
                  Save Human Review
                </Button>
              </div>
            )}
          </div>
        </aside>
      </div>

      {/* Bottom Multitrack Timeline */}
      <footer className="h-52 shrink-0 border-t border-[var(--rf-border)] bg-[var(--rf-surface)] px-4 py-2 overflow-auto">
        <div className="mb-1.5 flex items-center justify-between text-xs">
          <span className="font-semibold">Timeline Tracks (scrubbable · Creative Timeline v2)</span>
          <div className="flex items-center gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => setZoom((z) => Math.max(1, z - 0.5))}>
              <ZoomOut className="h-3.5 w-3.5" />
            </Button>
            <span className="tnum text-[var(--rf-muted)]">{zoom.toFixed(1)}×</span>
            <Button size="sm" variant="ghost" onClick={() => setZoom((z) => Math.min(4, z + 0.5))}>
              <ZoomIn className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
        <div className="space-y-1" style={{ width: `${Math.max(100, zoom * 100)}%` }}>
          {[
            { label: "Video", color: "bg-[var(--rf-accent)]/35 border-[var(--rf-accent)]/60", items: [{ s: 0, e: clipDurS, t: draft?.framing ?? "fit" }] },
            { label: "Captions", color: "bg-sky-500/25 border-sky-500/50", items: [{ s: 0, e: clipDurS, t: draft?.caption_preset ?? "clean_minimal" }] },
            {
              label: "Graphics",
              color: "bg-emerald-500/25 border-emerald-500/50",
              items: (draft?.text_layers ?? []).map((x) => ({ s: x.start_us / 1e6, e: x.end_us / 1e6, t: x.text })),
            },
            {
              label: "Effects",
              color: "bg-amber-500/25 border-amber-500/50",
              items: (draft?.effects ?? []).map((x) => ({ s: x.start_us / 1e6, e: x.end_us / 1e6, t: x.kind })),
            },
            { label: "Audio", color: "bg-violet-500/20 border-violet-500/40", items: [{ s: 0, e: clipDurS, t: `${draft?.audio.target_lufs ?? -14} LUFS` }] },
          ].map((track) => (
            <div key={track.label} className="grid grid-cols-[72px_1fr] items-center gap-2 text-[11px]">
              <span className="text-[var(--rf-muted)]">{track.label}</span>
              <div
                onClick={(e) => {
                  const rect = e.currentTarget.getBoundingClientRect();
                  const frac = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
                  seek(frac * clipDurS);
                }}
                className="relative h-6 cursor-pointer rounded bg-[var(--rf-elevated)]"
              >
                {track.items.map((it, i) => (
                  <div
                    key={i}
                    style={{
                      left: `${(it.s / clipDurS) * 100}%`,
                      width: `${Math.max(4, ((it.e - it.s) / clipDurS) * 100)}%`,
                    }}
                    className={`absolute top-0.5 bottom-0.5 truncate rounded border px-1.5 leading-5 ${track.color}`}
                  >
                    {it.t}
                  </div>
                ))}
                {/* Playhead */}
                <div
                  style={{ left: `${Math.min(100, (curTime / clipDurS) * 100)}%` }}
                  className="pointer-events-none absolute top-0 bottom-0 w-0.5 bg-white"
                />
              </div>
            </div>
          ))}
        </div>
      </footer>
    </div>
  );
}
