"""Local append-only review API for the existing player-marker diagnosis."""

from __future__ import annotations

import argparse
import hashlib
import json
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ROOT = Path(__file__).resolve().parents[3]
STUDY = ROOT / "analysis/battlefront_player_markers_b1"
DIAGNOSIS = STUDY / "marker_diagnosis_v1"
LOCK = threading.Lock()
VISIBILITY = {"visible", "partial", "absent", "uncertain"}
FAILURES = {
    "correct_associated",
    "no_candidate_generated",
    "candidate_rejected",
    "wrong_association",
    "incorrect_position",
    "incorrect_team",
    "uncertain",
}
FALSE_TYPES = {
    "missed_player_annotation",
    "non_player_text_ui",
    "non_player_triangle",
    "unrelated_weapon_graphic",
    "duplicate",
    "incorrect_association",
    "ambiguous",
    "other",
}


class ReviewPayload(BaseModel):
    """A human review, with explicit labels and an expected revision."""

    model_config = ConfigDict(extra="forbid")
    item_id: str
    expected_revision: int = Field(ge=0)
    cues: dict[str, str] = Field(default_factory=dict)
    name_readability: str = ""
    primary_failure: str = ""
    secondary_failures: list[str] = Field(default_factory=list)
    nonmatch_class: str = ""
    note: str = Field(default="", max_length=2000)
    triangle_outcome: str = ""
    triangle_candidate_id: str = ""
    corrected_triangle_tip_px: list[float] | None = None
    candidate_filter_trace: dict[str, bool] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_choices(self) -> ReviewPayload:
        """Reject unsupported labels instead of silently changing meaning."""
        if self.nonmatch_class:
            if self.nonmatch_class not in FALSE_TYPES:
                raise ValueError("Invalid proposal classification")
            if self.nonmatch_class == "other" and not self.note.strip():
                raise ValueError("Explain the 'Other' classification in the note")
        else:
            if self.triangle_outcome and self.triangle_outcome not in {
                "yes",
                "no",
                "unsure",
            }:
                raise ValueError("Invalid triangle review outcome")
            if self.triangle_outcome == "yes" and not self.triangle_candidate_id:
                raise ValueError("Select a computer candidate before confirming Yes")
            if self.triangle_outcome == "no" and self.corrected_triangle_tip_px is None:
                raise ValueError("Mark the actual triangle tip before saving No")
            if self.corrected_triangle_tip_px is not None and (
                len(self.corrected_triangle_tip_px) != 2
                or not 0 <= self.corrected_triangle_tip_px[0] < 1920
                or not 0 <= self.corrected_triangle_tip_px[1] < 1080
            ):
                raise ValueError("Corrected triangle tip is outside the source frame")
            if not self.triangle_outcome:
                if set(self.cues) != {"nameplate", "triangle", "weapon", "team_color"}:
                    raise ValueError("Label all four visual cues")
                if not set(self.cues.values()) <= VISIBILITY:
                    raise ValueError("Invalid cue visibility")
                if self.name_readability not in {
                    "readable",
                    "partly_readable",
                    "unreadable",
                    "not_applicable",
                    "uncertain",
                }:
                    raise ValueError("Choose a name readability label")
                if (
                    self.primary_failure not in FAILURES
                    or not set(self.secondary_failures) <= FAILURES
                ):
                    raise ValueError("Choose valid failure labels")
        return self


