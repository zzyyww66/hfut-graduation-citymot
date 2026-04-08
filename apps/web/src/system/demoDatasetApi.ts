import { apiRequest } from "../lib/api";

export type DemoDatasetChannelDiagnostics = {
  camera_slug: string;
  video_path: string;
  result_path: string;
  result_source_kind: "replay_dataset";
  result_jsonl_exists: boolean;
  video_probe: {
    fps: number;
    frame_count: number;
    duration_seconds: number;
    width: number;
    height: number;
  } | null;
};

export type DemoDatasetDiagnostics = {
  dataset_slug: string;
  manifest_path: string;
  channel_count: number;
  channels_by_camera_slug: Record<string, DemoDatasetChannelDiagnostics>;
};

export function getDemoDatasetDiagnostics(accessToken: string) {
  return apiRequest<DemoDatasetDiagnostics>("/system/runtime/demo-dataset", {
    accessToken,
  });
}

export function findDemoDatasetChannel(
  diagnostics: DemoDatasetDiagnostics | null,
  cameraSlug: string | null | undefined,
) {
  if (diagnostics === null || cameraSlug === null || cameraSlug === undefined) {
    return null;
  }

  return diagnostics.channels_by_camera_slug[cameraSlug] ?? null;
}
