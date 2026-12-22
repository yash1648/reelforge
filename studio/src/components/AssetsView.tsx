import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, Trash2, Upload } from "lucide-react";
import { useState } from "react";
import { api, mediaUrl } from "../lib/api";
import { Badge, Button, Panel, fmtBytes } from "./ui";

export function AssetsView() {
  const qc = useQueryClient();
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("image");
  const [license, setLicense] = useState("CC0");
  const [provenance, setProvenance] = useState("user-provided");
  const [tags, setTags] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const assets = useQuery({ queryKey: ["assets", query], queryFn: () => api.listAssets(query) });

  const uploadMut = useMutation({
    mutationFn: () => {
      if (!file) throw new Error("Choose an asset file first");
      const fd = new FormData();
      fd.append("file", file);
      fd.append("kind", kind);
      fd.append("license", license);
      fd.append("provenance", provenance);
      fd.append("tags", tags);
      return api.uploadAsset(fd);
    },
    onSuccess: () => {
      setFile(null);
      setTags("");
      setErr(null);
      qc.invalidateQueries({ queryKey: ["assets"] });
    },
    onError: (e: Error) => setErr(e.message),
  });

  const delMut = useMutation({
    mutationFn: (id: string) => api.deleteAsset(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["assets"] }),
  });

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Asset Library</h1>
          <p className="mt-1 text-sm text-[var(--rf-muted)]">
            Local B-roll, images, licensed music, and SFX with SHA-256 provenance tracking.
          </p>
        </div>
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-[var(--rf-muted)]" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search tags or filename..."
            className="rounded-lg border border-[var(--rf-border)] bg-[var(--rf-surface)] py-2 pl-8 pr-3 text-sm"
          />
        </div>
      </div>

      <Panel title="Register Local Asset">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-6">
          <input
            type="file"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="text-xs md:col-span-2"
          />
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value)}
            className="rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2 py-1.5 text-xs"
          >
            <option value="image">image</option>
            <option value="video">video</option>
            <option value="music">music</option>
            <option value="sfx">sfx</option>
          </select>
          <input
            value={license}
            onChange={(e) => setLicense(e.target.value)}
            placeholder="License (required)"
            className="rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2 py-1.5 text-xs"
          />
          <input
            value={tags}
            onChange={(e) => setTags(e.target.value)}
            placeholder="tags (comma sep)"
            className="rounded-lg border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2 py-1.5 text-xs"
          />
          <Button
            size="sm"
            variant="primary"
            onClick={() => uploadMut.mutate()}
            disabled={!file || !license.trim() || uploadMut.isPending}
          >
            <Upload className="h-3.5 w-3.5" /> Register
          </Button>
        </div>
        <div className="mt-2 flex items-center gap-3 text-xs text-[var(--rf-muted)]">
          <input
            value={provenance}
            onChange={(e) => setProvenance(e.target.value)}
            placeholder="Provenance note"
            className="rounded border border-[var(--rf-border)] bg-[var(--rf-elevated)] px-2 py-1 text-xs"
          />
          {err && <span className="text-red-400">{err}</span>}
        </div>
      </Panel>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {(assets.data ?? []).map((a) => (
          <Panel key={a.asset_id}>
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="truncate font-medium">{a.filename}</div>
                <div className="mt-1 flex flex-wrap gap-1">
                  <Badge tone="accent">{a.kind}</Badge>
                  <Badge>{a.license}</Badge>
                </div>
              </div>
              <Button
                size="sm"
                variant="ghost"
                aria-label={`Delete ${a.filename}`}
                onClick={() => delMut.mutate(a.asset_id)}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </div>
            {a.kind === "image" && (
              <img
                src={mediaUrl(`/api/v1/assets/${a.asset_id}/file`)}
                alt={a.filename}
                className="mt-3 h-28 w-full rounded-lg border border-[var(--rf-border)] object-cover"
              />
            )}
            <p className="tnum mt-2 text-xs text-[var(--rf-muted)]">
              {fmtBytes(a.size_bytes)} · sha256:{a.sha256.slice(0, 10)}
            </p>
          </Panel>
        ))}
      </div>
    </div>
  );
}
