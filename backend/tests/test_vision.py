"""Integrasi endpoint vision dengan persistensi Deteksi dan siklus LIF."""
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import cv2
import numpy as np
import pytest

from app.core.database import SessionLocal
from app.models import Persimpangan
from app.routers import vision
from app.services import yolo_service
from app.services.yolo_service import YoloVehicleService


class FakeBox:
    cls = np.array([2])
    conf = np.array([0.91])
    xyxy = np.array([[10.0, 10.0, 80.0, 80.0]])


class FakeModel:
    names = {2: "car"}

    def predict(self, **kwargs):
        return [SimpleNamespace(names=self.names, boxes=[FakeBox()])]


def _process_video_with_fake_capture(
    monkeypatch,
    tmp_path,
    fps,
    frame_count,
    frame_shape=(32, 32, 3),
    intersection_id=None,
    model=None,
    max_duration_seconds=60.0,
):
    class FakeCapture:
        def __init__(self):
            self.frames_read = 0

        def isOpened(self):
            return True

        def get(self, property_id):
            return fps

        def read(self):
            if self.frames_read >= frame_count:
                return False, None
            self.frames_read += 1
            return True, np.zeros(frame_shape, dtype=np.uint8)

        def release(self):
            pass

    writer_state = {"fps": None, "frames": 0, "size": None}
    capture = FakeCapture()

    class FakeWriter:
        def __init__(self, path, output_fps, size):
            self.path = path
            writer_state["fps"] = output_fps
            writer_state["size"] = size

        def isOpened(self):
            return True

        def write(self, frame):
            writer_state["frames"] += 1

        def release(self):
            with open(self.path, "wb") as output:
                output.write(b"video")

    monkeypatch.setattr(cv2, "VideoCapture", lambda path: capture)
    monkeypatch.setattr(
        cv2,
        "VideoWriter",
        lambda path, codec, output_fps, size: FakeWriter(path, output_fps, size),
    )
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(tmp_path / "uploads"))
    service = YoloVehicleService(model=model or FakeModel(), fixed_lane="Utara")
    draw_calls = []
    service.draw_detections = lambda frame, result: (
        draw_calls.append(result) or frame
    )

    result = yolo_service.process_annotated_video(
        b"input",
        "traffic.mp4",
        service,
        "Utara",
        intersection_id=intersection_id,
        max_duration_seconds=max_duration_seconds,
    )
    return result, writer_state, draw_calls


class ShapeTrackingModel(FakeModel):
    def __init__(self):
        self.seen_shape = None

    def predict(self, **kwargs):
        self.seen_shape = kwargs["source"].shape
        return super().predict(**kwargs)


def test_yolo_service_preserves_wide_aspect_ratio_and_downscales_proportionally():
    model = ShapeTrackingModel()
    service = YoloVehicleService(model=model)
    prepared = service.prepare_frame(np.zeros((1080, 1920, 3), dtype=np.uint8))
    service.detect(np.zeros((1080, 1920, 3), dtype=np.uint8))

    assert prepared.shape == (540, 960, 3)
    assert prepared.shape[1] / prepared.shape[0] == pytest.approx(16 / 9)
    assert model.seen_shape == (540, 960, 3)
    assert all(dimension % 2 == 0 for dimension in prepared.shape[:2])


def test_yolo_service_does_not_upscale_small_frames():
    model = ShapeTrackingModel()
    frame = np.zeros((120, 240, 3), dtype=np.uint8)
    service = YoloVehicleService(model=model)
    prepared = service.prepare_frame(frame)
    service.detect(frame)

    assert prepared.shape == (120, 240, 3)
    assert prepared.shape[1] / prepared.shape[0] == pytest.approx(2)
    assert model.seen_shape == (120, 240, 3)


def test_yolo_service_rounds_odd_frame_dimensions_down_to_even():
    prepared = YoloVehicleService.prepare_frame(
        np.zeros((539, 959, 3), dtype=np.uint8)
    )

    assert prepared.shape == (538, 958, 3)


