"""Orkestrasi siklus pemantauan: sensor -> neuromorfik -> simpan ke database."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta

import json
import os
import time
import math
import copy
import numpy as np
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import (
    AktivitasNeuron, Deteksi, DetailRute, Jalur, KeputusanSinyal,
    KonfigurasiSistem, Persimpangan, RuteDarurat,
)
from app.ml.dataset import WINDOW
from app.ml.predictor import get_predictor
from app.services import corridor_view, green_corridor_service
from app.services.arms import arm_type, effective_bearings, is_numbered, rules_from_jalur
from app.services.neuromorphic import IntersectionEngine, Params
from app.services.sensor_source import CsvSensorSource, SensorOffline, SensorSource, SyntheticSensorSource
from app.core.timeutil import utcnow

PARAM_KEYS = {
    # kunci: (tipe, min, max, keterangan)
    "spike_threshold": (float, 0.05, 1.0, "Ambang batas spike LIF (rasio 0.05-1.0)"),
    "min_green_time": (int, 5, 60, "Durasi hijau minimum (detik)"),
    "max_green_time": (int, 20, 180, "Durasi hijau maksimum (detik)"),
    "amber_duration": (int, 2, 10, "Durasi kuning (detik)"),
}


def load_params(db: Session) -> Params:
    """Ambil nilai parameter terbaru dari KonfigurasiSistem (fallback ke default)."""
    p = Params()
    for key in PARAM_KEYS:
        row = db.scalars(
            select(KonfigurasiSistem)
            .where(KonfigurasiSistem.jenis_parameter == key)
            .order_by(KonfigurasiSistem.waktu_perubahan.desc(), KonfigurasiSistem.id_konfigurasi.desc())
        ).first()
        if row:
            setattr(p, {"min_green_time": "min_green", "max_green_time": "max_green", "amber_duration": "amber"}.get(key, key),
                    PARAM_KEYS[key][0](row.nilai))
    return p


class SensorHub:
    """Menyimpan sumber sensor & engine neuron per persimpangan (state runtime)."""

    def __init__(self):
        self.sources: dict[int, SensorSource] = {}
        self.engines: dict[int, IntersectionEngine] = {}
        self.offline: set[int] = set()
        self.history: dict[int, deque] = {}  # rasio kepadatan per langkah (maks 24), tiap elemen = 4 jalur
        self.last_ts: dict[int, datetime] = {}
        self.last_result: dict[int, dict] = {}  # hasil siklus terakhir per simpang (untuk diagram dashboard)
        self.last_detection: dict[int, dict] = {}
        self.vision_counts: dict[int, dict[str, int]] = {}
        self.vision_smp: dict[int, dict[str, float]] = {}
        self.vision_sources: dict[int, dict[str, str]] = {}
        self.video_timeline_cache: dict[int, dict[str, dict]] = {}
        self.video_cursors: dict[int, dict[str, int]] = {}
        self.video_time: dict[int, dict[str, float]] = {}
        self.phase_states: dict[int, dict] = {}
        self.live_clock = time.monotonic
        self.live_tick_last: dict[int, float] = {}

    def reset(self):
        self.__init__()

    def source_for(self, id_persimpangan: int, arms: list[str] | None = None) -> SensorSource:
        if id_persimpangan not in self.sources:
            # simpang pertama memutar dataset CSV; lainnya data sintetis
            if id_persimpangan == settings.PILOT_INTERSECTION_ID and len(arms or settings.LANE_NAMES) == 4:  # simpang pilot: putar ulang CSV, riwayat 24 jam pertama diisi lebih dulu
                src = CsvSensorSource(start=WINDOW)
                self.history[id_persimpangan] = deque(
                    ([c / settings.MAX_VEHICLES for c in r["counts"]] for r in src.rows[:WINDOW]), maxlen=WINDOW)
                self.last_ts[id_persimpangan] = datetime.strptime(src.rows[WINDOW - 1]["timestamp"], "%Y-%m-%d %H:%M:%S")
            else:
                src = SyntheticSensorSource("NORMAL", arms=arms)
            self.sources[id_persimpangan] = src
        return self.sources[id_persimpangan]

    def push(self, id_persimpangan: int, counts: list[int], ts: datetime | None) -> None:
        """Catat satu langkah (dianggap 1 jam) ke riwayat untuk model prediksi."""
        h = self.history.setdefault(id_persimpangan, deque(maxlen=WINDOW))
        h.append([min(1.0, max(0.0, c / settings.MAX_VEHICLES)) for c in counts])
        self.last_ts[id_persimpangan] = ts or (self.last_ts.get(id_persimpangan, datetime.now()) + timedelta(hours=1))

    def predict(self, id_persimpangan: int):
        """Return (nama_model, rasio[4]) atau None bila model/riwayat belum tersedia."""
        pred, h = get_predictor(), self.history.get(id_persimpangan)
        if pred is None or h is None or len(h) < WINDOW:
            return None
        ts = self.last_ts[id_persimpangan] + timedelta(hours=1)
        return pred.name, pred.predict_next(np.array(h).T, ts)

    def engine_for(self, id_persimpangan: int, n_lanes: int | None = None) -> IntersectionEngine:
        return self.engines.setdefault(id_persimpangan, IntersectionEngine(n_lanes or len(settings.LANE_NAMES)))


hub = SensorHub()


def _corridor_lanes(db: Session, persimpangan: Persimpangan) -> set[int]:
    """Indeks jalur (0..3) pada persimpangan ini yang dilewati rute darurat berstatus Aktif."""
    ids = {j.id_jalur: i for i, j in enumerate(sorted(persimpangan.jalur, key=lambda j: j.id_jalur))}
    rows = db.scalars(
        select(DetailRute.id_jalur)
        .join(RuteDarurat, RuteDarurat.id_rute == DetailRute.id_rute)
        .where(RuteDarurat.status == "Aktif", DetailRute.id_jalur.in_(ids.keys()))
    ).all()
    return {ids[r] for r in rows}


def _vision_timeline_for_lane(
    pid: int,
    lane_name: str,
    preview_url: str | None,
) -> tuple[dict | None, float | None]:
    """Load and cache companion JSON for a local annotated video preview."""
    if not preview_url:
        return None, None
    preview = str(preview_url).strip()
    if not preview.startswith("/static/uploads/") or not preview.lower().endswith(".mp4"):
        return None, None
    upload_dir = (
        Path(os.getenv("VISION_UPLOAD_DIR"))
        if os.getenv("VISION_UPLOAD_DIR")
        else Path(__file__).resolve().parents[1] / "static" / "uploads"
    )
    video_path = upload_dir / Path(preview).name
    timeline_path = video_path.with_suffix(".json")
    if not video_path.is_file() or not timeline_path.is_file():
        return None, None

    cache = hub.video_timeline_cache.setdefault(pid, {})
    current_mtime = timeline_path.stat().st_mtime
    key = f"{timeline_path.resolve()}:{current_mtime}"
    cached = cache.get(lane_name)
    if not cached or cached.get("key") != key:
        try:
            payload = json.loads(timeline_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None, None
        points = payload.get("timeline_counts") if isinstance(payload, dict) else None
        if not isinstance(points, list):
            return None, None
        cache[lane_name] = {"key": key, "points": points}
    return cache[lane_name]["points"], current_mtime


def _active_video_point(points: list[dict], pid: int, lane_name: str) -> dict:
    if not points:
        return {"count": 0, "smp": None}
    cursors = hub.video_cursors.setdefault(pid, {})
    cursor = int(cursors.get(lane_name, 0))
    point = points[cursor % len(points)]
    cursors[lane_name] = cursor + 1
    hub.video_time.setdefault(pid, {})[lane_name] = float(point.get("time", cursor % len(points)))
    return point


def _read_live_snapshot(
    db: Session,
    persimpangan: Persimpangan,
) -> tuple[list[int], list[float] | None, int | None, dict[str, str]]:
    """Read the freshest vehicle/SMP values for a real-time phase tick."""
    jalur = sorted(persimpangan.jalur, key=lambda lane: lane.id_jalur)
    source = hub.source_for(
        persimpangan.id_persimpangan,
        [lane.arah for lane in jalur],
    )
    source_labels = {lane.arah: "synthetic" for lane in jalur}
    hour = datetime.now().hour
    effective_loads: dict[str, float] = {}

    try:
        reading = source.read()
    except SensorOffline:
        raise
    counts = list(reading.get("counts", [0] * len(jalur)))
    hour = int(reading.get("hour", hour))
    if isinstance(source, CsvSensorSource):
        source_labels = {lane.arah: "csv" for lane in jalur}
    elif isinstance(source, SyntheticSensorSource):
        source_labels = {lane.arah: "synthetic" for lane in jalur}

    for lane_index, lane in enumerate(jalur):
        preview = lane.vision_preview
        if preview and str(preview).startswith("/static/uploads/") and str(preview).lower().endswith(".mp4"):
            points, _ = _vision_timeline_for_lane(
                persimpangan.id_persimpangan,
                lane.arah,
                preview,
            )
            if points:
                point = _active_video_point(
                    points,
                    persimpangan.id_persimpangan,
                    lane.arah,
                )
                counts[lane_index] = max(0, int(point.get("count", 0)))
                source_labels[lane.arah] = "vision_video"
                if point.get("smp") is not None:
                    effective_loads[lane.arah] = float(point["smp"])
        elif preview:
            counts[lane_index] = int(
                hub.vision_counts.get(persimpangan.id_persimpangan, {}).get(lane.arah, 0)
            )
            source_labels[lane.arah] = "vision_image"
            smp = hub.vision_smp.get(persimpangan.id_persimpangan, {}).get(lane.arah)
            if smp is not None:
                effective_loads[lane.arah] = float(smp)

    hub.vision_sources[persimpangan.id_persimpangan] = dict(source_labels)
    effective_list = [
        effective_loads.get(lane.arah, float(counts[index]))
        for index, lane in enumerate(jalur)
    ] if effective_loads else None
    if len(counts) != len(jalur):
        counts = (counts + [0] * len(jalur))[:len(jalur)]
    return counts, effective_list, hour, source_labels


def _sync_phase_from_result(
    persimpangan: Persimpangan,
    result: dict,
    now: float | None = None,
    yellow_duration: float = 3,
) -> dict:
    """Initialize or replace the real-time phase lock after a discrete LIF decision."""
    pid = persimpangan.id_persimpangan
    active_lane = next(
        (
            lane["arah"]
            for lane in result.get("lanes", [])
            if lane.get("signal") == "HIJAU"
        ),
        None,
    )
    phase = {
        "active_lane": active_lane,
        "phase_state": "HIJAU" if active_lane else "KUNING",
        "phase_duration": 10,
        "phase_started_at": float(hub.live_clock() if now is None else now),
        "yellow_duration": yellow_duration,
        "mode_operasi": result.get("mode_operasi", "FAIL_SAFE" if result.get("fail_safe_active") else "ADAPTIF_AI"),
        "locked_result": result,
    }
    if active_lane:
        active_result = next(
            lane for lane in result["lanes"] if lane.get("arah") == active_lane
        )
        phase["phase_duration"] = max(
            10,
            min(60, int(active_result.get("durasi", active_result.get("duration", 10)))),
        )
    hub.phase_states[pid] = phase
    return phase


def run_cycle(
    db: Session,
    persimpangan: Persimpangan,
    counts: list[int] | None = None,
    hour: int | None = None,
    effective_loads: list[float] | None = None,
) -> dict | None:
    """
    Jalankan satu siklus untuk satu persimpangan.
    Return None jika sensor offline (dan tandai persimpangan offline di hub).
    """
    ts = None
    jalur = sorted(persimpangan.jalur, key=lambda j: j.id_jalur)
    source = hub.source_for(persimpangan.id_persimpangan, [j.arah for j in jalur])  # juga menyiapkan riwayat awal simpang pilot
    source_labels = {j.arah: "synthetic" for j in jalur}
    if counts is None:
        try:
            reading = source.read()
        except SensorOffline:
            hub.offline.add(persimpangan.id_persimpangan)
            return None
        counts = list(reading["counts"])
        hour = reading["hour"] if hour is None else hour
        if reading.get("timestamp"):
            ts = datetime.strptime(reading["timestamp"], "%Y-%m-%d %H:%M:%S")
        if isinstance(source, CsvSensorSource):
            source_labels = {j.arah: "csv" for j in jalur}
        elif isinstance(source, SyntheticSensorSource):
            source_labels = {j.arah: "synthetic" for j in jalur}

        # Vision feed overrides only the matching lane. Sensor offline still wins
        # before any fallback or vision source is applied.
        vision_loads: dict[str, float] = {}
        for lane in jalur:
            preview = lane.vision_preview
            lane_name = lane.arah
            if preview and str(preview).startswith("/static/uploads/") and str(preview).lower().endswith(".mp4"):
                points, _ = _vision_timeline_for_lane(
                    persimpangan.id_persimpangan,
                    lane_name,
                    preview,
                )
                if points:
                    point = _active_video_point(points, persimpangan.id_persimpangan, lane_name)
                    lane_count = max(0, int(point.get("count", 0)))
                    counts[jalur.index(lane)] = lane_count
                    source_labels[lane_name] = "vision_video"
                    if point.get("smp") is not None:
                        vision_loads[lane_name] = float(point["smp"])
                    else:
                        vision_loads[lane_name] = float(lane_count)
            elif preview:
                cached = hub.vision_counts.get(persimpangan.id_persimpangan, {})
                lane_count = int(cached.get(lane_name, 0))
                counts[jalur.index(lane)] = lane_count
                source_labels[lane_name] = "vision_image"
                smp_cache = hub.vision_smp.get(persimpangan.id_persimpangan, {})
                if lane_name in smp_cache:
                    vision_loads[lane_name] = float(smp_cache[lane_name])

        if vision_loads:
            effective_loads = [
                vision_loads.get(lane.arah, float(counts[i]))
                for i, lane in enumerate(jalur)
            ]
        hub.vision_sources[persimpangan.id_persimpangan] = dict(source_labels)
    hub.offline.discard(persimpangan.id_persimpangan)
    hour = datetime.now().hour if hour is None else hour

    if len(counts) != len(jalur):
        raise ValueError(f"counts harus berisi {len(jalur)} nilai (satu per lengan)")
    hub.push(persimpangan.id_persimpangan, counts, ts)
    forecast = hub.predict(persimpangan.id_persimpangan)
    params = load_params(db)
    result = hub.engine_for(persimpangan.id_persimpangan, len(jalur)).step(
        counts, hour, params, _corridor_lanes(db, persimpangan),
        predicted=None if forecast is None else [float(x) for x in forecast[1]],
        effective_loads=effective_loads,
    )
    result["prediction_model"] = None if forecast is None else forecast[0]
    result["mode_operasi"] = "KORIDOR_DARURAT" if result["corridor_active"] else "ADAPTIF_AI"
    now = utcnow()
    for lane in result["lanes"]:
        j = jalur[lane["lane_index"]]
        lane["id_jalur"], lane["arah"] = j.id_jalur, j.arah
        lane["sinyal"] = lane["signal"]
        lane["durasi"] = lane["duration"]
        lane["durasi_kuning"] = lane.get("durasi_kuning", load_params(db).amber)
        lane["alasan"] = lane["reason"]
        lane["status_spike"] = lane["spike"]
        lane["peringkat"] = lane["priority_rank"]
        lane["sumber_data"] = hub.vision_sources.get(
            persimpangan.id_persimpangan,
            {},
        ).get(j.arah, "csv" if isinstance(source, CsvSensorSource) else "synthetic")
        lane["video_time"] = (
            hub.video_time.get(persimpangan.id_persimpangan, {}).get(j.arah)
            if lane["sumber_data"] == "vision_video"
            else None
        )
        lane["mode_operasi"] = (
            "KORIDOR_DARURAT" if result["corridor_active"] else "ADAPTIF_AI"
        )
        db.add(Deteksi(id_jalur=j.id_jalur, waktu_deteksi=now, jumlah_kendaraan=lane["vehicle_count"]))
        db.add(AktivitasNeuron(id_jalur=j.id_jalur, waktu=now, membrane_potential=lane["membrane_potential"],
                               status_spike=lane["spike"], threshold=lane["threshold"]))
        db.add(KeputusanSinyal(id_jalur=j.id_jalur, waktu_keputusan=now, warna_sinyal=lane["signal"],
                               durasi_detik=lane["duration"]))
    db.commit()
    result["id_persimpangan"] = persimpangan.id_persimpangan
    _sync_phase_from_result(persimpangan, result, yellow_duration=params.amber)
    hub.last_result[persimpangan.id_persimpangan] = result
    return result


def record_vision_detection(
    db: Session,
    persimpangan: Persimpangan,
    lane_name: str,
    vehicle_count: int,
    detection_result: dict | None = None,
) -> dict:
    """Persist one YOLO lane count and run the LIF controller for the intersection."""
    jalur = sorted(persimpangan.jalur, key=lambda lane: lane.id_jalur)
    lane_index = next((index for index, lane in enumerate(jalur) if lane.arah == lane_name), None)
    if lane_index is None:
        raise ValueError(f"Lajur tidak ditemukan pada persimpangan: {lane_name}")

    counts = []
    for lane in jalur:
        latest = db.scalar(
            select(Deteksi.jumlah_kendaraan)
            .where(Deteksi.id_jalur == lane.id_jalur)
            .order_by(Deteksi.waktu_deteksi.desc(), Deteksi.id_deteksi.desc())
            .limit(1)
        )
        counts.append(int(latest or 0))
    counts[lane_index] = max(0, int(vehicle_count))
    if detection_result is not None:
        hub.vision_sources.setdefault(
            persimpangan.id_persimpangan,
            {},
        )[lane_name] = "vision_image"
        if detection_result.get("smp") is not None:
            hub.vision_smp.setdefault(
                persimpangan.id_persimpangan,
                {lane.arah: 0.0 for lane in jalur},
            )[lane_name] = float(detection_result["smp"])
    effective_loads = None
    if detection_result is not None and detection_result.get("smp") is not None:
        effective_loads = [float(count) for count in counts]
        effective_loads[lane_index] = float(detection_result["smp"])
    result = run_cycle(
        db,
        persimpangan,
        counts=counts,
        effective_loads=effective_loads,
    )
    if result is None:
        raise RuntimeError("Siklus LIF gagal dijalankan setelah deteksi vision.")
    if detection_result is not None:
        detections = detection_result.get("detections", [])
        supplied_counts = detection_result.get("counts")
        if isinstance(supplied_counts, dict):
            result_counts = {
                lane.arah: max(
                    0,
                    int(supplied_counts.get(lane.arah, 0)),
                )
                for lane in jalur
            }
        else:
            result_counts = {
                lane.arah: sum(
                    1 for detection in detections
                    if detection.get("lane") == lane.arah
                )
                for lane in jalur
            }
        existing_vision_counts = hub.vision_counts.setdefault(
            persimpangan.id_persimpangan,
            {lane.arah: 0 for lane in jalur},
        )
        existing_vision_counts[lane_name] = result_counts.get(lane_name, 0)
        smp_total = detection_result.get("smp")
        if smp_total is not None:
            existing_vision_smp = hub.vision_smp.setdefault(
                persimpangan.id_persimpangan,
                {lane.arah: 0.0 for lane in jalur},
            )
            existing_vision_smp[lane_name] = float(smp_total)
        hub.vision_sources.setdefault(
            persimpangan.id_persimpangan,
            {},
        )[lane_name] = "vision_image"
        hub.last_detection[persimpangan.id_persimpangan] = {
            "total": len(detections),
            "counts": dict(existing_vision_counts),
            "detections": detections,
        }
        for lane_result in result["lanes"]:
            if lane_result["lane_index"] == lane_index:
                lane_result["sumber_data"] = "vision_image"
                lane_result["smp_load"] = (
                    float(smp_total) if smp_total is not None else lane_result.get("smp_load")
                )
    return result


def run_failsafe_cycle(db: Session, persimpangan: Persimpangan, fixed_green: int | None = None) -> dict:
    """
    Eksekusi satu siklus mode Fail-Safe untuk persimpangan saat sensor offline.
    Menerapkan fixed-timer konvensional bergilir dan mencatat keputusan sinyal
    ke database operasional agar pengontrol lampu lalu lintas lapangan tetap
    menerima instruksi sinyal yang aman (Interlocking Safety per SRS 5.2).
    """
    jalur = sorted(persimpangan.jalur, key=lambda j: j.id_jalur)
    hub.offline.add(persimpangan.id_persimpangan)
    engine = hub.engine_for(persimpangan.id_persimpangan, len(jalur))
    params = load_params(db)

    result = engine.fail_safe_step(params, fixed_green=fixed_green)
    now = utcnow()

    for lane in result["lanes"]:
        j = jalur[lane["lane_index"]]
        lane["id_jalur"], lane["arah"] = j.id_jalur, j.arah
        lane["sinyal"] = lane["signal"]
        lane["durasi"] = lane["duration"]
        lane["durasi_kuning"] = lane.get("durasi_kuning", params.amber)
        lane["alasan"] = lane["reason"]
        lane["status_spike"] = False
        lane["peringkat"] = lane["priority_rank"]
        lane["wait_cycles"] = lane.get("wait_cycles", 0)
        lane["mode_operasi"] = "FAIL_SAFE"
        lane["sumber_data"] = "fail_safe"
        lane["video_time"] = None
        db.add(Deteksi(id_jalur=j.id_jalur, waktu_deteksi=now, jumlah_kendaraan=0))
        db.add(AktivitasNeuron(id_jalur=j.id_jalur, waktu=now, membrane_potential=lane["membrane_potential"],
                              status_spike=False, threshold=lane["threshold"]))
        db.add(KeputusanSinyal(id_jalur=j.id_jalur, waktu_keputusan=now, warna_sinyal=lane["signal"],
                              durasi_detik=lane["duration"]))

    db.commit()
    result["id_persimpangan"] = persimpangan.id_persimpangan
    result["mode_operasi"] = "FAIL_SAFE"
    _sync_phase_from_result(persimpangan, result, yellow_duration=params.amber)
    hub.last_result[persimpangan.id_persimpangan] = result
    return result


def _apply_dynamic_counts(
    persimpangan: Persimpangan,
    result: dict,
    counts: list[int],
    effective_loads: list[float] | None,
    source_labels: dict[str, str],
) -> dict:
    """Update only live vehicle fields while preserving the active phase decision."""
    updated = copy.deepcopy(result)
    jalur = sorted(persimpangan.jalur, key=lambda lane: lane.id_jalur)
    for lane_index, lane in enumerate(jalur):
        for lane_result in updated.get("lanes", []):
            if lane_result.get("lane_index") == lane_index:
                lane_result["vehicle_count"] = int(counts[lane_index])
                lane_result["sinyal"] = lane_result.get("signal", lane_result.get("sinyal"))
                lane_result["durasi"] = lane_result.get("duration", lane_result.get("durasi"))
                lane_result["sumber_data"] = source_labels.get(lane.arah, lane_result.get("sumber_data"))
                lane_result["video_time"] = (
                    hub.video_time.get(persimpangan.id_persimpangan, {}).get(lane.arah)
                    if lane_result["sumber_data"] == "vision_video"
                    else None
                )
                if effective_loads is not None:
                    lane_result["smp_load"] = float(effective_loads[lane_index])
    hub.last_result[persimpangan.id_persimpangan] = updated
    return updated


def tick_live_cycle(
    db: Session,
    persimpangan: Persimpangan,
    now: float | None = None,
) -> dict | None:
    """
    Advance real-time phase countdown while refreshing live vehicle/SMP data.
    Calls the discrete LIF engine only at phase boundaries or preemption.
    """
    pid = persimpangan.id_persimpangan
    params = load_params(db)
    clock_now = float(hub.live_clock() if now is None else now)
    last_tick = hub.live_tick_last.get(pid)
    if last_tick is not None and clock_now - last_tick < 0.8:
        return hub.last_result.get(pid)
    hub.live_tick_last[pid] = clock_now

    try:
        counts, effective_loads, hour, source_labels = _read_live_snapshot(db, persimpangan)
        hub.offline.discard(pid)
    except SensorOffline:
        hub.offline.add(pid)
        if pid not in hub.phase_states or hub.phase_states[pid].get("mode_operasi") != "FAIL_SAFE":
            result = run_failsafe_cycle(db, persimpangan, fixed_green=params.min_green)
            if result:
                hub.phase_states[pid] = {
                    "active_lane": next(
                        (lane["arah"] for lane in result["lanes"] if lane["signal"] == "HIJAU"),
                        None,
                    ),
                    "phase_state": "HIJAU",
                    "phase_duration": int(params.min_green),
                    "phase_started_at": clock_now,
                    "yellow_duration": int(params.amber),
                    "mode_operasi": "FAIL_SAFE",
                    "locked_result": result,
                }
            return result
        state = hub.phase_states[pid]
        elapsed = max(0.0, clock_now - state["phase_started_at"])
        if elapsed >= state["phase_duration"]:
            result = run_failsafe_cycle(db, persimpangan, fixed_green=params.min_green)
            if result:
                active_lane = next(
                    (lane["arah"] for lane in result["lanes"] if lane["signal"] == "HIJAU"),
                    None,
                )
                state.update({
                    "active_lane": active_lane,
                    "phase_state": "HIJAU",
                    "phase_duration": int(params.min_green),
                    "phase_started_at": clock_now,
                    "yellow_duration": int(params.amber),
                    "locked_result": result,
                })
            return result
        result = copy.deepcopy(hub.last_result.get(pid) or {"lanes": []})
        hub.last_result[pid] = result
        return result

    state = hub.phase_states.get(pid)
    if state is None:
        result = run_cycle(
            db,
            persimpangan,
            counts=counts,
            hour=hour,
            effective_loads=effective_loads,
        )
        return result

    corridor = _corridor_lanes(db, persimpangan)
    corridor_names = {
        lane.arah
        for lane in sorted(persimpangan.jalur, key=lambda lane: lane.id_jalur)
        if sorted(persimpangan.jalur, key=lambda lane: lane.id_jalur).index(lane) in corridor
    }
    active_lane = state.get("active_lane")
    if corridor_names and active_lane not in corridor_names:
        result = run_cycle(
            db,
            persimpangan,
            counts=counts,
            hour=hour,
            effective_loads=effective_loads,
        )
        return result

    result = _apply_dynamic_counts(
        persimpangan,
        state["locked_result"],
        counts,
        effective_loads,
        source_labels,
    )
    elapsed = max(0.0, clock_now - float(state["phase_started_at"]))
    state["_last_elapsed"] = elapsed

    if state["phase_state"] == "HIJAU":
        if elapsed >= float(state["phase_duration"]):
            state.update({
                "phase_state": "KUNING",
                "phase_duration": int(params.amber),
                "phase_started_at": clock_now,
                "yellow_duration": int(params.amber),
            })
            result = copy.deepcopy(result)
            for lane in result.get("lanes", []):
                if lane.get("arah") == active_lane:
                    lane["sinyal"] = "MERAH"
                    lane["fase_sinyal"] = "KUNING"
            state["locked_result"] = result
            hub.last_result[pid] = result
            return result

        jalur = sorted(persimpangan.jalur, key=lambda lane: lane.id_jalur)
        lane_by_name = {lane.arah: lane for lane in jalur}
        active_index = next(
            (
                index
                for index, lane in enumerate(jalur)
                if lane.arah == active_lane
            ),
            None,
        )
        active_count = counts[active_index] if active_index is not None else 0
        waiting_other = any(
            index != active_index and count > 0
            for index, count in enumerate(counts)
        )
        if (
            elapsed >= float(params.min_green)
            and active_count == 0
            and waiting_other
            and not corridor
        ):
            state.update({
                "phase_state": "KUNING",
                "phase_duration": int(params.amber),
                "phase_started_at": clock_now,
                "yellow_duration": int(params.amber),
            })
            for lane in result.get("lanes", []):
                if lane.get("arah") == active_lane:
                    lane["sinyal"] = "MERAH"
                    lane["fase_sinyal"] = "KUNING"
            state["locked_result"] = result
            hub.last_result[pid] = result
        return result

    if elapsed >= float(state["phase_duration"]):
        result = run_cycle(
            db,
            persimpangan,
            counts=counts,
            hour=hour,
            effective_loads=effective_loads,
        )
        return result
    return result


def get_failsafe_status(db: Session) -> dict:
    """Status mode operasi seluruh persimpangan: ADAPTIF_AI vs FAIL_SAFE."""
    persimpangans = db.scalars(select(Persimpangan).order_by(Persimpangan.id_persimpangan)).all()
    items = []
    for p in persimpangans:
        is_offline = p.id_persimpangan in hub.offline
        mode = "FAIL_SAFE" if is_offline else "ADAPTIF_AI"
        items.append({
            "id_persimpangan": p.id_persimpangan,
            "nama_lokasi": p.nama_lokasi,
            "mode_operasi": mode,
            "sensor_offline": is_offline,
            "deskripsi_mode": (
                "Mode Fail-Safe: Fallback fixed-timer konvensional aktif (Sensor Offline)"
                if is_offline
                else "Mode Adaptif: Logika AI Neuromorfik LIF aktif"
            ),
        })
    return {
        "total_persimpangan": len(items),
        "persimpangan_adaptif": sum(1 for i in items if i["mode_operasi"] == "ADAPTIF_AI"),
        "persimpangan_failsafe": sum(1 for i in items if i["mode_operasi"] == "FAIL_SAFE"),
        "status": items,
    }


def status_label(max_count: int) -> str:
    ratio = max_count / settings.MAX_VEHICLES
    if ratio >= settings.EMERGENCY_RATIO:
        return "Kritis"
    return "Padat" if ratio >= 0.5 else "Lancar"


def _source_summary(lanes: list[dict]) -> dict:
    sources = {}
    for lane in lanes:
        source = lane.get("sumber_data") or "synthetic"
        sources[source] = sources.get(source, 0) + 1
    return sources


def _detail(res: dict | None, offline: bool) -> dict:
    """Rincian per jalur dari siklus terakhir (None bila belum ada siklus sejak server menyala)."""
    if not res:
        return {"jalur": [], "periode": None, "siklus": None, "ambang": None, "koridor_aktif": False,
                "jalur_terpadat": None, "densitas_maks_pct": None, "model_prediksi": None,
                "prediksi_maks_pct": None, "jumlah_spike": 0, "status_algoritma": None, "data_usang": offline,
                "mode_operasi": "FAIL_SAFE" if offline else "ADAPTIF_AI", "sumber_aktif": {}}
    lanes = [{
        "arah": l["arah"], "jumlah_kendaraan": l["vehicle_count"],
        "densitas_pct": round(100 * l["vehicle_count"] / settings.MAX_VEHICLES),
        "sinyal": l["signal"], "durasi": l["duration"],
        "durasi_kuning": l.get("durasi_kuning"),
        "spike": l["spike"], "status_spike": l["spike"],
        "membrane_potential": l["membrane_potential"], "peringkat": l["priority_rank"],
        "prediksi_rasio": l["predicted_ratio"], "alasan": l["reason"],
        "wait_cycles": l.get("wait_cycles", 0),
        "smp_load": l.get("smp_load"),
        "sumber_data": l.get("sumber_data", "synthetic"),
        "video_time": l.get("video_time"),
        "threshold": l.get("threshold"),
        "skor": l.get("skor", l.get("priority_score")),
        "mode_operasi": l.get("mode_operasi", "ADAPTIF_AI"),
    } for l in res["lanes"]]
    top = max(lanes, key=lambda x: x["jumlah_kendaraan"])
    preds = [l["prediksi_rasio"] for l in lanes if l["prediksi_rasio"] is not None]
    n_spike = sum(1 for l in lanes if l["spike"])
    if offline:
        algo = "Sensor Offline"
    elif res["corridor_active"]:
        algo = "Koridor hijau aktif"
    else:
        algo = f"LIF adaptif · {n_spike} spike"
    return {"jalur": lanes, "periode": res["period"], "siklus": res["cycle"], "ambang": res["threshold"],
            "koridor_aktif": res["corridor_active"], "jalur_terpadat": {"arah": top["arah"], "jumlah": top["jumlah_kendaraan"]},
            "densitas_maks_pct": top["densitas_pct"], "model_prediksi": res.get("prediction_model"),
            "prediksi_maks_pct": round(100 * max(preds)) if preds else None, "jumlah_spike": n_spike,
            "status_algoritma": algo, "data_usang": offline,
            "mode_operasi": res.get("mode_operasi", "FAIL_SAFE" if offline else "ADAPTIF_AI"),
            "sumber_aktif": _source_summary(lanes)}


def dashboard(db: Session) -> dict:
    """Ringkasan untuk halaman Pantau Kondisi Lalu Lintas."""
    items, alerts = [], []
    for p in db.scalars(select(Persimpangan).order_by(Persimpangan.id_persimpangan)).all():
        lane_ids = [j.id_jalur for j in p.jalur]
        latest = db.scalar(select(func.max(Deteksi.waktu_deteksi)).where(Deteksi.id_jalur.in_(lane_ids))) if lane_ids else None
        counts = []
        if latest:
            counts = [c for (c,) in db.execute(
                select(Deteksi.jumlah_kendaraan).where(Deteksi.id_jalur.in_(lane_ids), Deteksi.waktu_deteksi == latest)
            ).all()]
        arms_sorted = [j.arah for j in sorted(p.jalur, key=lambda j: j.id_jalur)]
        feed_arms = arms_sorted if is_numbered(arms_sorted) else settings.LANE_NAMES
        offline = p.id_persimpangan in hub.offline
        label = "Sensor Offline" if offline else (status_label(max(counts)) if counts else "Belum ada data")
        ts = hub.last_ts.get(p.id_persimpangan)
        item = {
            "id_persimpangan": p.id_persimpangan, "nama_lokasi": p.nama_lokasi, "status": label,
            "jumlah_lengan": len(p.jalur), "tipe": arm_type([j.arah for j in sorted(p.jalur, key=lambda j: j.id_jalur)]),
            "arah_lengan": [j.arah for j in sorted(p.jalur, key=lambda j: j.id_jalur)],
            "bearing": effective_bearings(arms_sorted, {j.arah: j.bearing for j in p.jalur}),
            "garis_lengan": {j.arah: json.loads(j.path) for j in p.jalur if j.path},
            "aturan_lengan": rules_from_jalur(sorted(p.jalur, key=lambda j: j.id_jalur)),
            "jumlah_kendaraan": sum(counts), "sensor_offline": offline,
            "kapasitas_jalur": settings.MAX_VEHICLES,
            "vision_feeds": [{
                "arah": arah,
                "preview": next((lane.vision_preview for lane in p.jalur if lane.arah == arah), None),
            } for arah in feed_arms],
            "snapshots": {arah: next((lane.vision_preview for lane in p.jalur if lane.arah == arah), None)
                          for arah in feed_arms},
            "latitude": p.latitude, "longitude": p.longitude,
            "terakhir_diperbarui": latest.isoformat() if latest else None,
            "waktu_data": ts.isoformat() if ts else None,
        }
        item.update(_detail(hub.last_result.get(p.id_persimpangan), offline))
        phase = hub.phase_states.get(p.id_persimpangan)
        if phase:
            elapsed = (
                float(phase["_last_elapsed"])
                if "_last_elapsed" in phase
                else max(0.0, float(hub.live_clock()) - float(phase["phase_started_at"]))
            )
            duration = int(phase["phase_duration"])
            remaining = max(0, math.ceil(duration - elapsed))
            active_lane = phase.get("active_lane")
            for lane in item["jalur"]:
                is_active = lane["arah"] == active_lane
                lane["fase_sinyal"] = (
                    phase["phase_state"] if is_active else "MERAH"
                )
                lane["sisa_detik"] = remaining if is_active else 0
                lane["durasi_fase"] = duration if is_active else 0
            item["lajur_aktif"] = active_lane
            item["fase_aktif"] = phase["phase_state"]
            item["sisa_detik_fase"] = remaining
            item["durasi_fase_aktif"] = duration
        else:
            for lane in item["jalur"]:
                lane.setdefault("fase_sinyal", lane["sinyal"])
                lane.setdefault("sisa_detik", 0)
                lane.setdefault("durasi_fase", lane["durasi"])
            item.setdefault("lajur_aktif", None)
            item.setdefault("fase_aktif", "HIJAU")
            item.setdefault("sisa_detik_fase", 0)
            item.setdefault("durasi_fase_aktif", 0)
        item["detection_result"] = hub.last_detection.get(p.id_persimpangan)
        vision_counts = hub.vision_counts.get(p.id_persimpangan)
        item["counts"] = (
            dict(vision_counts)
            if vision_counts
            else {lane.arah: 0 for lane in p.jalur}
        )
        items.append(item)
        if label == "Kritis":
            alerts.append(p.nama_lokasi)
    any_offline = any(i["sensor_offline"] for i in items)
    corridors = corridor_view.build(green_corridor_service.ACTIVE_CORRIDORS, items)
    corridor_view.annotate(items, corridors)
    pred = get_predictor()
    pilot = next((i for i in items if i["id_persimpangan"] == settings.PILOT_INTERSECTION_ID), None)
    return {
        "diperbarui": utcnow().isoformat(),
        "waktu_data": pilot["waktu_data"] if pilot else None,
        "simpang": items,
        "koridor_hijau": corridors,
        "congestion_alert": bool(alerts),
        "pesan_alert": f"Peringatan: Kemacetan Terdeteksi di Persimpangan {', '.join(alerts)}" if alerts else None,
        "pesan_sensor": "Data pemantauan tidak tersedia untuk beberapa simpang." if any_offline else None,
        "total_kendaraan": sum(i["jumlah_kendaraan"] for i in items),
        "kapasitas_jalur": settings.MAX_VEHICLES,
        "ambang_peringatan_dini_pct": round(100 * pred.congestion_ratio) if pred else None,
    }


def congestion_by_name(db: Session) -> dict[str, float]:
    """Faktor kepadatan 0..1 per nama persimpangan (dipakai bobot Dijkstra)."""
    out = {}
    for item in dashboard(db)["simpang"]:
        if item["jumlah_kendaraan"]:
            out[item["nama_lokasi"]] = min(1.0, item["jumlah_kendaraan"] / (settings.MAX_VEHICLES * max(1, item["jumlah_lengan"])))
    return out


def prediction_payload(persimpangan: Persimpangan) -> dict:
    """Prediksi kepadatan jam berikutnya untuk satu persimpangan (tanpa menjalankan siklus)."""
    pred, h = get_predictor(), hub.history.get(persimpangan.id_persimpangan)
    n = len(h) if h else 0
    if pred is None:
        return {"tersedia": False, "alasan": "Model prediksi belum tersedia. Jalankan: python scripts/train_models.py"}
    forecast = hub.predict(persimpangan.id_persimpangan)
    if forecast is None:
        return {"tersedia": False, "alasan": "Riwayat belum cukup.", "riwayat": n, "dibutuhkan": WINDOW}
    name, ratios = forecast
    jalur = sorted(persimpangan.jalur, key=lambda j: j.id_jalur)
    lanes = [{"arah": j.arah, "prediksi_rasio": round(float(r), 3),
              "prediksi_kendaraan": round(float(r) * settings.MAX_VEHICLES),
              "peringatan_dini": bool(r >= pred.congestion_ratio)} for j, r in zip(jalur, ratios)]
    return {"tersedia": True, "model": name, "untuk_waktu": (hub.last_ts[persimpangan.id_persimpangan] + timedelta(hours=1)).isoformat(),
            "ambang_padat_rasio": pred.congestion_ratio, "jalur": lanes,
            "ada_peringatan_dini": any(l["peringatan_dini"] for l in lanes)}
