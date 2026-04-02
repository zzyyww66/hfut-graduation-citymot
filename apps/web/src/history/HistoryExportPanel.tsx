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
    return `${kind === "snapshot" ? "Snapshot" : "Clip"} export unavailable for this workspace.`;
  }

  return kind === "snapshot"
    ? "Create a still image at the shared anchor."
    : "Create a video clip for the active history window.";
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
          <p className="page__eyebrow">Evidence export</p>
          <h3 className="history-detail__title">Snapshot and clip export</h3>
        </div>
      </div>

      <div className="history-detail__notes">
        <p className="history-detail__notes-label">Default export target</p>
        <p className="history-detail__note">
          {primaryCameraName} (camera {primaryCameraId})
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
          Export snapshot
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
          Export clip
        </button>
        <p aria-live="polite" className={getStatusClassName(exportStates.clip.tone)}>
          {getExportHelperText("clip", exportCapabilities.clip, exportStates.clip)}
        </p>
      </div>
    </section>
  );
}