def test_yolo_bbox_and_quadrant_mapping_use_wide_frame_dimensions():
    class WideFrameModel(FakeModel):
        def predict(self, **kwargs):
            assert kwargs["source"].shape == (540, 960, 3)
            boxes = [
                SimpleNamespace(
                    cls=np.array([2]),
                    conf=np.array([0.91]),
                    xyxy=np.array([[700.0, 100.0, 800.0, 200.0]]),
                ),
                SimpleNamespace(
                    cls=np.array([2]),
                    conf=np.array([0.88]),
                    xyxy=np.array([[440.0, 50.0, 520.0, 130.0]]),
                ),
            ]
            return [SimpleNamespace(names=self.names, boxes=boxes)]

    service = YoloVehicleService(model=WideFrameModel())
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    result = service.detect(frame)
    annotated = service.draw_detections(frame, result)

    assert annotated.shape == (540, 960, 3)
    assert result["counts"]["Timur"] == 1
    assert result["counts"]["Utara"] == 1
    assert result["detections"][0]["bbox"] == {
        "x1": 700.0,
        "y1": 100.0,
        "x2": 800.0,
        "y2": 200.0,
    }


@pytest.mark.parametrize(
    ("frame_shape", "expected_size"),
    [
        ((720, 1280, 3), (960, 540)),
        ((360, 640, 3), (640, 360)),
    ],
)
def test_annotated_video_writer_preserves_wide_frame_dimensions(
    monkeypatch,
    tmp_path,
    frame_shape,
    expected_size,
):
    _, writer, _ = _process_video_with_fake_capture(
        monkeypatch,
        tmp_path,
        fps=10.0,
        frame_count=2,
        frame_shape=frame_shape,
    )

    assert writer["size"] == expected_size
    width, height = writer["size"]
    assert width % 2 == 0 and height % 2 == 0
    assert width / height == pytest.approx(16 / 9)


def test_annotated_video_keeps_all_frames_and_source_duration(
    monkeypatch,
    tmp_path,
):
    result, writer, draw_calls = _process_video_with_fake_capture(
        monkeypatch,
        tmp_path,
        fps=25.0,
        frame_count=400,
    )

    assert writer["fps"] == 25.0
    assert writer["frames"] == 400
    assert writer["frames"] / writer["fps"] == 16.0
    assert result["frames_processed"] == 400
    assert result["duration_seconds"] == 16.0
    assert result["max_duration_seconds"] == 60.0
    assert result["trimmed"] is False
    assert result["sampled_frames"] < writer["frames"]
    assert len(draw_calls) == writer["frames"]
    assert not list((tmp_path / "uploads").glob("*-source.mp4"))


def test_annotated_video_trims_to_max_duration_and_limits_timeline(
    monkeypatch,
    tmp_path,
):
    result, writer, _ = _process_video_with_fake_capture(
        monkeypatch,
        tmp_path,
        fps=25.0,
        frame_count=200,
        max_duration_seconds=3.0,
    )

    assert writer["frames"] == 75
    assert result["frames_processed"] == 75
    assert result["duration_seconds"] == 3.0
    assert result["max_duration_seconds"] == 3.0
    assert result["trimmed"] is True
    assert [point["time"] for point in result["timeline_counts"]] == [0, 1, 2]
    assert not list((tmp_path / "uploads").glob("*-source.mp4"))


def test_video_timeline_counts_are_saved_as_json_per_second(monkeypatch, tmp_path):
    result, _, _ = _process_video_with_fake_capture(
        monkeypatch,
        tmp_path,
        fps=10.0,
        frame_count=25,
    )

    expected = [
        {"time": 0, "count": 1, "smp": 1.0, "class_counts": {"car": 1, "bus": 0, "truck": 0, "motorcycle": 0}},
        {"time": 1, "count": 1, "smp": 1.0, "class_counts": {"car": 1, "bus": 0, "truck": 0, "motorcycle": 0}},
        {"time": 2, "count": 1, "smp": 1.0, "class_counts": {"car": 1, "bus": 0, "truck": 0, "motorcycle": 0}},
    ]
    metadata_path = result["video_path"].rsplit(".", 1)[0] + ".json"
    with open(metadata_path, encoding="utf-8") as metadata_file:
        metadata = json.load(metadata_file)

    assert result["timeline_counts"] == expected
    assert metadata["timeline_counts"] == expected
    assert result["timeline_url"].endswith(".json")


