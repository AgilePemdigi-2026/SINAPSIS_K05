"""Deteksi kendaraan dari frame menggunakan YOLOv8.

Dependensi YOLO bersifat opsional. Modul ini dapat diimpor oleh aplikasi utama
tanpa memasang ``ultralytics``; dependensi baru dibutuhkan saat model dimuat.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, TypedDict
from urllib.parse import unquote, urlparse
from uuid import uuid4

import numpy as np

from app.core.config import settings


VEHICLE_CLASSES = frozenset({"car", "bus", "truck", "motorcycle"})
LANE_NAMES = tuple(settings.LANE_NAMES)
MAX_FRAME_DIMENSION = 960
MAX_VIDEO_DURATION_SECONDS = 60.0
SMP_WEIGHTS = {
    "car": 1.0,
    "bus": 2.0,
    "truck": 2.5,
    "motorcycle": 0.4,
}
UPLOAD_MEDIA_SUFFIXES = frozenset({
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp",
    ".mp4", ".avi", ".mov", ".m4v", ".webm", ".json",
})
logger = logging.getLogger(__name__)


class BoundingBox(TypedDict):
    x1: float
    y1: float
    x2: float
    y2: float


class VehicleDetection(TypedDict):
    class_name: str
    confidence: float
    bbox: BoundingBox
    lane: str


class DetectionResult(TypedDict):
    total: int
    counts: dict[str, int]
    detections: list[VehicleDetection]


LaneMapper = Callable[[float, float, int, int], str]


def _upload_dir() -> Path:
    return Path(
        os.getenv(
            "VISION_UPLOAD_DIR",
            str(Path(__file__).resolve().parents[1] / "static" / "uploads"),
        )
    )


def _safe_upload_path(path: str | Path, upload_dir: Path) -> Path | None:
    """Return a path only when it resolves inside the configured upload directory."""
    try:
        root = upload_dir.resolve()
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = root / candidate
        resolved = candidate.resolve()
        resolved.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        logger.warning("Mengabaikan path upload di luar direktori media: %s", path)
        return None
    if resolved == root or candidate.is_symlink():
        logger.warning("Mengabaikan path upload yang bukan file biasa: %s", path)
        return None
    return resolved


def _remove_upload_file(path: str | Path, upload_dir: Path) -> None:
    safe_path = _safe_upload_path(path, upload_dir)
    if safe_path is None:
        return
    try:
        safe_path.unlink(missing_ok=True)
    except FileNotFoundError:
        pass
    except OSError:
        logger.warning("Gagal menghapus file upload lama: %s", safe_path, exc_info=True)


def _local_preview_paths(preview_url: str | None, upload_dir: Path) -> set[Path]:
    if not preview_url:
        return set()
    parsed = urlparse(preview_url)
    if parsed.scheme or parsed.netloc:
        return set()

    url_prefix = os.getenv("VISION_UPLOAD_URL_PREFIX", "/static/uploads").rstrip("/")
    preview_path = unquote(parsed.path)
    prefix = urlparse(url_prefix).path.rstrip("/")
    if not prefix or not preview_path.startswith(f"{prefix}/"):
        return set()
    filename = preview_path[len(prefix) + 1:]
    if not filename or Path(filename).name != filename or "\\" in filename:
        return set()

    file_path = upload_dir / filename
    paths = {file_path}
    if Path(filename).suffix.casefold() != ".json":
        paths.add(file_path.with_suffix(".json"))
    return paths


def cleanup_lane_uploads(
    intersection_id: int | None,
    lane: str,
    keep_paths: Sequence[str | Path] = (),
    preview_url: str | None = None,
) -> None:
    """Remove old media for one intersection lane, retaining newly committed files."""
    if intersection_id is None:
        return

    upload_dir = _upload_dir()
    lane_name = re.sub(r"[^A-Za-z0-9_-]+", "-", lane).strip("-") or "lane"
    prefix = f"{intersection_id}-{lane_name}-"
    candidates = _local_preview_paths(preview_url, upload_dir)
    try:
        candidates.update(
            path for path in upload_dir.iterdir()
            if path.name.startswith(prefix)
            and path.suffix.casefold() in UPLOAD_MEDIA_SUFFIXES
        )
    except FileNotFoundError:
        pass
    except OSError:
        logger.warning("Gagal membaca direktori upload untuk cleanup lajur", exc_info=True)

    keep: set[Path] = set()
    for path in keep_paths:
        if isinstance(path, str) and path.startswith("/"):
            for candidate in _local_preview_paths(path, upload_dir):
                safe_path = _safe_upload_path(candidate, upload_dir)
                if safe_path is not None:
                    keep.add(safe_path)
            continue
        safe_path = _safe_upload_path(path, upload_dir)
        if safe_path is not None:
            keep.add(safe_path)
    for path in candidates:
        safe_path = _safe_upload_path(path, upload_dir)
        if safe_path is not None and safe_path not in keep:
            _remove_upload_file(safe_path, upload_dir)


def cleanup_upload_files(paths: Sequence[str | Path]) -> None:
    """Safely remove only the explicitly supplied files inside the upload directory."""
    upload_dir = _upload_dir()
    for path in paths:
        if isinstance(path, str) and path.startswith("/"):
            for candidate in _local_preview_paths(path, upload_dir):
                _remove_upload_file(candidate, upload_dir)
            continue
        _remove_upload_file(path, upload_dir)


def cleanup_intersection_uploads(
    intersection_id: int,
    preview_urls: Sequence[str | None] = (),
) -> None:
    """Remove all stored media associated with an intersection and its lane previews."""
    upload_dir = _upload_dir()
    prefix = f"{intersection_id}-"
    candidates: set[Path] = set()
    try:
        candidates.update(
            path for path in upload_dir.iterdir()
            if path.name.startswith(prefix)
            and path.suffix.casefold() in UPLOAD_MEDIA_SUFFIXES
        )
    except FileNotFoundError:
        pass
    except OSError:
        logger.warning("Gagal membaca direktori upload untuk cleanup persimpangan", exc_info=True)
    for preview_url in preview_urls:
        candidates.update(_local_preview_paths(preview_url, upload_dir))
    for path in candidates:
        _remove_upload_file(path, upload_dir)


def load_model(weights: str | Path = "yolov8n.pt") -> Any:
    """Load and return a YOLOv8 model.

    The import is deliberately local so non-video deployments do not require
    the optional YOLO dependencies during application startup.
    """
    try:
        from ultralytics import YOLO
    except ImportError as error:  # pragma: no cover - depends on environment
        raise RuntimeError(
            "YOLO membutuhkan paket 'ultralytics'. "
            "Pasang juga 'opencv-python-headless' bila membaca video."
        ) from error
    try:
        return YOLO(str(weights))
    except Exception as error:
        raise RuntimeError(
            f"Model YOLOv8 gagal dimuat dari '{weights}'. "
            "Pastikan ultralytics terpasang, bobot .pt tersedia, dan server dapat membacanya."
        ) from error


def save_annotated_snapshot(
    encoded_image: bytes,
    lane: str | None = None,
    intersection_id: int | None = None,
) -> str | None:
    """Simpan snapshot anotasi ke disk; None berarti pemanggil memakai Base64."""
    if not encoded_image:
        return None

    upload_dir = _upload_dir()
    try:
        os.makedirs(upload_dir, exist_ok=True)
        safe_lane = re.sub(r"[^A-Za-z0-9_-]+", "-", lane or "lane").strip("-")
        prefix = f"{intersection_id}-" if intersection_id is not None else ""
        filename = f"{prefix}{safe_lane}-{uuid4().hex}.jpg"
        output_path = upload_dir / filename
        output_path.write_bytes(encoded_image)
        if not output_path.is_file():
            return None
    except (OSError, PermissionError) as error:
        print(f"Warning: penyimpanan snapshot vision gagal ({error}). Menggunakan Base64 fallback.")
        return None
    except Exception as error:
        print(f"Warning: penyimpanan snapshot vision tidak tersedia ({error}). Menggunakan Base64 fallback.")
        return None

    url_prefix = os.getenv("VISION_UPLOAD_URL_PREFIX", "/static/uploads").rstrip("/")
    return f"{url_prefix}/{filename}"


def _transcode_video_h264(input_path: Path, output_path: Path) -> None:
    """Transcode an OpenCV intermediate MP4 to a browser-compatible H.264 MP4."""
    transcoded_path = output_path.with_name(f"{output_path.stem}-h264.mp4")
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(input_path),
                "-vcodec",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(transcoded_path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if not transcoded_path.is_file() or transcoded_path.stat().st_size == 0:
            raise RuntimeError("FFmpeg tidak menghasilkan file video H.264.")
        transcoded_path.replace(output_path)
    except FileNotFoundError as error:
        raise RuntimeError(
            "FFmpeg tidak ditemukan; instal FFmpeg untuk membuat video H.264."
        ) from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            "Konversi video H.264 dengan FFmpeg melewati batas waktu."
        ) from error
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or "").strip()
        if detail:
            detail = detail[-1000:]
        message = "FFmpeg gagal mengonversi video hasil anotasi ke H.264."
        if detail:
            message = f"{message} {detail}"
        raise RuntimeError(message) from error
    except OSError as error:
        raise RuntimeError(f"FFmpeg gagal mengakses file video: {error}") from error
    finally:
        _remove_upload_file(transcoded_path, output_path.parent)


def process_annotated_video(
    video_bytes: bytes,
    filename: str | None,
    service: "YoloVehicleService",
    lane: str,
    intersection_id: int | None = None,
    sample_interval_seconds: float = 0.5,
    max_duration_seconds: float = MAX_VIDEO_DURATION_SECONDS,
) -> dict[str, Any]:
    """Proses video, buat file MP4 berbounding box, dan hitung metrik kendaraan."""
    if not video_bytes:
        raise ValueError("File video kosong.")
    if not math.isfinite(max_duration_seconds) or max_duration_seconds <= 0:
        raise ValueError("max_duration_seconds harus berupa angka positif.")

    try:
        import cv2
    except ImportError as error:
        raise RuntimeError(
            "Pemrosesan video membutuhkan paket 'opencv-python-headless'."
        ) from error

    upload_dir = _upload_dir()
    try:
        os.makedirs(upload_dir, exist_ok=True)
    except (OSError, PermissionError) as error:
        raise RuntimeError(
            f"Direktori penyimpanan video tidak dapat dibuat atau ditulis: {error}"
        ) from error

    original_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", filename or "video")
    original_suffix = Path(original_name).suffix.casefold() or ".mp4"
    allowed_suffixes = {".mp4", ".avi", ".mov", ".m4v"}
    if original_suffix not in allowed_suffixes:
        raise ValueError("Format video harus MP4, AVI, atau MOV.")

    safe_lane = re.sub(r"[^A-Za-z0-9_-]+", "-", lane).strip("-") or "lane"
    prefix = f"{intersection_id}-" if intersection_id is not None else ""
    token = uuid4().hex
    source_path = upload_dir / f"{prefix}{safe_lane}-{token}-source{original_suffix}"
    output_path = upload_dir / f"{prefix}{safe_lane}-{token}-annotated.mp4"
    intermediate_path = output_path.with_name(
        f"{output_path.stem}-intermediate.mp4"
    )
    h264_temporary_path = output_path.with_name(f"{output_path.stem}-h264.mp4")
    timeline_path = output_path.with_suffix(".json")
    temporary_timeline_path = timeline_path.with_suffix(".json.tmp")
    try:
        source_path.write_bytes(video_bytes)
    except (OSError, PermissionError) as error:
        _remove_upload_file(source_path, upload_dir)
        raise RuntimeError(
            f"Penyimpanan file video gagal; server memakai direktori read-only: {error}"
        ) from error

    capture: Any | None = None
    intermediate_used = False
    completed = False
    try:
        capture = cv2.VideoCapture(str(source_path))
        writer: Any | None = None
        if not capture.isOpened():
            raise ValueError("File video tidak dapat dibaca oleh OpenCV.")

        fps = float(capture.get(cv2.CAP_PROP_FPS))
        if not math.isfinite(fps) or fps <= 0:
            fps = 25.0
        max_frames = max(int(round(fps * max_duration_seconds)), 1)
        sample_interval = max(round(fps * sample_interval_seconds), 1)
        peak_count = 0
        sampled_total = 0
        sampled_frames = 0
        frame_index = 0
        current_detection: DetectionResult | None = None
        latest_detections: list[dict[str, Any]] = []
        latest_counts = {lane_name: 0 for lane_name in LANE_NAMES}
        lane_names = tuple(LANE_NAMES) + (lane,)
        lane_names = tuple(dict.fromkeys(lane_names))
        latest_counts = {lane_name: 0 for lane_name in lane_names}
        peak_counts = {lane_name: 0 for lane_name in lane_names}
        timeline_counts: list[dict[str, int]] = []
        current_lane_count = 0
        current_smp = 0.0
        current_class_counts = {class_name: 0 for class_name in SMP_WEIGHTS}
        trimmed = False

        try:
            while frame_index < max_frames:
                read_ok, frame = capture.read()
                if not read_ok:
                    break

                prepared = YoloVehicleService.prepare_frame(frame)
                if writer is None:
                    height, width = prepared.shape[:2]
                    writer = cv2.VideoWriter(
                        str(output_path),
                        cv2.VideoWriter_fourcc(*"avc1"),
                        fps,
                        (width, height),
                    )
                    if not writer.isOpened():
                        writer.release()
                        intermediate_used = True
                        writer = cv2.VideoWriter(
                            str(intermediate_path),
                            cv2.VideoWriter_fourcc(*"mp4v"),
                            fps,
                            (width, height),
                        )
                        if not writer.isOpened():
                            writer.release()
                            writer = None
                            raise RuntimeError(
                                "OpenCV gagal membuat video avc1 maupun MP4 intermediate."
                            )

                if frame_index % sample_interval == 0:
                    detection = service.detect(prepared)
                    current_detection = detection
                    latest_detections = detection["detections"]
                    latest_counts = {
                        lane_name: sum(
                            1 for item in latest_detections
                            if item["lane"] == lane_name
                        )
                        for lane_name in lane_names
                    }
                    for lane_name in LANE_NAMES:
                        peak_counts[lane_name] = max(
                            peak_counts[lane_name],
                            latest_counts[lane_name],
                        )
                    if lane not in peak_counts:
                        peak_counts[lane] = max(
                            peak_counts.get(lane, 0),
                            latest_counts.get(lane, 0),
                        )
                    current_lane_count = latest_counts.get(lane, 0)
                    peak_count = max(peak_count, current_lane_count)
                    sampled_total += current_lane_count
                    sampled_frames += 1
                    current_smp = float(detection.get("smp", 0.0))
                    current_class_counts = {
                        class_name: int(
                            detection.get("class_counts", {}).get(class_name, 0)
                        )
                        for class_name in SMP_WEIGHTS
                    }

                second = int(frame_index / fps)
                if not timeline_counts or timeline_counts[-1]["time"] != second:
                    timeline_counts.append({
                        "time": second,
                        "count": current_lane_count,
                        "smp": current_smp,
                        "class_counts": dict(current_class_counts),
                    })
                else:
                    timeline_counts[-1]["count"] = max(
                        timeline_counts[-1]["count"],
                        current_lane_count,
                    )
                    timeline_counts[-1]["smp"] = max(
                        float(timeline_counts[-1].get("smp", 0.0)),
                        current_smp,
                    )

                annotated = (
                    service.draw_detections(prepared, current_detection)
                    if current_detection is not None
                    else prepared
                )
                writer.write(annotated)
                frame_index += 1
            if frame_index == max_frames:
                has_remaining_frame, _ = capture.read()
                trimmed = bool(has_remaining_frame)
        finally:
            capture.release()
            capture = None
            if writer is not None:
                writer.release()

        if frame_index == 0:
            raise ValueError("Video tidak memiliki frame yang dapat diproses.")

        if intermediate_used:
            _transcode_video_h264(intermediate_path, output_path)
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise RuntimeError("OpenCV tidak menghasilkan video hasil anotasi.")

        average_count = (
            round(sampled_total / sampled_frames, 2)
            if sampled_frames
            else 0.0
        )
        url_prefix = os.getenv("VISION_UPLOAD_URL_PREFIX", "/static/uploads").rstrip("/")
        try:
            temporary_timeline_path.write_text(
                json.dumps({"timeline_counts": timeline_counts}, separators=(",", ":")),
                encoding="utf-8",
            )
            temporary_timeline_path.replace(timeline_path)
        except OSError as error:
            raise RuntimeError(
                f"Penyimpanan metadata timeline video gagal: {error}"
            ) from error
        finally:
            _remove_upload_file(temporary_timeline_path, upload_dir)

        result = {
            "total": peak_count,
            "counts": peak_counts,
            "detections": latest_detections,
            "average": average_count,
            "peak": peak_count,
            "sampled_frames": sampled_frames,
            "frames_processed": frame_index,
            "duration_seconds": round(frame_index / fps, 3),
            "max_duration_seconds": max_duration_seconds,
            "trimmed": trimmed,
            "video_url": f"{url_prefix}/{output_path.name}",
            "video_path": str(output_path),
            "timeline_counts": timeline_counts,
            "timeline_url": f"{url_prefix}/{timeline_path.name}",
            "fallback": None,
        }
        completed = True
        return result
    finally:
        if capture is not None:
            capture.release()
        _remove_upload_file(source_path, upload_dir)
        _remove_upload_file(intermediate_path, upload_dir)
        _remove_upload_file(h264_temporary_path, upload_dir)
        if not completed:
            _remove_upload_file(output_path, upload_dir)
            _remove_upload_file(timeline_path, upload_dir)
            _remove_upload_file(temporary_timeline_path, upload_dir)


def quadrant_lane(center_x: float, center_y: float, width: int, height: int) -> str:
    """Map a center using normalized 0.0-1.0 X/Y coordinates."""
    x_ratio = center_x / max(width, 1)
    y_ratio = center_y / max(height, 1)
    vertical_distance = abs(y_ratio - 0.5)
    horizontal_distance = abs(x_ratio - 0.5)
    if vertical_distance > horizontal_distance:
        return LANE_NAMES[0] if y_ratio < 0.5 else LANE_NAMES[1]
    return LANE_NAMES[2] if x_ratio > 0.5 else LANE_NAMES[3]


class YoloVehicleService:
    """Run YOLOv8 vehicle detection on individual camera frames."""

    def __init__(
        self,
        weights: str | Path = "yolov8n.pt",
        model: Any | None = None,
        confidence: float = 0.15,
        lane_mapper: LaneMapper = quadrant_lane,
        fixed_lane: str | None = None,
    ) -> None:
        if not 0 <= confidence <= 1:
            raise ValueError("confidence harus berada di antara 0 dan 1")
        from app.services.arms import is_numbered
        lane_names = tuple(LANE_NAMES) + tuple(
            f"Lengan {i}" for i in range(1, 9)
        )
        if fixed_lane is not None and (
            fixed_lane not in lane_names
            or (fixed_lane.startswith("Lengan ") and not is_numbered([fixed_lane]))
        ):
            raise ValueError(f"fixed_lane tidak dikenal: {fixed_lane}")
        self.model = model if model is not None else load_model(weights)
        self.confidence = confidence
        self.lane_mapper = lane_mapper
        self.fixed_lane = fixed_lane

    def detect(self, frame: np.ndarray) -> DetectionResult:
        """Detect vehicles in ``frame`` and return counts plus bounding boxes."""
        if not isinstance(frame, np.ndarray) or frame.ndim < 2:
            raise ValueError("frame harus berupa numpy.ndarray berdimensi minimal 2")

        frame = self.prepare_frame(frame)
        height, width = frame.shape[:2]
        counts = {
            lane: 0
            for lane in tuple(LANE_NAMES) + tuple(f"Lengan {i}" for i in range(1, 9))
        }
        detections: list[VehicleDetection] = []
        class_counts = {class_name: 0 for class_name in SMP_WEIGHTS}
        try:
            prediction = self.model.predict(
                source=frame,
                conf=self.confidence,
                verbose=False,
            )
            if not prediction:
                raise RuntimeError("YOLOv8 tidak menghasilkan hasil prediksi.")
            result = prediction[0]
        except RuntimeError:
            raise
        except Exception as error:
            raise RuntimeError(
                "Inferensi YOLOv8 gagal dijalankan pada frame gambar."
            ) from error
        names = self._class_names(result)

        for box in result.boxes:
            class_name = names.get(self._scalar_int(box.cls), "")
            if class_name not in VEHICLE_CLASSES:
                continue

            x1, y1, x2, y2 = self._box_coordinates(box)
            center_x = (x1 + x2) / 2
            center_y = (y1 + y2) / 2
            lane = (
                self.fixed_lane
                if self.fixed_lane is not None
                else self.lane_mapper(center_x, center_y, width, height)
            )
            if lane not in counts:
                raise ValueError(f"lane_mapper menghasilkan jalur tidak dikenal: {lane}")
            detections.append({
                "class_name": class_name,
                "confidence": round(self._scalar_float(box.conf), 4),
                "bbox": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
                "lane": lane,
                "smp": SMP_WEIGHTS[class_name],
            })
            class_counts[class_name] = class_counts.get(class_name, 0) + 1

        counts = {
            lane_name: sum(
                1 for detection in detections
                if detection["lane"] == lane_name
            )
            for lane_name in counts
        }
        return {
            "total": len(detections),
            "counts": counts,
            "detections": detections,
            "smp": round(sum(SMP_WEIGHTS[item["class_name"]] for item in detections), 2),
            "class_counts": class_counts,
        }

    @staticmethod
    def prepare_frame(frame: np.ndarray) -> np.ndarray:
        """Downscale frames proportionally and keep dimensions even for video codecs."""
        if not isinstance(frame, np.ndarray) or frame.ndim < 2:
            raise ValueError("frame harus berupa numpy.ndarray berdimensi minimal 2")
        height, width = frame.shape[:2]
        if width < 1 or height < 1:
            raise ValueError("frame harus memiliki lebar dan tinggi positif")

        scale = min(1.0, MAX_FRAME_DIMENSION / max(width, height))
        target_width = max(2, int(round(width * scale)))
        target_height = max(2, int(round(height * scale)))
        target_width = max(2, target_width - target_width % 2)
        target_height = max(2, target_height - target_height % 2)
        if (target_width, target_height) == (width, height):
            return frame

        try:
            import cv2
        except ImportError as error:  # pragma: no cover - optional vision dependency
            raise RuntimeError("Inferensi YOLO membutuhkan paket 'opencv-python-headless'.") from error
        return cv2.resize(
            frame,
            (target_width, target_height),
            interpolation=cv2.INTER_AREA,
        )

    @staticmethod
    def draw_detections(
        frame: np.ndarray,
        result: DetectionResult,
    ) -> np.ndarray:
        """Draw detection boxes and labels on a copy of an OpenCV BGR frame."""
        try:
            import cv2
        except ImportError as error:  # pragma: no cover - depends on environment
            raise RuntimeError(
                "Visualisasi deteksi membutuhkan paket 'opencv-python-headless'."
            ) from error

        annotated_frame = YoloVehicleService.prepare_frame(frame)
        height, width = annotated_frame.shape[:2]
        dimension_scale = max(width, height) / MAX_FRAME_DIMENSION
        font_scale = max(0.4, 0.6 * dimension_scale)
        thickness = max(1, round(2 * dimension_scale))
        color = (0, 255, 0)
        for detection in result["detections"]:
            bbox = detection["bbox"]
            x1, y1 = int(round(bbox["x1"])), int(round(bbox["y1"]))
            x2, y2 = int(round(bbox["x2"])), int(round(bbox["y2"]))
            label = f"{detection['class_name']} {detection['confidence']:.2f}"
            cv2.rectangle(annotated_frame, (x1, y1), (x2, y2), color, thickness)
            text_size, baseline = cv2.getTextSize(
                label,
                cv2.FONT_HERSHEY_SIMPLEX,
                font_scale,
                thickness,
            )
            text_y = max(
                y1 - max(4, round(10 * dimension_scale)),
                text_size[1] + baseline,
            )
            cv2.putText(
                annotated_frame,
                label,
                (x1, text_y),
                cv2.FONT_HERSHEY_SIMPLEX,
                font_scale,
                color,
                thickness,
                cv2.LINE_AA,
            )
        return annotated_frame

    @staticmethod
    def _class_names(result: Any) -> dict[int, str]:
        names = getattr(result, "names", {})
        if isinstance(names, Mapping):
            return {int(key): str(value) for key, value in names.items()}
        if isinstance(names, Sequence) and not isinstance(names, (str, bytes)):
            return dict(enumerate(map(str, names)))
        return {}

    @staticmethod
    def _scalar_float(value: Any) -> float:
        if hasattr(value, "item") and callable(value.item):
            return float(value.item())
        return float(value[0] if hasattr(value, "__len__") else value)

    @staticmethod
    def _scalar_int(value: Any) -> int:
        if hasattr(value, "item"):
            return int(value.item())
        return int(value[0] if hasattr(value, "__len__") else value)

    @classmethod
    def _box_coordinates(cls, box: Any) -> tuple[float, float, float, float]:
        coordinates = box.xyxy[0]
        return tuple(cls._scalar_float(coordinates[index]) for index in range(4))  # type: ignore[return-value]