"""Seed 14 demo cameras and start all stream sessions.

Usage:
    uv run python -m scripts.demo.seed_demo
"""

import json
import sys
import time

import requests

API_BASE = "http://127.0.0.1:8000/api/v1"
ADMIN_EMAIL = "admin@citymot.io"
ADMIN_PASSWORD = "change-me-now"

CAMERA_COUNT = 14


def login() -> str:
    resp = requests.post(
        f"{API_BASE}/auth/login",
        json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD},
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def seed_edge_node(token: str) -> int:
    resp = requests.get(f"{API_BASE}/devices/edge-nodes", headers=headers(token))
    resp.raise_for_status()
    for node in resp.json():
        if node["slug"] == "demo-edge":
            print(f"  Edge node 'demo-edge' already exists (id={node['id']})")
            return node["id"]

    resp = requests.post(
        f"{API_BASE}/devices/edge-nodes",
        headers=headers(token),
        json={
            "slug": "demo-edge",
            "name": "Demo Edge Node",
            "node_type": "simulated_edge",
            "description": "Simulated edge node for 14-camera demo",
        },
    )
    resp.raise_for_status()
    node_id = resp.json()["id"]
    print(f"  Created edge node 'demo-edge' (id={node_id})")
    return node_id


def seed_cameras(token: str, edge_node_id: int) -> list[int]:
    resp = requests.get(f"{API_BASE}/devices/cameras", headers=headers(token))
    resp.raise_for_status()
    existing = {cam["slug"]: cam["id"] for cam in resp.json()}

    camera_ids = []
    for i in range(1, CAMERA_COUNT + 1):
        slug = f"demo-{i:02d}"
        if slug in existing:
            print(f"  Camera '{slug}' already exists (id={existing[slug]})")
            camera_ids.append(existing[slug])
            continue

        resp = requests.post(
            f"{API_BASE}/devices/cameras",
            headers=headers(token),
            json={
                "slug": slug,
                "name": f"Demo Camera {i:02d}",
                "edge_node_id": edge_node_id,
                "source_type": "simulated_edge",
                "source_uri": slug,
            },
        )
        resp.raise_for_status()
        cam_id = resp.json()["id"]
        print(f"  Created camera '{slug}' (id={cam_id})")
        camera_ids.append(cam_id)

    return camera_ids


def start_cameras(token: str, camera_ids: list[int]) -> None:
    for cam_id in camera_ids:
        try:
            resp = requests.post(
                f"{API_BASE}/devices/cameras/{cam_id}/start",
                headers=headers(token),
            )
            resp.raise_for_status()
            session = resp.json()
            print(f"  Started camera {cam_id} -> session {session['id']} (status={session['status']})")
        except requests.HTTPError as e:
            print(f"  Failed to start camera {cam_id}: {e.response.status_code} {e.response.text}")
        time.sleep(0.2)


def main():
    print("Logging in...")
    token = login()
    print("OK")

    print("\nSeeding edge node...")
    edge_node_id = seed_edge_node(token)

    print("\nSeeding cameras...")
    camera_ids = seed_cameras(token, edge_node_id)

    print(f"\nStarting {len(camera_ids)} cameras...")
    start_cameras(token, camera_ids)

    print("\nDone! Checking dashboard...")
    time.sleep(2)
    resp = requests.get(f"{API_BASE}/realtime/dashboard", headers=headers(token))
    resp.raise_for_status()
    dashboard = resp.json()
    print(f"  Channels: {len(dashboard['channels'])}")
    for ch in dashboard["channels"]:
        print(f"    {ch['camera_slug']}: stream={ch['stream_status']} overlay={ch['overlay_status']} analysis={ch['analysis_state']}")
    print(f"  Media descriptors: {len(dashboard['media'])}")
    for m in dashboard["media"]:
        print(f"    camera {m['camera_id']}: {m['profile']} status={m['status']}")


if __name__ == "__main__":
    main()