@pytest.mark.parametrize("invalid_fps", [0.0, -1.0, float("nan"), float("inf")])
def test_invalid_input_fps_falls_back_to_25(monkeypatch, tmp_path, invalid_fps):
    _, writer, _ = _process_video_with_fake_capture(
        monkeypatch,
        tmp_path,
        fps=invalid_fps,
        frame_count=3,
    )

    assert writer["fps"] == 25.0


def test_yolo_counts_are_derived_from_lane_detection_elements():
    class MultiLaneBoxModel(FakeModel):
        def predict(self, **kwargs):
            boxes = [
                SimpleNamespace(
                    cls=np.array([2]),
                    conf=np.array([0.91]),
                    xyxy=np.array([[500.0, 300.0, 580.0, 380.0]]),
                ),
                SimpleNamespace(
                    cls=np.array([2]),
                    conf=np.array([0.88]),
                    xyxy=np.array([[520.0, 320.0, 600.0, 400.0]]),
                ),
                SimpleNamespace(
                    cls=np.array([2]),
                    conf=np.array([0.85]),
                    xyxy=np.array([[40.0, 300.0, 100.0, 360.0]]),
                ),
            ]
            return [SimpleNamespace(names=self.names, boxes=boxes)]

    frame = np.zeros((640, 640, 3), dtype=np.uint8)
    result = YoloVehicleService(model=MultiLaneBoxModel()).detect(frame)

    assert sum(result["counts"].values()) == len(result["detections"])
    assert result["counts"]["Barat"] == sum(
        1 for detection in result["detections"]
        if detection["lane"] == "Barat"
    )
    assert result["counts"]["Timur"] == sum(
        1 for detection in result["detections"]
        if detection["lane"] == "Timur"
    )


def test_fixed_lane_assigns_all_detected_boxes_to_requested_slot():
    frame = np.zeros((640, 640, 3), dtype=np.uint8)

    result = YoloVehicleService(
        model=FakeModel(),
        fixed_lane="Barat",
    ).detect(frame)

    assert result["total"] == 1
    assert result["counts"]["Barat"] == 1
    assert all(result["counts"][lane] == 0 for lane in ("Utara", "Selatan", "Timur"))
    assert all(detection["lane"] == "Barat" for detection in result["detections"])


