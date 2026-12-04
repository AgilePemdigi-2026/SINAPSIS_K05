"""Fitur Pantau Kondisi Lalu Lintas."""
import json
from pathlib import Path

from app.services import monitoring_service as svc
from app.services.sensor_source import CsvSensorSource, OfflineSensorSource


def test_dashboard_after_refresh(client, petugas):
    r = client.post("/api/monitoring/refresh", headers=petugas)
    assert r.status_code == 200
    d = r.json()
    assert d["pesan"] == "Data lalu lintas berhasil dimuat ulang."
    assert len(d["simpang"]) == 5 and all(s["jumlah_kendaraan"] > 0 for s in d["simpang"])


def test_congestion_alert_when_critical(client, admin):
    client.post("/api/monitoring/cycle", headers=admin, json={"id_persimpangan": 1, "vehicle_counts": [19, 3, 3, 3]})
    d = client.get("/api/monitoring/dashboard", headers=admin).json()
    assert d["congestion_alert"] is True
    assert d["pesan_alert"].startswith("Peringatan: Kemacetan Terdeteksi di Persimpangan Simpang Gubeng")


def test_sensor_offline_and_recovery(client, admin):
    svc.hub.sources[2] = OfflineSensorSource()
    d = client.post("/api/monitoring/refresh", headers=admin).json()
    offline = [s for s in d["simpang"] if s["status"] == "Sensor Offline"]
    assert len(offline) == 1 and offline[0]["id_persimpangan"] == 2
    assert d["pesan_sensor"] == "Data pemantauan tidak tersedia untuk beberapa simpang."
    # sensor pulih -> Refresh Data kembali normal
    from app.services.sensor_source import SyntheticSensorSource
    svc.hub.sources[2] = SyntheticSensorSource("NORMAL", seed=1)
    d = client.post("/api/monitoring/refresh", headers=admin).json()
    assert d["pesan_sensor"] is None


def test_manual_cycle_validation_and_persistence(client, admin):
    bad = client.post("/api/monitoring/cycle", headers=admin, json={"id_persimpangan": 1, "vehicle_counts": [1, 2]})
    assert bad.status_code == 422
    ok = client.post("/api/monitoring/cycle", headers=admin, json={"id_persimpangan": 1, "vehicle_counts": [12, 5, 8, 3], "simulated_hour": 20})
    assert ok.status_code == 200 and ok.json()["period"] == "JAM SIBUK"
    h = client.get("/api/monitoring/history/1", headers=admin).json()
    assert len(h["deteksi"]) == 4 and len(h["keputusan"]) == 4


def test_csv_source_maps_four_junctions():
    src = CsvSensorSource()
    r = src.read()
    assert len(r["counts"]) == 4 and all(0 <= c <= 20 for c in r["counts"]) and 0 <= r["hour"] <= 23


def test_refresh_reads_video_timeline_metadata_for_active_lane(client, admin, monkeypatch, tmp_path):
    from app.core.database import SessionLocal
    from app.models import Persimpangan

    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setenv("VISION_UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(
        svc,
        "_upload_dir",
        lambda: upload_dir,
        raising=False,
    )
    video = upload_dir / "1-Utara-test-annotated.mp4"
    timeline = upload_dir / "1-Utara-test-annotated.json"
    video.write_bytes(b"video")
    timeline.write_text(
        json.dumps({"timeline_counts": [
            {"time": 0, "count": 2, "smp": 2.0},
            {"time": 1, "count": 9, "smp": 9.0},
        ]}),
        encoding="utf-8",
    )
    with SessionLocal() as db:
        p = db.get(Persimpangan, 1)
        lane = next(l for l in p.jalur if l.arah == "Utara")
        lane.vision_preview = "/static/uploads/" + video.name
        db.commit()
        first = svc.run_cycle(db, p)
    assert first["lanes"][0]["vehicle_count"] == 2
    assert first["lanes"][0]["smp_load"] == 2.0
    assert first["lanes"][0]["sumber_data"] == "vision_video"


def test_live_phase_lock_counts_down_without_changing_active_lane(client, admin, monkeypatch):
    from app.core.database import SessionLocal
    from app.models import Persimpangan

    monkeypatch.setattr(svc.hub, "live_clock", lambda: 0.0)
    with SessionLocal() as db:
        p = db.get(Persimpangan, 1)
        result = svc.run_cycle(db, p, counts=[19, 3, 3, 3], hour=10)
        state = svc.hub.phase_states[p.id_persimpangan]
        state["active_lane"] = "Utara"
        state["phase_state"] = "HIJAU"
        state["phase_duration"] = 30
        state["phase_started_at"] = 0.0
        state["locked_result"] = result

        for elapsed, expected_remaining in ((1, 29), (5, 25), (10, 20), (20, 10), (29, 1)):
            svc.hub.live_tick_last.clear()
            out = svc.tick_live_cycle(db, p, now=float(elapsed))
            assert out is not None
            assert svc.hub.phase_states[p.id_persimpangan]["active_lane"] == "Utara"
            dashboard = svc.dashboard(db)
            item = next(s for s in dashboard["simpang"] if s["id_persimpangan"] == p.id_persimpangan)
            assert item["lajur_aktif"] == "Utara"
            assert item["sisa_detik_fase"] == expected_remaining


