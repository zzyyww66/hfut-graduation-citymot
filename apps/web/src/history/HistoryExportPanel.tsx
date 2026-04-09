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
    return `${kind === "snapshot" ? "快照" : "片段"}导出在此工作区不可用。`;
  }

  return kind === "snapshot"
    ? "在共享锚点处生成静态图像。"
    : "为当前历史窗口生成视频片段。";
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
        <div>
          <p className="page__eyebrow">证据导出</p>
          <h3 className="history-detail__title">快照与片段导出</h3>
        </div>
      </div>

      <div className="history-detail__notes">
        <p className="history-detail__notes-label">默认导出目标</p>
        <p className="history-detail__note">
          {primaryCameraName}（摄像头 {primaryCameraId}）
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
          导出快照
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
          导出片段
        </button>
        <p aria-live="polite" className={getStatusClassName(exportStates.clip.tone)}>
          {getExportHelperText("clip", exportCapabilities.clip, exportStates.clip)}
        </p>
      </div>
    </section>
  );
}