def test_vision_upload_persists_lane_and_updates_dashboard(
    client,
    admin,
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(tmp_path / "uploads"))
    service = YoloVehicleService(model=FakeModel(), confidence=0.15)
    monkeypatch.setattr(vision, "get_yolo_service", lambda: service)

    ok, encoded = cv2.imencode(".jpg", np.zeros((120, 120, 3), dtype=np.uint8))
    assert ok
    response = client.post(
        "/api/vision/detect",
        headers=admin,
        data={"lane": "Utara", "id_persimpangan": "1"},
        files={"frame": ("frame.jpg", encoded.tobytes(), "image/jpeg")},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert body["counts"]["Utara"] == 1
    assert body["ai_cycle"]["lanes"][0]["vehicle_count"] == 1
    assert body["annotated_image"].startswith("data:image/jpeg;base64,")

    annotated = client.post(
        "/api/vision/detect-image?lane=Utara&id_persimpangan=1",
        headers=admin,
        files={"frame": ("frame.jpg", encoded.tobytes(), "image/jpeg")},
    )
    assert annotated.status_code == 200
    assert annotated.headers["content-type"].startswith("image/jpeg")

    dashboard = client.get("/api/monitoring/dashboard", headers=admin).json()
    pilot = next(item for item in dashboard["simpang"] if item["id_persimpangan"] == 1)
    north = next(lane for lane in pilot["jalur"] if lane["arah"] == "Utara")
    assert north["jumlah_kendaraan"] == 1
    assert pilot["jumlah_kendaraan"] >= 1
    assert pilot["counts"]["Utara"] == 1
    assert pilot["snapshots"]["Utara"].startswith("data:image/jpeg;base64,")


def test_vision_upload_uses_base64_when_disk_storage_fails(client, admin, monkeypatch):
    service = YoloVehicleService(model=FakeModel(), confidence=0.15)
    monkeypatch.setattr(vision, "get_yolo_service", lambda: service)
    monkeypatch.setattr(vision, "save_annotated_snapshot", lambda *args, **kwargs: None)

    ok, encoded = cv2.imencode(".jpg", np.zeros((120, 120, 3), dtype=np.uint8))
    assert ok
    response = client.post(
        "/api/vision/detect-image?lane=Utara&id_persimpangan=1",
        headers=admin,
        files={"frame": ("frame.jpg", encoded.tobytes(), "image/jpeg")},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert body["fallback"] == "base64"
    assert body["annotated_image"].startswith("data:image/jpeg;base64,")

    dashboard = client.get("/api/monitoring/dashboard", headers=admin).json()
    pilot = next(item for item in dashboard["simpang"] if item["id_persimpangan"] == 1)
    assert pilot["snapshots"]["Utara"].startswith("data:image/jpeg;base64,")


def test_vision_upload_model_load_failure_returns_informative_error(client, admin, monkeypatch):
    monkeypatch.setattr(
        vision,
        "get_yolo_service",
        lambda: (_ for _ in ()).throw(
            RuntimeError(
                "Model YOLOv8 gagal dimuat dari 'yolov8n.pt'. "
                "Pastikan ultralytics terpasang dan bobot tersedia."
            )
        ),
    )

    ok, encoded = cv2.imencode(".jpg", np.zeros((120, 120, 3), dtype=np.uint8))
    assert ok
    response = client.post(
        "/api/vision/detect-image?lane=Utara&id_persimpangan=1",
        headers=admin,
        files={"frame": ("frame.jpg", encoded.tobytes(), "image/jpeg")},
    )

    assert response.status_code == 503
    assert "Model YOLOv8 gagal dimuat" in response.json()["detail"]


def test_detect_video_returns_annotated_video_url(client, admin, monkeypatch, tmp_path):
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(tmp_path / "uploads"))
    service = YoloVehicleService(model=FakeModel(), confidence=0.15)
    monkeypatch.setattr(vision, "get_yolo_service", lambda: service)

    source_video = tmp_path / "traffic.mp4"
    writer = cv2.VideoWriter(
        str(source_video),
        cv2.VideoWriter_fourcc(*"mp4v"),
        10,
        (120, 120),
    )
    assert writer.isOpened()
    for _ in range(6):
        writer.write(np.zeros((120, 120, 3), dtype=np.uint8))
    writer.release()
    video_bytes = source_video.read_bytes()

    response = client.post(
        "/api/vision/detect-video?lane=Utara&id_persimpangan=1",
        headers=admin,
        files={"video": ("traffic.mp4", video_bytes, "video/mp4")},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["peak"] >= 1
    assert body["counts"]["Utara"] == body["peak"]
    assert body["video_url"].startswith("/static/uploads/")
    assert body["timeline_counts"][0]["time"] == 0
    assert body["timeline_counts"][0]["count"] == 1
    assert body["timeline_counts"][0]["smp"] == 1.0
    assert body["timeline_counts"][0]["class_counts"]["car"] == 1
    assert body["timeline_url"].endswith(".json")
    assert body["duration_seconds"] == 0.6
    assert body["max_duration_seconds"] == 60.0
    assert body["trimmed"] is False
    metadata_path = tmp_path / "uploads" / Path(body["timeline_url"]).name
    with metadata_path.open(encoding="utf-8") as metadata_file:
        assert json.load(metadata_file)["timeline_counts"] == body["timeline_counts"]
    assert body["frames_processed"] == 6


def test_detect_video_rejects_oversized_upload_without_deleting_lane_media(
    client,
    admin,
    monkeypatch,
    tmp_path,
):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(vision, "MAX_VIDEO_UPLOAD_BYTES", 4)
    old_media = upload_dir / "1-Utara-existing-annotated.mp4"
    old_media.write_bytes(b"existing-media")
    _set_lane_preview(1, "Utara", "/static/uploads/1-Utara-existing-annotated.mp4")

    response = client.post(
        "/api/vision/detect-video?lane=Utara&id_persimpangan=1",
        headers=admin,
        files={"video": ("traffic.mp4", b"12345", "video/mp4")},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "Ukuran video maksimal 40 MB."
    assert old_media.read_bytes() == b"existing-media"
    assert list(upload_dir.iterdir()) == [old_media]
    with SessionLocal() as db:
        lane = next(
            item for item in db.get(Persimpangan, 1).jalur
            if item.arah == "Utara"
        )
        assert lane.vision_preview == "/static/uploads/1-Utara-existing-annotated.mp4"


def test_h264_transcode_uses_ffmpeg_and_replaces_output(monkeypatch, tmp_path):
    intermediate = tmp_path / "annotated-intermediate.mp4"
    output = tmp_path / "annotated.mp4"
    intermediate.write_bytes(b"intermediate")
    command_record = {}

    def fake_run(command, **kwargs):
        command_record["command"] = command
        command_record["kwargs"] = kwargs
        with open(command[-1], "wb") as transcoded:
            transcoded.write(b"h264")

    monkeypatch.setattr(yolo_service.subprocess, "run", fake_run)

    yolo_service._transcode_video_h264(intermediate, output)

    command = command_record["command"]
    assert command[0:2] == ["ffmpeg", "-y"]
    assert command[command.index("-vcodec") + 1] == "libx264"
    assert command[command.index("-pix_fmt") + 1] == "yuv420p"
    assert command_record["kwargs"]["check"] is True
    assert output.read_bytes() == b"h264"


def test_video_writer_falls_back_to_ffmpeg_when_avc1_is_unavailable(
    monkeypatch,
    tmp_path,
):
    source = tmp_path / "source.mp4"
    source_writer = cv2.VideoWriter(
        str(source),
        cv2.VideoWriter_fourcc(*"mp4v"),
        10,
        (120, 120),
    )
    assert source_writer.isOpened()
    for _ in range(6):
        source_writer.write(np.zeros((120, 120, 3), dtype=np.uint8))
    source_writer.release()

    upload_dir = tmp_path / "uploads"
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(upload_dir))
    writer_codecs = []

    class FakeWriter:
        def __init__(self, opened):
            self.opened = opened

        def isOpened(self):
            return self.opened

        def release(self):
            pass

        def write(self, frame):
            pass

    def fake_video_writer(path, codec, fps, size):
        writer_codecs.append(codec)
        return FakeWriter(codec != cv2.VideoWriter_fourcc(*"avc1"))

    def fake_run(command, **kwargs):
        with open(command[-1], "wb") as transcoded:
            transcoded.write(b"h264")

    monkeypatch.setattr(cv2, "VideoWriter", fake_video_writer)
    monkeypatch.setattr(yolo_service.subprocess, "run", fake_run)

    result = yolo_service.process_annotated_video(
        source.read_bytes(),
        "traffic.mp4",
        YoloVehicleService(model=FakeModel(), fixed_lane="Utara"),
        "Utara",
    )

    assert writer_codecs == [
        cv2.VideoWriter_fourcc(*"avc1"),
        cv2.VideoWriter_fourcc(*"mp4v"),
    ]
    assert result["frames_processed"] == 6
    assert result["fallback"] is None
    with open(result["video_path"], "rb") as transcoded:
        assert transcoded.read() == b"h264"


def test_yolo_model_load_failure_is_informative(monkeypatch):
    fake_ultralytics = ModuleType("ultralytics")

    class BrokenYOLO:
        def __init__(self, weights):
            raise FileNotFoundError("bobot tidak ditemukan")

    fake_ultralytics.YOLO = BrokenYOLO
    monkeypatch.setitem(sys.modules, "ultralytics", fake_ultralytics)

    try:
        yolo_service.load_model("yolov8n.pt")
    except RuntimeError as error:
        assert "Model YOLOv8 gagal dimuat" in str(error)
        assert "yolov8n.pt" in str(error)
    else:
        raise AssertionError("Model YOLO yang gagal dimuat harus memunculkan RuntimeError")


def _encoded_test_image():
    ok, encoded = cv2.imencode(".jpg", np.zeros((120, 120, 3), dtype=np.uint8))
    assert ok
    return encoded.tobytes()


def _set_lane_preview(intersection_id, lane_name, preview):
    with SessionLocal() as db:
        intersection = db.get(Persimpangan, intersection_id)
        lane = next(lane for lane in intersection.jalur if lane.arah == lane_name)
        lane.vision_preview = preview
        db.commit()


def _install_fake_video_io(monkeypatch, frame_count=6, fps=10.0):
    class FakeCapture:
        def __init__(self):
            self.frames_read = 0

        def isOpened(self):
            return True

        def get(self, property_id):
            return fps

        def read(self):
            if self.frames_read >= frame_count:
                return False, None
            self.frames_read += 1
            return True, np.zeros((32, 32, 3), dtype=np.uint8)

        def release(self):
            pass

    class FakeWriter:
        def __init__(self, path):
            self.path = path

        def isOpened(self):
            return True

        def write(self, frame):
            pass

        def release(self):
            with open(self.path, "wb") as output:
                output.write(b"annotated-video")

    monkeypatch.setattr(cv2, "VideoCapture", lambda path: FakeCapture())
    monkeypatch.setattr(
        cv2,
        "VideoWriter",
        lambda path, codec, output_fps, size: FakeWriter(path),
    )


def _post_test_video(client, admin):
    return client.post(
        "/api/vision/detect-video?lane=Utara&id_persimpangan=1",
        headers=admin,
        files={"video": ("traffic.mp4", b"video-bytes", "video/mp4")},
    )


def _post_test_image(client, admin):
    return client.post(
        "/api/vision/detect-image?lane=Utara&id_persimpangan=1",
        headers=admin,
        files={"frame": ("frame.jpg", _encoded_test_image(), "image/jpeg")},
    )


def test_new_image_replaces_old_lane_upload_and_registration_preview(
    client,
    admin,
    monkeypatch,
    tmp_path,
):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(
        vision,
        "get_yolo_service",
        lambda: YoloVehicleService(model=FakeModel()),
    )
    old_files = [
        upload_dir / "1-Utara-old.jpg",
        upload_dir / "Utara-registration.jpg",
        upload_dir / "Utara-registration.json",
        upload_dir / "2-Utara-other-intersection.jpg",
        upload_dir / "1-Selatan-other-lane.jpg",
    ]
    for path in old_files:
        path.write_bytes(b"old")
    _set_lane_preview(1, "Utara", "/static/uploads/Utara-registration.jpg")

    response = _post_test_image(client, admin)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/jpeg")
    assert not (upload_dir / "1-Utara-old.jpg").exists()
    assert not (upload_dir / "Utara-registration.jpg").exists()
    assert not (upload_dir / "Utara-registration.json").exists()
    assert (upload_dir / "2-Utara-other-intersection.jpg").exists()
    assert (upload_dir / "1-Selatan-other-lane.jpg").exists()
    new_images = list(upload_dir.glob("1-Utara-*.jpg"))
    assert len(new_images) == 1


def test_new_video_replaces_old_video_and_timeline_and_removes_source(
    client,
    admin,
    monkeypatch,
    tmp_path,
):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(
        vision,
        "get_yolo_service",
        lambda: YoloVehicleService(model=FakeModel()),
    )
    _install_fake_video_io(monkeypatch)
    old_files = [
        upload_dir / "1-Utara-old-source.mp4",
        upload_dir / "1-Utara-old-annotated.mp4",
        upload_dir / "1-Utara-old-annotated.json",
        upload_dir / "2-Utara-other-intersection.mp4",
    ]
    for path in old_files:
        path.write_bytes(b"old")

    response = _post_test_video(client, admin)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["video_url"].startswith("/static/uploads/1-Utara-")
    assert body["timeline_url"].endswith(".json")
    assert not any((upload_dir / name).exists() for name in (
        "1-Utara-old-source.mp4",
        "1-Utara-old-annotated.mp4",
        "1-Utara-old-annotated.json",
    ))
    assert (upload_dir / "2-Utara-other-intersection.mp4").exists()
    assert (upload_dir / Path(body["video_url"]).name).exists()
    assert (upload_dir / Path(body["timeline_url"]).name).exists()
    assert not list(upload_dir.glob("*-source.mp4"))


@pytest.mark.parametrize(
    ("old_kind", "new_kind"),
    [("video", "image"), ("image", "video")],
)
def test_replacing_upload_across_media_types_cleans_old_files(
    client,
    admin,
    monkeypatch,
    tmp_path,
    old_kind,
    new_kind,
):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(
        vision,
        "get_yolo_service",
        lambda: YoloVehicleService(model=FakeModel()),
    )
    if old_kind == "video":
        old_names = (
            "1-Utara-prior-source.mp4",
            "1-Utara-prior-annotated.mp4",
            "1-Utara-prior-annotated.json",
        )
    else:
        old_names = ("1-Utara-prior.jpg",)
    for name in old_names:
        (upload_dir / name).write_bytes(b"old")

    if new_kind == "video":
        _install_fake_video_io(monkeypatch)
        response = _post_test_video(client, admin)
    else:
        response = _post_test_image(client, admin)

    assert response.status_code == 200, response.text
    assert all(not (upload_dir / name).exists() for name in old_names)
    if new_kind == "video":
        assert (upload_dir / Path(response.json()["video_url"]).name).exists()
        assert (upload_dir / Path(response.json()["timeline_url"]).name).exists()
    else:
        assert len(list(upload_dir.glob("1-Utara-*.jpg"))) == 1


def test_detect_endpoint_replaces_old_snapshot_after_success(
    client,
    admin,
    monkeypatch,
    tmp_path,
):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(
        vision,
        "get_yolo_service",
        lambda: YoloVehicleService(model=FakeModel()),
    )
    old_file = upload_dir / "1-Utara-old.jpg"
    old_file.write_bytes(b"old")
    ok, encoded = cv2.imencode(".jpg", np.zeros((120, 120, 3), dtype=np.uint8))
    assert ok

    response = client.post(
        "/api/vision/detect",
        headers=admin,
        data={"lane": "Utara", "id_persimpangan": "1"},
        files={"frame": ("frame.jpg", encoded.tobytes(), "image/jpeg")},
    )

    assert response.status_code == 200, response.text
    assert response.json()["annotated_image"].startswith("data:image/jpeg;base64,")
    assert not old_file.exists()
    assert len(list(upload_dir.glob("1-Utara-*.jpg"))) == 1
    with SessionLocal() as db:
        lane = next(lane for lane in db.get(Persimpangan, 1).jalur if lane.arah == "Utara")
        assert lane.vision_preview.startswith("/static/uploads/1-Utara-")


def test_failed_image_inference_preserves_old_lane_uploads(
    client,
    admin,
    monkeypatch,
    tmp_path,
):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(upload_dir))
    old_file = upload_dir / "1-Utara-old.jpg"
    old_file.write_bytes(b"old")
    _set_lane_preview(1, "Utara", "/static/uploads/1-Utara-old.jpg")

    class BrokenModel:
        names = {2: "car"}

        def predict(self, **kwargs):
            raise RuntimeError("model failure")

    monkeypatch.setattr(
        vision,
        "get_yolo_service",
        lambda: YoloVehicleService(model=BrokenModel()),
    )

    response = _post_test_image(client, admin)

    assert response.status_code == 503
    assert old_file.read_bytes() == b"old"
    with SessionLocal() as db:
        lane = next(lane for lane in db.get(Persimpangan, 1).jalur if lane.arah == "Utara")
        assert lane.vision_preview == "/static/uploads/1-Utara-old.jpg"


def test_video_source_is_removed_when_inference_fails(monkeypatch, tmp_path):
    class BrokenModel:
        names = {2: "car"}

        def predict(self, **kwargs):
            raise RuntimeError("model failure")

    with pytest.raises(RuntimeError, match="model failure"):
        _process_video_with_fake_capture(
            monkeypatch,
            tmp_path,
            fps=10.0,
            frame_count=3,
            model=BrokenModel(),
        )

    upload_dir = tmp_path / "uploads"
    assert not list(upload_dir.glob("*-source.mp4"))
    assert not list(upload_dir.glob("*-annotated.mp4"))


def test_cleanup_rejects_preview_path_traversal(monkeypatch, tmp_path):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    outside_file = tmp_path / "outside.jpg"
    outside_file.write_bytes(b"keep")
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(upload_dir))

    yolo_service.cleanup_lane_uploads(
        1,
        "Utara",
        preview_url="/static/uploads/../../outside.jpg",
    )

    assert outside_file.read_bytes() == b"keep"