def test_live_phase_yellow_then_new_green(client, admin, monkeypatch):
    from app.core.database import SessionLocal
    from app.models import Persimpangan

    monkeypatch.setattr(svc.hub, "live_clock", lambda: 0.0)
    with SessionLocal() as db:
        p = db.get(Persimpangan, 1)
        result = svc.run_cycle(db, p, counts=[19, 3, 3, 3], hour=10)
        state = svc.hub.phase_states[p.id_persimpangan]
        state["active_lane"] = "Utara"
        state["phase_state"] = "HIJAU"
        state["phase_duration"] = 30
        state["phase_started_at"] = 0.0
        state["yellow_duration"] = 3
        state["locked_result"] = result
        svc.hub.live_tick_last.clear()

        svc.tick_live_cycle(db, p, now=30.0)
        state = svc.hub.phase_states[p.id_persimpangan]
        assert state["phase_state"] == "KUNING"
        assert state["active_lane"] == "Utara"
        assert state["phase_duration"] == 3

        svc.hub.live_tick_last.clear()
        out = svc.tick_live_cycle(db, p, now=32.0)
        assert out is not None
        state = svc.hub.phase_states[p.id_persimpangan]
        assert state["phase_state"] == "KUNING"

        svc.hub.live_tick_last.clear()
        out = svc.tick_live_cycle(db, p, now=33.0)
        assert out is not None
        state = svc.hub.phase_states[p.id_persimpangan]
        assert state["phase_state"] == "HIJAU"


def test_live_phase_never_early_terminates_before_min_green(client, admin, monkeypatch):
    from app.core.database import SessionLocal
    from app.models import Persimpangan

    monkeypatch.setattr(svc.hub, "live_clock", lambda: 0.0)
    labels = {lane: "synthetic" for lane in ("Utara", "Selatan", "Timur", "Barat")}
    monkeypatch.setattr(
        svc,
        "_read_live_snapshot",
        lambda db, p: ([0, 5, 3, 2], None, 10, labels),
    )
    with SessionLocal() as db:
        p = db.get(Persimpangan, 1)
        result = svc.run_cycle(db, p, counts=[0, 5, 3, 2], hour=10)
        state = svc.hub.phase_states[p.id_persimpangan]
        state["active_lane"] = "Utara"
        state["phase_state"] = "HIJAU"
        state["phase_duration"] = 30
        state["phase_started_at"] = 0.0
        state["locked_result"] = result

        svc.hub.live_tick_last.clear()
        svc.tick_live_cycle(db, p, now=4.0)
        assert svc.hub.phase_states[p.id_persimpangan]["phase_state"] == "HIJAU"

        svc.hub.live_tick_last.clear()
        svc.tick_live_cycle(db, p, now=11.0)
        state = svc.hub.phase_states[p.id_persimpangan]
        assert state["phase_state"] == "KUNING"


def test_emergency_corridor_preempts_active_phase(client, admin, monkeypatch):
    from app.core.database import SessionLocal
    from app.models import Persimpangan

    monkeypatch.setattr(svc.hub, "live_clock", lambda: 0.0)
    labels = {lane: "synthetic" for lane in ("Utara", "Selatan", "Timur", "Barat")}
    monkeypatch.setattr(
        svc,
        "_read_live_snapshot",
        lambda db, p: ([5, 5, 5, 5], None, 10, labels),
    )
    monkeypatch.setattr(svc, "_corridor_lanes", lambda db, p: {1})
    with SessionLocal() as db:
        p = db.get(Persimpangan, 1)
        result = svc.run_cycle(db, p, counts=[5, 5, 5, 5], hour=10)
        state = svc.hub.phase_states[p.id_persimpangan]
        state["active_lane"] = "Utara"
        state["phase_state"] = "HIJAU"
        state["phase_duration"] = 30
        state["phase_started_at"] = 0.0
        state["locked_result"] = result
        svc.hub.live_tick_last.clear()

        out = svc.tick_live_cycle(db, p, now=2.0)
        assert out is not None
        state = svc.hub.phase_states[p.id_persimpangan]
        assert state["mode_operasi"] in ("ADAPTIF_AI", "KORIDOR_DARURAT")


def test_refresh_respect_phase_uses_live_tick(client, admin, monkeypatch):
    called = []
    monkeypatch.setattr(svc, "tick_live_cycle", lambda db, p: called.append(p.id_persimpangan))
    response = client.post("/api/monitoring/refresh?respect_phase=true", headers=admin)
    assert response.status_code == 200
    assert len(called) == 5

    monkeypatch.setattr(svc, "run_cycle", lambda db, p: called.append(p.id_persimpangan))
    response = client.post("/api/monitoring/refresh", headers=admin)
    assert response.status_code == 200
    assert len(called) == 10
