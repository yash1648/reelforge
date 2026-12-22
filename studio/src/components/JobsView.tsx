import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, RotateCcw, Square } from "lucide-react";
import { useEffect, useState } from "react";
import { api, mediaUrl } from "../lib/api";
import { useStudioStore } from "../store/studioStore";
import { Badge, Button, Panel } from "./ui";

const STAGES = ["ingest", "transcribe", "discover", "render", "complete"];

export function JobsView() {
  const qc = useQueryClient();
  const { selectedJobId, selectJob, setPage } = useStudioStore();
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.listJobs, refetchInterval: (query) => query.state.data?.some((j) => j.state === "running") ? 4000 : false, refetchIntervalInBackground: false });
  const [liveEvents, setLiveEvents] = useState<Array<{ state: string; stage: string; error: string | null }>>([]);

  const runningJob =
    (jobs.data ?? []).find((j) => j.id === selectedJobId) ??
    (jobs.data ?? []).find((j) => j.state === "running") ??
    jobs.data?.[0] ??
    null;

  useEffect(() => {
    if (!runningJob || runningJob.state !== "running") return;
    const es = new EventSource(mediaUrl(`/api/v1/jobs/${runningJob.id}/events`));
    es.addEventListener("status", (ev) => {
      try {
        const data = JSON.parse((ev as MessageEvent).data);
        setLiveEvents((prev) => [data, ...prev].slice(0, 12));
        qc.invalidateQueries({ queryKey: ["jobs"] });
      } catch {
        // ignore parse error
      }
    });
    es.addEventListener("end", () => {
      es.close();
      qc.invalidateQueries({ queryKey: ["jobs"] });
      qc.invalidateQueries({ queryKey: ["projects"] });
    });
    es.onerror = () => es.close();
    return () => es.close();
  }, [runningJob?.id, runningJob?.state, qc]);

  const cancelMut = useMutation({
    mutationFn: (id: string) => api.cancelJob(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs"] }),
  });

  const recoverMut = useMutation({
    mutationFn: (id: string) => api.recoverJob(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs"] }),
  });

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Jobs & Processing</h1>
        <p className="mt-1 text-sm text-[var(--rf-muted)]">
          Real-time SSE stage tracking. No fabricated percentage bars for unmeasurable stages.
        </p>
      </div>

      {runningJob && (
        <Panel
          title={`Selected Job: ${runningJob.id.slice(0, 12)}`}
          actions={
            <>
              <Badge
                tone={
                  runningJob.state === "completed"
                    ? "ok"
                    : runningJob.state === "running"
                      ? "accent"
                      : "err"
                }
              >
                {runningJob.state} · {runningJob.stage}
              </Badge>
              {runningJob.state === "running" && (
                <Button size="sm" variant="danger" onClick={() => cancelMut.mutate(runningJob.id)}>
                  <Square className="h-3 w-3" /> Cancel
                </Button>
              )}
              {runningJob.state === "running" && (
                <Button size="sm" onClick={() => recoverMut.mutate(runningJob.id)}>
                  <RotateCcw className="h-3 w-3" /> Recover
                </Button>
              )}
              {runningJob.state === "completed" && (
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => {
                    selectJob(runningJob.id, 1);
                    setPage("workspace");
                  }}
                >
                  Open Reels <ArrowRight className="h-3.5 w-3.5" />
                </Button>
              )}
            </>
          }
        >
          <div className="flex flex-wrap gap-2">
            {STAGES.map((st) => {
              const normStage = runningJob.stage.startsWith("download")
                ? "ingest"
                : runningJob.stage;
              const curIdx = STAGES.indexOf(normStage);
              const idx = STAGES.indexOf(st);
              const done = runningJob.state === "completed" || (curIdx > idx && curIdx !== -1);
              const active = runningJob.state === "running" && normStage === st;
              return (
                <Badge key={st} tone={done ? "ok" : active ? "accent" : "muted"}>
                  {st}
                </Badge>
              );
            })}
          </div>
          {runningJob.error && (
            <div className="mt-3 space-y-2">
              <p className="text-xs text-red-400">Error: {runningJob.error}</p>
              {runningJob.diagnostics?.diagnostic && (
                <details className="rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] p-2.5 text-xs text-[var(--rf-muted)]">
                  <summary className="cursor-pointer font-medium text-[var(--rf-text)]">
                    Diagnostic details
                  </summary>
                  <pre className="mt-2 overflow-x-auto whitespace-pre-wrap font-mono text-[11px]">
                    {runningJob.diagnostics.diagnostic}
                  </pre>
                </details>
              )}
            </div>
          )}
          {liveEvents.length > 0 && (
            <div className="tnum mt-3 space-y-1 rounded-lg bg-[var(--rf-elevated)] p-3 text-xs text-[var(--rf-muted)]">
              {liveEvents.slice(0, 5).map((e, i) => (
                <div key={i}>
                  {e.state} → {e.stage} {e.error ? `(${e.error})` : ""}
                </div>
              ))}
            </div>
          )}
        </Panel>
      )}

      <Panel title="Job History">
        {!jobs.data?.length ? (
          <p className="text-sm text-[var(--rf-muted)]">No jobs recorded yet.</p>
        ) : (
          <div className="divide-y divide-[var(--rf-border)]">
            {jobs.data.map((j) => (
              <div
                key={j.id}
                onClick={() => selectJob(j.id, 1)}
                className={`flex cursor-pointer flex-wrap items-center justify-between gap-3 rounded-lg px-2 py-3 transition-colors hover:bg-[var(--rf-hover)] ${
                  j.id === runningJob?.id ? "bg-[var(--rf-elevated)]" : ""
                }`}
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className="tnum font-mono text-xs">{j.id.slice(0, 12)}</span>
                    <Badge
                      tone={
                        j.state === "completed"
                          ? "ok"
                          : j.state === "running"
                            ? "accent"
                            : "err"
                      }
                    >
                      {j.state}
                    </Badge>
                    <span className="text-xs text-[var(--rf-muted)]">stage: {j.stage}</span>
                  </div>
                  <p className="tnum mt-0.5 text-xs text-[var(--rf-muted)]">
                    {j.reel_count ?? 0} reel(s) · {new Date(j.created * 1000).toLocaleString()}
                    {j.job_qa_issues?.length ? ` · QA issues: ${j.job_qa_issues.join(", ")}` : ""}
                  </p>
                </div>
                {j.state === "completed" && (
                  <Button
                    size="sm"
                    onClick={(e) => {
                      e.stopPropagation();
                      selectJob(j.id, 1);
                      setPage("workspace");
                    }}
                  >
                    Open Workspace
                  </Button>
                )}
              </div>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}
