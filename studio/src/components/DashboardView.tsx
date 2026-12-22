import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Film, FolderPlus, Trash2, Upload } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { useStudioStore } from "../store/studioStore";
import { Badge, Button, Panel, fmtBytes, fmtTime } from "./ui";

export function DashboardView() {
  const qc = useQueryClient();
  const { setPage, selectProject, selectJob } = useStudioStore();
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [confirmDel, setConfirmDel] = useState<string | null>(null);

  const projects = useQuery({ queryKey: ["projects"], queryFn: api.listProjects });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.listJobs });

  const createMut = useMutation({
    mutationFn: () => api.createProject(name.trim(), desc.trim()),
    onSuccess: (p) => {
      setName("");
      setDesc("");
      selectProject(p.id);
      qc.invalidateQueries({ queryKey: ["projects"] });
    },
  });

  const delMut = useMutation({
    mutationFn: (id: string) => api.deleteProject(id),
    onSuccess: () => {
      setConfirmDel(null);
      qc.invalidateQueries({ queryKey: ["projects"] });
    },
  });

  const totalReels = (jobs.data ?? []).reduce((a, j) => a + (j.reel_count ?? 0), 0);
  const completedJobs = (jobs.data ?? []).filter((j) => j.state === "completed").length;

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Studio Dashboard</h1>
          <p className="mt-1 text-sm text-[var(--rf-muted)]">
            Local-first vertical video editing powered by the ReelForge engine.
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="primary" onClick={() => setPage("import")}>
            <Upload className="h-4 w-4" /> Import & Generate
          </Button>
          <Button onClick={() => setPage("workspace")}>
            <Film className="h-4 w-4" /> Open Workspace
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Panel>
          <div className="text-xs font-medium text-[var(--rf-muted)]">Projects</div>
          <div className="tnum mt-1 text-2xl font-semibold">{projects.data?.length ?? 0}</div>
        </Panel>
        <Panel>
          <div className="text-xs font-medium text-[var(--rf-muted)]">Completed Jobs</div>
          <div className="tnum mt-1 text-2xl font-semibold">{completedJobs}</div>
        </Panel>
        <Panel>
          <div className="text-xs font-medium text-[var(--rf-muted)]">Generated Reels</div>
          <div className="tnum mt-1 text-2xl font-semibold">{totalReels}</div>
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Panel title="New Project">
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (name.trim()) createMut.mutate();
            }}
          >
            <div>
              <label className="mb-1 block text-xs text-[var(--rf-muted)]" htmlFor="proj-name">
                Project Name
              </label>
              <input
                id="proj-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Founder Podcast Ep 12"
                className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
                required
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-[var(--rf-muted)]" htmlFor="proj-desc">
                Notes (optional)
              </label>
              <textarea
                id="proj-desc"
                rows={2}
                value={desc}
                onChange={(e) => setDesc(e.target.value)}
                placeholder="Source license, target audience..."
                className="w-full rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-3 py-2 text-sm"
              />
            </div>
            {createMut.error && (
              <p className="text-xs text-red-400">{String(createMut.error.message)}</p>
            )}
            <Button type="submit" variant="primary" className="w-full" disabled={createMut.isPending}>
              <FolderPlus className="h-4 w-4" /> Create Project
            </Button>
          </form>
        </Panel>

        <Panel title="Recent Projects" className="lg:col-span-2">
          {projects.isLoading ? (
            <p className="text-sm text-[var(--rf-muted)]">Loading projects...</p>
          ) : !projects.data?.length ? (
            <div className="rounded-lg border border-dashed border-[var(--rf-border)] p-6 text-center">
              <p className="text-sm text-[var(--rf-muted)]">
                No projects yet. Create one to import a local video and generate vertical reels.
              </p>
            </div>
          ) : (
            <div className="divide-y divide-[var(--rf-border)]">
              {projects.data.map((p) => (
                <div key={p.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-medium">{p.name}</span>
                      {p.latest_job_state && (
                        <Badge tone={p.latest_job_state === "completed" ? "ok" : "accent"}>
                          {p.latest_job_state}
                        </Badge>
                      )}
                    </div>
                    <p className="tnum mt-0.5 text-xs text-[var(--rf-muted)]">
                      {p.source
                        ? `${p.source.original_name} · ${p.source.width}×${p.source.height} · ${fmtTime(p.source.duration_s)} · ${fmtBytes(p.source.size_bytes)}`
                        : "No source imported"}
                      {` · ${p.reel_count ?? 0} reels`}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      onClick={() => {
                        selectProject(p.id);
                        if (p.job_ids[0]) {
                          selectJob(p.job_ids[0], 1);
                          setPage("workspace");
                        } else {
                          setPage("import");
                        }
                      }}
                    >
                      Open <ArrowRight className="h-3.5 w-3.5" />
                    </Button>
                    {confirmDel === p.id ? (
                      <Button
                        size="sm"
                        variant="danger"
                        onClick={() => delMut.mutate(p.id)}
                        disabled={delMut.isPending}
                      >
                        Confirm Delete
                      </Button>
                    ) : (
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Delete ${p.name}`}
                        onClick={() => setConfirmDel(p.id)}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}
