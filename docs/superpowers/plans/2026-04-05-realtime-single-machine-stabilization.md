# Realtime Single-Machine Stabilization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep the realtime dashboard responsive on a single machine by limiting simultaneous HLS playback and overlay refreshes to the primary channel plus a bounded first row of secondary previews.

**Architecture:** Keep the backend unchanged for this pass. Move the load-shedding into the realtime page by computing a small live camera set from the current focus and viewport width, then use that set to gate both `refreshRealtimeOverlay()` and `HlsVideo` source attachment. Non-live tiles still render metadata and can be promoted, but they do not keep active media pipelines.

**Tech Stack:** React 18, TypeScript, Vitest, Testing Library, hls.js

---

### Task 1: Lock the desired bounded-load behavior in frontend tests

**Files:**
- Modify: `apps/web/src/pages/RealtimePage.test.tsx`
- Test: `apps/web/src/pages/RealtimePage.test.tsx`

- [ ] **Step 1: Write the failing tests**

```tsx
test("limits initial overlay refreshes to the primary channel and first visible secondary row", async () => {
  const { overlayRequestWindows } = installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  await waitFor(() => {
    expect(overlayRequestWindows).toHaveLength(6);
  });

  expect(overlayRequestWindows.map((request) => request.cameraId)).toEqual([
    101, 102, 103, 104, 105, 106,
  ]);
});

test("keeps off-row secondary tiles mounted but in standby mode", async () => {
  installFetchStub();

  render(<RealtimePage accessToken="operator-token" />);

  await screen.findByRole("heading", { level: 2, name: "Control Tower Dashboard" });

  expect(screen.getByLabelText("Secondary channel video Channel 02")).toHaveAttribute(
    "data-enabled",
    "true",
  );
  expect(screen.getByLabelText("Secondary channel video Channel 07")).toHaveAttribute(
    "data-enabled",
    "false",
  );
});
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `npm --prefix apps/web test -- RealtimePage.test.tsx`
Expected: FAIL because the page currently refreshes overlay for all cameras and never disables secondary HLS tiles.

- [ ] **Step 3: Implement the minimal production code**

```tsx
const SECONDARY_LIVE_TILE_LIMIT_DESKTOP = 5;
const SECONDARY_LIVE_TILE_LIMIT_TABLET = 3;
const SECONDARY_LIVE_TILE_LIMIT_MOBILE = 1;

function getSecondaryLiveTileLimit(viewportWidth: number) {
  if (viewportWidth <= 640) return SECONDARY_LIVE_TILE_LIMIT_MOBILE;
  if (viewportWidth <= 900) return SECONDARY_LIVE_TILE_LIMIT_TABLET;
  return SECONDARY_LIVE_TILE_LIMIT_DESKTOP;
}
```

```tsx
const liveSecondaryCameraIds = new Set(
  secondaryChannels
    .slice(0, getSecondaryLiveTileLimit(viewportWidth))
    .map((channel) => channel.camera_id),
);
const liveCameraIds = new Set([
  ...(activeCameraId === null ? [] : [activeCameraId]),
  ...liveSecondaryCameraIds,
]);
```

```tsx
if (message.type === "overlay.updated") {
  overlayWindowEndMsByCameraRef.current[message.camera_id] = advanceOverlayWindowEndMs(
    overlayWindowEndMsByCameraRef.current[message.camera_id] ?? null,
    getLatestOverlayFrameTimestampMs(overlaysByCameraIdRef.current[message.camera_id] ?? null),
    Date.now(),
  );

  if (liveCameraIdsRef.current.has(message.camera_id)) {
    refreshOverlayForCamera(message.camera_id);
  }

  return;
}
```

```tsx
<HlsVideo
  enabled={isSecondaryTileLive}
  media={findMedia(dashboard?.media ?? [], channel.camera_id, "tile")}
  ...
/>
```

```tsx
const src = enabled && mediaStatus === "ready" ? playlistUrl : null;
if (!src) {
  video.pause();
  video.removeAttribute("src");
  video.load();
  handlePlaybackReset();
  return;
}
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `npm --prefix apps/web test -- RealtimePage.test.tsx`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/pages/RealtimePage.tsx apps/web/src/pages/RealtimePage.test.tsx apps/web/src/realtime/HlsVideo.tsx docs/superpowers/plans/2026-04-05-realtime-single-machine-stabilization.md
git commit -m "fix: stabilize realtime dashboard load on single machine"
```
