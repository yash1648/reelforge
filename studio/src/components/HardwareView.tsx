import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { Badge, Button, Panel } from "./ui";

export function HardwareView() {
  const [smoke, setSmoke] = useState(false);
  const hw = useQuery({
    queryKey: ["hardware", smoke],
    queryFn: () => api.hardware(smoke),
    staleTime: 15_000,
  });
  const models = useQuery({ queryKey: ["models"], queryFn: api.modelsStatus });
  const data = hw.data;

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Hardware & Model Center</h1>
          <p className="mt-1 text-sm text-[var(--rf-muted)]">
            Vendor-aware DRI probing (skips hanging NVIDIA VA-API) and explicit model states.
          </p>
        </div>
        <Button size="sm" onClick={() => { setSmoke(true); hw.refetch(); }}>
          <RefreshCw className="h-3.5 w-3.5" /> Run Bounded Smoke Tests
        </Button>
      </div>

      {data && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <Panel title="CPU & Memory">
            <div className="text-sm font-medium">{data.cpu_model}</div>
            <div className="tnum mt-2 space-y-1 text-xs text-[var(--rf-muted)]">
              <div>Logical cores: {data.cpu_logical_cores}</div>
              <div>RAM available: {data.ram_available_mib} / {data.ram_total_mib} MiB</div>
              <div>OpenCV: {data.opencv_version}</div>
            </div>
          </Panel>
          <Panel title="NVIDIA GPU">
            <div className="flex items-center justify-between">
              <span className="text-sm font-medium">{data.nvidia_gpu.name}</span>
              <Badge tone={data.nvidia_gpu.available ? "ok" : "muted"}>
                {data.nvidia_gpu.available ? "active" : "absent"}
              </Badge>
            </div>
            <div className="tnum mt-2 space-y-1 text-xs text-[var(--rf-muted)]">
              <div>VRAM: {data.nvidia_gpu.used_mib} / {data.nvidia_gpu.total_mib} MiB used</div>
              <div>Free: {data.nvidia_gpu.free_mib} MiB</div>
              <div>CUDA types: {data.ct2_cuda_compute_types.join(", ") || "none"}</div>
            </div>
          </Panel>
          <Panel title="FFmpeg Acceleration">
            <div className="text-xs text-[var(--rf-muted)]">{data.ffmpeg_version}</div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {Object.entries(data.hw_encoders).map(([k, v]) => (
                <Badge key={k} tone={v ? "ok" : "err"}>{k}: {v ? "ok" : "fail"}</Badge>
              ))}
              {data.vaapi_device && <Badge tone="accent">VAAPI: {data.vaapi_device}</Badge>}
            </div>
            <div className="mt-2 space-y-1 text-[11px] text-[var(--rf-muted)]">
              {data.dri_nodes.map((n) => (
                <div key={n.path} className="tnum">
                  {n.path} — {n.vendor_name} ({n.vendor_id}:{n.device_id})
                </div>
              ))}
            </div>
          </Panel>
        </div>
      )}

      <Panel title="Local Models Registry (no silent downloads)">
        <pre className="max-h-72 overflow-auto rounded-lg bg-[var(--rf-elevated)] p-3 font-mono text-xs text-[var(--rf-muted)]">
          {JSON.stringify(models.data ?? {}, null, 2)}
        </pre>
      </Panel>
    </div>
  );
}