def digest(path: Path) -> str:
    """Return the SHA-256 of an artifact."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> dict:
    """Read one JSON object."""
    return json.loads(path.read_text(encoding="utf-8"))


def build_queue(study: Path = STUDY) -> list[dict]:
    """Join the exact evaluated proposals and human annotations, without new judgments."""
    result_path = study / "marker_evaluation_v1/results.json"
    result = load_json(result_path)
    manifest = load_json(study / "manifest.json")
    inputs = result["input_sha256"]
    dev_path = study / "structure_v1/proposals.json"
    hold_path = study / "structure_v1/holdout_proposals.json"
    if (
        digest(dev_path) != inputs["development"]
        or digest(hold_path) != inputs["historical_holdout"]
        or digest(study / "manifest.json") != inputs["manifest"]
    ):
        raise ValueError("Evaluation inputs changed; refusing to construct review queue")
    frame_index = {x["frame_id"]: x for x in manifest["frames"]}
    queue = []
    trace_path = study / "marker_diagnosis_v1/gate_trace.json"
    traces = {}
    if trace_path.exists():
        trace_artifact = load_json(trace_path)
        if trace_artifact["detector_source_sha256"] != inputs["detector_source"]:
            raise ValueError("Detector gate trace has different source provenance")
        traces = {row["item_id"]: row for row in trace_artifact["records"]}
    for split, path in (("development", dev_path), ("historical_holdout", hold_path)):
        frames = {x["frame_id"]: x for x in load_json(path)["frames"]}
        for evaluated in result["splits"][split]["frames"]:
            fid = evaluated["frame_id"]
            source, frame = frame_index[fid], frames[fid]
            annotation_path = (
                study
                / ("annotations" if split == "development" else "holdout_annotations")
                / evaluated["annotation_file"]
            )
            if (
                digest(annotation_path) != evaluated["annotation_sha256"]
                or digest(study / source["image_path"]) != source["image_sha256"]
            ):
                raise ValueError(f"Source provenance mismatch: {fid}")
            labels = load_json(annotation_path)["annotations"]
            annotation_pattern = (
                f"{fid}.annotation.r[0-9][0-9][0-9][0-9].json"
                if split == "development"
                else f"{fid}.markers.r[0-9][0-9][0-9][0-9].json"
            )
            annotation_history = [
                {"file": prior.name, "sha256": digest(prior), **load_json(prior)}
                for prior in sorted(annotation_path.parent.glob(annotation_pattern))
            ]
            matched_humans = {p["human_id"]: p for p in evaluated["matched_pairs"]}
            matched_proposals = {p["proposal_id"] for p in evaluated["matched_pairs"]}
            common = {
                "recording_id": manifest["source_recording"]["sha256"],
                "frame_id": fid,
                "source_frame_sha256": source["image_sha256"],
                "video_time_seconds": source["video_time_seconds"],
                "split": split,
                "width": 1920,
                "height": 1080,
                "frame_url": f"/marker-diagnosis-frames/{fid}",
                "all_humans": labels,
                "all_proposals": frame["proposals"],
                "annotation_history": annotation_history,
                "annotation_ref": evaluated["annotation_file"],
                "annotation_sha256": evaluated["annotation_sha256"],
            }
            for human in labels:
                match = matched_humans.get(human["id"])
                queue.append(
                    {
                        **common,
                        "item_id": f"{fid}:player:{human['id']}",
                        "kind": "player",
                        "category": "matched" if match else "missed",
                        "center_px": [
                            human["image_xy"][0] * 1920,
                            human["image_xy"][1] * 1080,
                        ],
                        "human": human,
                        "gate_trace": traces.get(f"{fid}:player:{human['id']}"),
                        "automatic_match": match,
                        "automatic_label": "geometric match only"
                        if match
                        else (
                            "no retained proposal matched within 24 px; "
                            "generation/filtering stage unknown"
                        ),
                    }
                )
            for proposal in frame["proposals"]:
                if proposal["proposal_id"] in matched_proposals:
                    continue
                queue.append(
                    {
                        **common,
                        "item_id": f"{fid}:proposal:{proposal['proposal_id']}",
                        "kind": "proposal",
                        "category": "geometric_nonmatch",
                        "center_px": proposal["center_px"],
                        "proposal": proposal,
                        "automatic_label": (
                            "geometric nonmatch; human classification required"
                        ),
                    }
                )
    return sorted(
        queue,
        key=lambda x: (
            0 if x["category"] == "missed" else 1 if x["kind"] == "player" else 2,
            x["video_time_seconds"],
            x["item_id"],
        ),
    )


def review_dir(root: Path, item: dict) -> Path:
    """Return a recording/frame/entity-specific immutable revision directory."""
    return (
        root
        / item["recording_id"]
        / item["frame_id"]
        / item["kind"]
        / item["item_id"].split(":")[-1]
    )


def read_revisions(root: Path, item: dict) -> list[dict]:
    """Read saved revisions in version order."""
    return [
        load_json(path)
        for path in sorted(review_dir(root, item).glob("r[0-9][0-9][0-9][0-9].json"))
    ]


def candidate_filter_trace(
    candidates_by_frame: dict[str, dict[str, dict]], frame_id: str, candidate_id: str
) -> dict[str, bool]:
    """Validate one saved raw candidate and report its frozen later filter results."""
    candidate = candidates_by_frame.get(frame_id, {}).get(candidate_id)
    if candidate is None or not candidate["raw"]:
        raise ValueError("Selected candidate is not in this source frame")
    return {
        stage: bool(candidate[stage])
        for stage in ("shape_scale", "stage_polygon", "nameplate_context")
    }


def save_review(root: Path, item: dict, payload: ReviewPayload) -> dict:
    """Append a review revision with provenance and optimistic concurrency."""
    if (item["kind"] == "proposal") != bool(payload.nonmatch_class):
        raise ValueError("Review type does not match selected item")
    with LOCK:
        revisions = read_revisions(root, item)
        if len(revisions) != payload.expected_revision:
            raise ValueError("This item changed in another tab; reload before saving")
        version = len(revisions) + 1
        output = {
            "schema_version": 1,
            "revision": version,
            "saved_at_utc": datetime.now(UTC).isoformat(),
            "recording_sha256": item["recording_id"],
            "frame_id": item["frame_id"],
            "source_frame_sha256": item["source_frame_sha256"],
            "annotation_ref": item["annotation_ref"],
            "annotation_sha256": item["annotation_sha256"],
            "coordinate_system": "source_frame_pixels",
            "dimensions": [1920, 1080],
            "center_px": item["center_px"],
            "automatic_observation": item["automatic_label"],
            "review": payload.model_dump(exclude={"expected_revision"}),
        }
        directory = review_dir(root, item)
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / f"r{version:04d}.json").open("x", encoding="utf-8") as stream:
            json.dump(output, stream, indent=2)
            stream.write("\n")
        return output


def make_handler(study: Path = STUDY, reviews: Path = DIAGNOSIS / "reviews"):
    """Create a handler restricted to the five existing evaluation frames."""
    queue = build_queue(study)
    lookup = {x["item_id"]: x for x in queue}
    manifest = load_json(study / "manifest.json")
    frames = {
        x["frame_id"]: x
        for x in manifest["frames"]
        if any(i["frame_id"] == x["frame_id"] for i in queue)
    }
    experiment_path = study / "triangle_recovery_v1/results.json"
    experiment = (
        load_json(experiment_path) if experiment_path.is_file() else {"frames": []}
    )
    experiment_candidates = {
        row["frame_id"]: {
            candidate["candidate_id"]: candidate for candidate in row["candidates"]
        }
        for row in experiment["frames"]
    }

    class Handler(BaseHTTPRequestHandler):
        def reply(self, body: bytes, content_type: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def json_reply(self, body: object, status: int = 200) -> None:
            self.reply(json.dumps(body).encode(), "application/json", status)

        def do_GET(self) -> None:
            """Serve only the pinned queue and hash-checked source frames."""
            path = urlparse(self.path).path
            if path == "/api/marker-diagnosis/triangle-recovery":
                artifact_path = study / "triangle_recovery_v1/results.json"
                if not artifact_path.is_file():
                    self.send_error(404, "Triangle experiment is not available")
                    return
                artifact = load_json(artifact_path)
                if (
                    artifact["evaluation_sha256"]
                    != digest(study / "marker_evaluation_v1/results.json")
                    or artifact["generator_sha256"]
                    != digest(Path(__file__).with_name("triangle_recovery_experiment.py"))
                    or any(
                        row["frame_id"] not in frames
                        or row["image_sha256"] != frames[row["frame_id"]]["image_sha256"]
                        for row in artifact["frames"]
                    )
                ):
                    self.send_error(409, "Triangle experiment provenance mismatch")
                    return
                self.json_reply(artifact)
            elif path == "/api/marker-diagnosis":
                rows = []
                for item in queue:
                    revisions = read_revisions(reviews, item)
                    rows.append(
                        {
                            **item,
                            "review": revisions[-1] if revisions else None,
                            "history": revisions,
                        }
                    )
                self.json_reply({"schema_version": 1, "items": rows})
            elif path.startswith("/marker-diagnosis-frames/"):
                fid = path.rsplit("/", 1)[-1]
                if fid not in frames:
                    self.send_error(404)
                    return
                source = frames[fid]
                image = study / source["image_path"]
                if digest(image) != source["image_sha256"]:
                    self.send_error(409, "Frame hash mismatch")
                    return
                self.reply(image.read_bytes(), "image/png")
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            """Validate and append one human review revision."""
            if urlparse(self.path).path != "/api/marker-diagnosis/reviews":
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 20000:
                    raise ValueError("Invalid request size")
                payload = ReviewPayload.model_validate_json(self.rfile.read(length))
                if payload.item_id not in lookup:
                    raise ValueError("Unknown review item")
                item = lookup[payload.item_id]
                if item["kind"] != "player" and payload.triangle_outcome:
                    raise ValueError("Triangle reviews are limited to annotated players")
                if payload.triangle_outcome == "yes":
                    payload.candidate_filter_trace = candidate_filter_trace(
                        experiment_candidates,
                        item["frame_id"],
                        payload.triangle_candidate_id,
                    )
                self.json_reply(save_review(reviews, item, payload))
            except (ValueError, ValidationError, json.JSONDecodeError) as exc:
                self.json_reply({"error": str(exc)}, 400)

        def log_message(self, format: str, *args) -> None:
            """Suppress routine localhost requests."""

    return Handler


def main() -> None:
    """Start the local diagnostic review API."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8777)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), make_handler())
    print(f"Marker diagnosis API listening on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
