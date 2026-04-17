import { Camera as CameraIcon, Film } from "lucide-react";

import { Badge } from "../ui";

import styles from "./HistoryExportPanel.module.css";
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

type TileMeta = {
  icon: React.ReactNode;
  title: string;
  kind: HistoryExportKind;
  description: string;
};

const TILES: TileMeta[] = [
  {
    icon: <CameraIcon size={22} strokeWidth={1.6} />,
    title: "截图",
    kind: "snapshot",
    description: "当前时间点",
  },
  {
    icon: <Film size={22} strokeWidth={1.6} />,
    title: "视频片段",
    kind: "clip",
    description: "当前时间范围",
  },
];

function getBusyHint(state: HistoryExportPanelState): string | null {
  if (!state.isBusy) return null;
  return state.message ?? "准备中…";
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
    <section
      data-testid="history-export-panel"
      className={styles.root}
    >
      <div className={styles.cameraRow}>
        <span className={styles.cameraLabel}>导出自</span>
        <span className={styles.cameraName} title={primaryCameraName}>
          {primaryCameraName}
        </span>
        <span className={styles.cameraId}>#{primaryCameraId}</span>
      </div>

      <div className={styles.tiles}>
        {TILES.map((tile) => {
          const available = tile.kind === "snapshot"
            ? exportCapabilities.snapshot
            : exportCapabilities.clip;
          const state = exportStates[tile.kind];
          const disabled = controlsDisabled || !available || state.isBusy;
          const busyHint = getBusyHint(state);
          const resultMessage =
            !state.isBusy && state.message !== null ? state.message : null;

          return (
            <button
              key={tile.kind}
              type="button"
              className={[
                styles.tile,
                state.tone === "error" ? styles.tileErr : "",
              ]
                .filter(Boolean)
                .join(" ")}
              disabled={disabled}
              onClick={() => onExport(tile.kind)}
            >
              <span className={styles.tileIcon} aria-hidden>
                {tile.icon}
              </span>
              <span className={styles.tileTitle}>{tile.title}</span>
              <span className={styles.tileDesc}>{tile.description}</span>
              <Badge
                tone={available ? "success" : "neutral"}
                variant="soft"
              >
                {available ? "可用" : "不可用"}
              </Badge>
              {busyHint !== null ? (
                <span
                  className={styles.busyLine}
                  aria-live="polite"
                >
                  {busyHint}
                </span>
              ) : resultMessage !== null ? (
                <span
                  className={[
                    styles.busyLine,
                    state.tone === "error"
                      ? styles.busyErr
                      : state.tone === "success"
                        ? styles.busyOk
                        : "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  aria-live="polite"
                >
                  {resultMessage}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
    </section>
  );
}
