import type {
  HistoryExportCapabilities,
  HistoryExportKind,
} from "./types";

type HistoryExportPanelState = {
  isBusy: boolean;
  message: string | null;
  tone: "neutral" | "success" | "error";
};

type HistoryExportPanelProps = {
  controlsDisabled?: boolean;
  exportCapabilities: HistoryExportCapabilities;
  exportStates: Record<HistoryExportKind, HistoryExportPanelState>;
  primaryCameraId: number;
  primaryCameraName: string;
  onExport: (kind: HistoryExportKind) => void;
};

function getExportHelperText(
  kind: HistoryExportKind,
  capabilityEnabled: boolean,
  state: HistoryExportPanelState,
) {
  if (state.message !== null) {
    return state.message;
  }

  if (!capabilityEnabled) {
    return "当前无可导出的数据。";
  }

  return kind === "snapshot"
    ? "导出当前时间点的截图。"
    : "导出当前时间范围的视频。";
}

function getStatusClassName(tone: HistoryExportPanelState["tone"]) {
  if (tone === "error") {
    return "history-detail__note";
  }

  return tone === "success" ? "history-detail__chip" : "history-detail__note";
}

export function HistoryExportPanel({
  controlsDisabled = false,
  exportCapabilities,
  exportStates,
  primaryCameraId,
  primaryCameraName,
  onExport,
}: HistoryExportPanelProps) {
  return (
    <section className="history-detail" data-testid="history-export-panel">
      <div className="history-detail__lead">
        <h3 className="history-detail__title">导出</h3>
      </div>

      <div className="history-detail__notes">
        <p className="history-detail__notes-label">导出摄像头</p>
        <p className="history-detail__note">
          {primaryCameraName}（#{primaryCameraId}）
        </p>
      </div>

      <div className="history-detail__notes">
        <button
          className="session-button"
          disabled={
            controlsDisabled ||
            !exportCapabilities.snapshot ||
            exportStates.snapshot.isBusy
          }
          onClick={() => {
            onExport("snapshot");
          }}
          type="button"
        >
          导出截图
        </button>
        <p
          aria-live="polite"
          className={getStatusClassName(exportStates.snapshot.tone)}
        >
          {getExportHelperText(
            "snapshot",
            exportCapabilities.snapshot,
            exportStates.snapshot,
          )}
        </p>
      </div>

      <div className="history-detail__notes">
        <button
          className="session-button"
          disabled={
            controlsDisabled || !exportCapabilities.clip || exportStates.clip.isBusy
          }
          onClick={() => {
            onExport("clip");
          }}
          type="button"
        >
          导出视频
        </button>
        <p aria-live="polite" className={getStatusClassName(exportStates.clip.tone)}>
          {getExportHelperText("clip", exportCapabilities.clip, exportStates.clip)}
        </p>
      </div>
    </section>
  );
}
