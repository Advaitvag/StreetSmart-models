#!/usr/bin/env python3
"""Lightweight local web server for StreetSmart false-positive labeling.

Serves the labeling UI and REST API using only Python's standard library.
Reads fixed assignments from ``fp_labeler/manifest.json`` and persists each
annotator's progress atomically to separate files in
``fp_labeler/annotations/<name>.json`` for conflict-free git syncing.

Usage::

    python fp_labeler/server.py
    python fp_labeler/server.py --host 0.0.0.0 --port 8765
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

LABELER_DIR = Path(__file__).resolve().parent
REPO_ROOT = LABELER_DIR.parent
MANIFEST_PATH = LABELER_DIR / "manifest.json"
ANNOTATIONS_DIR = LABELER_DIR / "annotations"
MEDIA_DIR = LABELER_DIR / "media"
STATIC_DIR = LABELER_DIR / "static"

LOCKS: dict[str, threading.Lock] = {}
LOCKS_GUARD = threading.Lock()


def person_lock(person: str) -> threading.Lock:
    key = person.lower()
    with LOCKS_GUARD:
        if key not in LOCKS:
            LOCKS[key] = threading.Lock()
        return LOCKS[key]


def load_manifest() -> dict[str, Any]:
    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(
            f"Missing {MANIFEST_PATH}. Run `python fp_labeler/build_manifest.py` first."
        )
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def default_person_doc(person: str) -> dict[str, Any]:
    return {
        "annotator": person,
        "version": 1,
        "last_level": 1,
        "last_index_by_level": {"1": 0, "2": 0, "3": 0},
        "updated_at": None,
        "labels": {},
    }


def read_person_doc(person: str) -> dict[str, Any]:
    path = ANNOTATIONS_DIR / f"{person.lower()}.json"
    if not path.exists():
        return default_person_doc(person)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default_person_doc(person)
    base = default_person_doc(person)
    base.update(doc)
    if not isinstance(base.get("labels"), dict):
        base["labels"] = {}
    if not isinstance(base.get("last_index_by_level"), dict):
        base["last_index_by_level"] = {"1": 0, "2": 0, "3": 0}
    return base


def write_person_doc(person: str, doc: dict[str, Any]) -> None:
    ANNOTATIONS_DIR.mkdir(parents=True, exist_ok=True)
    target = ANNOTATIONS_DIR / f"{person.lower()}.json"
    payload = json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{person.lower()}_", suffix=".tmp", dir=str(ANNOTATIONS_DIR)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def compute_level_status(
    items_by_level: dict[int, list[dict[str, Any]]], labels: dict[str, dict[str, Any]]
) -> dict[int, dict[str, Any]]:
    status: dict[int, dict[str, Any]] = {}
    prev_complete = True
    for lv in (1, 2, 3):
        lv_items = items_by_level.get(lv, [])
        total = len(lv_items)
        done = sum(1 for it in lv_items if it["id"] in labels)
        unlocked = prev_complete
        complete = total > 0 and done >= total
        status[lv] = {
            "level": lv,
            "total": total,
            "done": done,
            "remaining": max(0, total - done),
            "pct": round((100.0 * done / total), 1) if total else 100.0,
            "unlocked": unlocked,
            "complete": complete,
        }
        prev_complete = unlocked and complete
    return status


def git_sync_info() -> dict[str, Any]:
    try:
        res = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "status", "--porcelain", "fp_labeler/annotations"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if res.returncode != 0:
            return {"in_git": False, "dirty_files": []}
        lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        return {"in_git": True, "dirty_files": lines}
    except Exception:
        return {"in_git": False, "dirty_files": []}


class AppState:
    def __init__(self, remote_media_url: str | None = None) -> None:
        self.manifest = load_manifest()
        self.remote_media_url = remote_media_url.rstrip("/") if remote_media_url else None
        self.valid_labels = {lbl["id"]: lbl for lbl in self.manifest["labels"]}
        self.annotators: list[str] = list(self.manifest["annotators"])
        self.items_by_id: dict[str, dict[str, Any]] = {
            it["id"]: it for it in self.manifest["items"]
        }
        self.items_by_person_level: dict[str, dict[int, list[dict[str, Any]]]] = {
            p: {1: [], 2: [], 3: []} for p in self.annotators
        }
        for it in self.manifest["items"]:
            self.items_by_person_level[it["annotator"]][it["level"]].append(it)

    def normalize_person(self, name: str | None) -> str | None:
        if not name:
            return None
        low = name.strip().lower()
        for p in self.annotators:
            if p.lower() == low:
                return p
        return None

    def get_summary_state(self) -> dict[str, Any]:
        people_stats = []
        team_done = 0
        team_total = len(self.manifest["items"])
        team_label_counts: Counter[str] = Counter()

        for person in self.annotators:
            with person_lock(person):
                doc = read_person_doc(person)
            labels = doc["labels"]
            lv_map = self.items_by_person_level[person]
            lv_status = compute_level_status(lv_map, labels)

            person_items_set = {
                it["id"] for lv in (1, 2, 3) for it in lv_map[lv]
            }
            p_counts: Counter[str] = Counter()
            for item_id, entry in labels.items():
                if item_id in person_items_set:
                    lbl = entry.get("label", "")
                    p_counts[lbl] += 1
                    team_label_counts[lbl] += 1

            p_done = sum(lv_status[lv]["done"] for lv in (1, 2, 3))
            p_total = sum(lv_status[lv]["total"] for lv in (1, 2, 3))
            team_done += p_done

            # Determine active resume level (highest unlocked incomplete level, else last unlocked)
            resume_level = 1
            for lv in (1, 2, 3):
                if lv_status[lv]["unlocked"]:
                    resume_level = lv
                    if not lv_status[lv]["complete"]:
                        break

            people_stats.append(
                {
                    "name": person,
                    "annotation_file": f"fp_labeler/annotations/{person.lower()}.json",
                    "done": p_done,
                    "total": p_total,
                    "pct": round((100.0 * p_done / p_total), 1) if p_total else 100.0,
                    "resume_level": resume_level,
                    "updated_at": doc.get("updated_at"),
                    "levels": [lv_status[lv] for lv in (1, 2, 3)],
                    "label_counts": dict(p_counts),
                }
            )

        return {
            "annotators": self.annotators,
            "levels": self.manifest["levels"],
            "labels": self.manifest["labels"],
            "team": {
                "done": team_done,
                "total": team_total,
                "pct": round((100.0 * team_done / team_total), 1) if team_total else 100.0,
                "label_counts": dict(team_label_counts),
            },
            "people": people_stats,
            "git": git_sync_info(),
        }

    def get_workspace(self, person: str) -> dict[str, Any]:
        with person_lock(person):
            doc = read_person_doc(person)
        labels = doc["labels"]
        lv_map = self.items_by_person_level[person]
        lv_status = compute_level_status(lv_map, labels)

        # Build sibling boxes map per image across all items of this person so the full-frame
        # view can subtly show other detections in the same scene.
        siblings_by_image: dict[str, list[dict[str, Any]]] = {}
        for lv in (1, 2, 3):
            for it in lv_map[lv]:
                siblings_by_image.setdefault(it["image"], []).append(
                    {
                        "id": it["id"],
                        "level": it["level"],
                        "box": it["box"],
                        "stage1_conf": it["stage1_conf"],
                    }
                )

        # Pick default active level: prefer saved last_level if unlocked & incomplete, else
        # highest unlocked incomplete level.
        saved_last = int(doc.get("last_level", 1))
        active_level = 1
        if 1 <= saved_last <= 3 and lv_status[saved_last]["unlocked"] and not lv_status[saved_last]["complete"]:
            active_level = saved_last
        else:
            for lv in (1, 2, 3):
                if lv_status[lv]["unlocked"]:
                    active_level = lv
                    if not lv_status[lv]["complete"]:
                        break

        return {
            "person": person,
            "levels": self.manifest["levels"],
            "labels": self.manifest["labels"],
            "level_status": {str(k): v for k, v in lv_status.items()},
            "items_by_level": {str(lv): lv_map[lv] for lv in (1, 2, 3)},
            "siblings_by_image": siblings_by_image,
            "annotations": labels,
            "active_level": active_level,
            "last_index_by_level": doc.get("last_index_by_level", {"1": 0, "2": 0, "3": 0}),
        }


def make_handler(app: AppState):
    class LabelerHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Keep terminal output quiet except errors/startup
            return

        def _send_json(self, data: Any, status: int = 200) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, body: bytes, ctype: str, cache: str = "no-store") -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/":
                html = (STATIC_DIR / "index.html").read_bytes()
                self._send_bytes(html, "text/html; charset=utf-8")
                return

            if path.startswith("/static/"):
                rel = path[len("/static/"):]
                if ".." in rel or rel.startswith("/"):
                    self._send_json({"error": "invalid path"}, 400)
                    return
                target = (STATIC_DIR / rel).resolve()
                if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                    self._send_json({"error": "not found"}, 404)
                    return
                ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                self._send_bytes(target.read_bytes(), ctype)
                return

            if path == "/api/state":
                self._send_json(app.get_summary_state())
                return

            if path == "/api/workspace":
                person = app.normalize_person((qs.get("person") or [None])[0])
                if not person:
                    self._send_json({"error": "unknown person"}, 400)
                    return
                self._send_json(app.get_workspace(person))
                return

            if path == "/api/image":
                item_id = (qs.get("id") or [""])[0]
                item = app.items_by_id.get(item_id)
                if not item:
                    self._send_json({"error": "unknown item id"}, 404)
                    return
                rel_img = item["image"]
                candidates = [MEDIA_DIR / rel_img, REPO_ROOT / rel_img]
                chosen = next((c for c in candidates if c.is_file()), None)
                if chosen is not None:
                    ctype = mimetypes.guess_type(str(chosen))[0] or "image/jpeg"
                    self._send_bytes(
                        chosen.read_bytes(), ctype, cache="public, max-age=86400"
                    )
                    return
                if app.remote_media_url:
                    url = f"{app.remote_media_url}/api/image?id={urllib.parse.quote(item_id)}"
                    try:
                        with urllib.request.urlopen(url, timeout=10) as resp:
                            data = resp.read()
                            ctype = resp.headers.get("Content-Type", "image/jpeg")
                            self._send_bytes(data, ctype, cache="public, max-age=86400")
                            return
                    except Exception as exc:
                        self._send_json({"error": f"remote image fetch failed: {exc}"}, 502)
                        return
                self._send_json({"error": f"image missing on disk: {rel_img}"}, 404)
                return

            self._send_json({"error": "not found"}, 404)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json_body()
            except Exception:
                self._send_json({"error": "invalid json"}, 400)
                return

            if path == "/api/annotate":
                person = app.normalize_person(body.get("person"))
                item_id = str(body.get("item_id", ""))
                label = str(body.get("label", ""))
                other_text = str(body.get("other_text", "") or "").strip()
                cursor_index = body.get("cursor_index")

                if not person:
                    self._send_json({"error": "unknown person"}, 400)
                    return
                item = app.items_by_id.get(item_id)
                if not item or item["annotator"] != person:
                    self._send_json({"error": "item not assigned to person"}, 403)
                    return
                if label not in app.valid_labels:
                    self._send_json({"error": f"invalid label: {label}"}, 400)
                    return
                if label == "other" and not other_text:
                    self._send_json({"error": "please write what 'Other' is"}, 400)
                    return

                lv = int(item["level"])
                lv_map = app.items_by_person_level[person]

                with person_lock(person):
                    doc = read_person_doc(person)
                    before_status = compute_level_status(lv_map, doc["labels"])
                    if not before_status[lv]["unlocked"]:
                        self._send_json({"error": f"Level {lv} is still locked"}, 403)
                        return

                    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    doc["labels"][item_id] = {
                        "label": label,
                        "other_text": other_text if label == "other" else "",
                        "level": lv,
                        "updated_at": now,
                    }
                    doc["last_level"] = lv
                    if cursor_index is not None:
                        doc["last_index_by_level"][str(lv)] = int(cursor_index)
                    doc["updated_at"] = now
                    write_person_doc(person, doc)
                    after_status = compute_level_status(lv_map, doc["labels"])

                just_unlocked = None
                for check_lv in (2, 3):
                    if (not before_status[check_lv]["unlocked"]) and after_status[check_lv]["unlocked"]:
                        just_unlocked = check_lv

                self._send_json(
                    {
                        "ok": True,
                        "saved": doc["labels"][item_id],
                        "level_status": {str(k): v for k, v in after_status.items()},
                        "just_unlocked_level": just_unlocked,
                    }
                )
                return

            if path == "/api/clear":
                # Remove the saved label of one item (it counts as unlabeled again).
                person = app.normalize_person(body.get("person"))
                item_id = str(body.get("item_id", ""))
                if not person:
                    self._send_json({"error": "unknown person"}, 400)
                    return
                item = app.items_by_id.get(item_id)
                if not item or item["annotator"] != person:
                    self._send_json({"error": "item not assigned to person"}, 403)
                    return
                lv_map = app.items_by_person_level[person]
                with person_lock(person):
                    doc = read_person_doc(person)
                    removed = doc["labels"].pop(item_id, None)
                    if removed is not None:
                        doc["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                        write_person_doc(person, doc)
                    status = compute_level_status(lv_map, doc["labels"])
                self._send_json({"ok": True, "cleared": removed is not None,
                                 "level_status": {str(k): v for k, v in status.items()}})
                return

            if path == "/api/cursor":
                person = app.normalize_person(body.get("person"))
                if not person:
                    self._send_json({"error": "unknown person"}, 400)
                    return
                lv = int(body.get("level", 1))
                idx = max(0, int(body.get("cursor_index", 0)))
                if lv not in (1, 2, 3):
                    self._send_json({"error": "invalid level"}, 400)
                    return

                with person_lock(person):
                    doc = read_person_doc(person)
                    lv_status = compute_level_status(app.items_by_person_level[person], doc["labels"])
                    if not lv_status[lv]["unlocked"]:
                        self._send_json({"ok": True, "ignored": "locked"})
                        return
                    doc["last_level"] = lv
                    doc["last_index_by_level"][str(lv)] = idx
                    write_person_doc(person, doc)
                self._send_json({"ok": True})
                return

            self._send_json({"error": "not found"}, 404)

    return LabelerHandler


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="127.0.0.1", help="Bind address (use 0.0.0.0 for LAN)")
    ap.add_argument("--port", type=int, default=8765, help="Port to listen on")
    ap.add_argument(
        "--media-url",
        default=None,
        help="Optional fallback base URL of a running fp_labeler server if datasets/ is not local",
    )
    args = ap.parse_args()

    app = AppState(remote_media_url=args.media_url)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(app))
    print(f"StreetSmart FP Labeler running at http://{args.host}:{args.port}")
    if args.host == "0.0.0.0":
        print("LAN access enabled — teammates can open http://<this-machine-ip>:" + str(args.port))
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
