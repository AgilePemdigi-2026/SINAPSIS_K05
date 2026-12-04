"""Aturan lengan: mode (dua arah / hanya masuk / hanya keluar) dan tujuan belok per lengan."""
import json

import pytest

from app.services.arms import (MODE_DUA, MODE_KELUAR, MODE_MASUK, effective_rules, normalize_modes,
                               normalize_turns, rules_from_jalur, validate_rules)

URL = "/api/admin/intersections"
DASH = "/api/monitoring/dashboard"
ARMS = ["Utara", "Selatan", "Timur", "Barat"]


# ---- fungsi murni -----------------------------------------------------------------------------------------
def test_default_rules_all_other_arms_no_uturn():
    r = effective_rules(ARMS)
    assert all(r[a]["mode"] == MODE_DUA for a in ARMS)
    assert r["Utara"]["tujuan"] == ["Selatan", "Timur", "Barat"]
    assert all(a not in r[a]["tujuan"] for a in ARMS)


def test_explicit_turns_limit_destinations():
    r = effective_rules(ARMS, turns={"Utara": ["Selatan"]})
    assert r["Utara"]["tujuan"] == ["Selatan"]
    assert r["Selatan"]["tujuan"] == ["Utara", "Timur", "Barat"]


def test_one_way_modes():
    r = effective_rules(ARMS, modes={"Barat": MODE_MASUK, "Timur": MODE_KELUAR})
    assert r["Timur"]["tujuan"] == []                                   # hanya keluar: tidak ada asal
    assert all("Barat" not in r[a]["tujuan"] for a in ARMS)             # hanya masuk: bukan tujuan
    assert r["Barat"]["tujuan"] == ["Utara", "Selatan", "Timur"]


def test_stale_or_invalid_entries_fall_back_to_default():
    r = effective_rules(ARMS, modes={"Utara": "ngawur"}, turns={"Utara": ["Hantu", "Utara", "Timur"]})
    assert r["Utara"]["mode"] == MODE_DUA and r["Utara"]["tujuan"] == ["Timur"]


@pytest.mark.parametrize("modes,turns,msg", [
    ({"Hantu": MODE_DUA}, None, "tidak ada"),
    ({"Utara": "XYZ"}, None, "tidak dikenal"),
])
def test_normalize_modes_rejects(modes, turns, msg):
    with pytest.raises(ValueError, match=msg):
        normalize_modes(modes, ARMS)


@pytest.mark.parametrize("raw,msg", [
    ({"Hantu": ["Utara"]}, "tidak ada"),
    ({"Utara": ["Hantu"]}, "tidak ada"),
    ({"Utara": ["Utara"]}, "putar balik"),
    ({"Utara": "Selatan"}, "daftar"),
])
def test_normalize_turns_rejects(raw, msg):
    with pytest.raises(ValueError, match=msg):
        normalize_turns(raw, ARMS)


def test_normalize_turns_orders_and_dedupes():
    assert normalize_turns({"Utara": ["Barat", "Selatan", "Barat"]}, ARMS) == {"Utara": ["Selatan", "Barat"]}


def test_validate_rejects_dead_end_arm():
    rules = effective_rules(ARMS, turns={"Utara": []})
    with pytest.raises(ValueError, match="tidak punya tujuan"):
        validate_rules(ARMS, rules)


def test_validate_rejects_all_exit_only():
    rules = effective_rules(ARMS, modes={a: MODE_KELUAR for a in ARMS})
    with pytest.raises(ValueError, match="Minimal satu lengan"):
        validate_rules(ARMS, rules)


def test_validate_rejects_destination_that_becomes_empty():
    # Utara hanya boleh ke Barat, tetapi Barat hanya-masuk: tujuan efektif kosong
    rules = effective_rules(ARMS, modes={"Barat": MODE_MASUK}, turns={"Utara": ["Barat"]})
    with pytest.raises(ValueError, match="tidak punya tujuan"):
        validate_rules(ARMS, rules)


class _J:
    def __init__(self, arah, mode=None, tujuan=None):
        self.arah, self.mode, self.tujuan = arah, mode, tujuan


def test_rules_from_jalur_handles_null_and_broken_json():
    rows = [_J("Utara", None, None), _J("Selatan", "DUA_ARAH", "{rusak"), _J("Timur", "HANYA_KELUAR", None),
            _J("Barat", "DUA_ARAH", json.dumps(["Utara"]))]
    r = rules_from_jalur(rows)
    assert r["Utara"]["tujuan"] == ["Selatan", "Timur", "Barat"]   # Timur (hanya keluar) tetap boleh jadi tujuan
    assert r["Selatan"]["tujuan"] == ["Utara", "Timur", "Barat"]
    assert r["Timur"]["tujuan"] == []
    assert r["Barat"]["tujuan"] == ["Utara"]


# ---- API --------------------------------------------------------------------------------------------------
def _item(client, admin, nama):
    return next(s for s in client.get(DASH, headers=admin).json()["simpang"] if s["nama_lokasi"] == nama)


def test_register_with_rules_and_dashboard_payload(client, admin):
    body = {"nama_lokasi": "Simpang Aturan", "mode_lengan": {"Timur": "HANYA_KELUAR"},
            "aturan_belok": {"Utara": ["Selatan", "Barat"]}}
    r = client.post(URL, headers=admin, json=body)
    assert r.status_code == 201, r.text
    rules = _item(client, admin, "Simpang Aturan")["aturan_lengan"]
    assert rules["Utara"]["tujuan"] == ["Selatan", "Barat"]
    assert rules["Timur"] == {"mode": "HANYA_KELUAR", "tujuan": []}
    assert rules["Selatan"]["tujuan"] == ["Utara", "Timur", "Barat"]


def test_default_intersection_has_default_rules(client, admin):
    client.post(URL, headers=admin, json={"nama_lokasi": "Simpang Biasa"})
    rules = _item(client, admin, "Simpang Biasa")["aturan_lengan"]
    assert rules["Barat"]["tujuan"] == ["Utara", "Selatan", "Timur"] and rules["Barat"]["mode"] == "DUA_ARAH"


@pytest.mark.parametrize("extra", [
    {"aturan_belok": {"Utara": []}},
    {"aturan_belok": {"Utara": ["Utara"]}},
    {"mode_lengan": {"Utara": "XYZ"}},
    {"mode_lengan": {a: "HANYA_KELUAR" for a in ARMS}},
])
def test_register_rejects_invalid_rules(client, admin, extra):
    r = client.post(URL, headers=admin, json={"nama_lokasi": "Simpang Salah", **extra})
    assert r.status_code == 422, r.text
    assert all(s["nama_lokasi"] != "Simpang Salah" for s in client.get(DASH, headers=admin).json()["simpang"])


def test_update_rules_existing_intersection(client, admin):
    iid = client.post(URL, headers=admin, json={"nama_lokasi": "Simpang Ubah"}).json()["id_persimpangan"]
    r = client.put(f"{URL}/{iid}/aturan-lengan", headers=admin,
                   json={"mode_lengan": {"Barat": "HANYA_MASUK"}, "aturan_belok": {"Utara": ["Selatan"]}})
    assert r.status_code == 200, r.text
    rules = r.json()["aturan_lengan"]
    assert rules["Utara"]["tujuan"] == ["Selatan"] and rules["Barat"]["mode"] == "HANYA_MASUK"
    assert all("Barat" not in rules[a]["tujuan"] for a in ARMS)
    # mengirim kosong mengembalikan bawaan
    r = client.put(f"{URL}/{iid}/aturan-lengan", headers=admin, json={})
    assert r.json()["aturan_lengan"]["Utara"]["tujuan"] == ["Selatan", "Timur", "Barat"]


def test_update_rules_validation_and_auth(client, admin, petugas):
    iid = client.post(URL, headers=admin, json={"nama_lokasi": "Simpang Valid"}).json()["id_persimpangan"]
    assert client.put(f"{URL}/{iid}/aturan-lengan", headers=admin, json={"aturan_belok": {"Utara": []}}).status_code == 422
    assert client.put(f"{URL}/99999/aturan-lengan", headers=admin, json={}).status_code == 404
    assert client.put(f"{URL}/{iid}/aturan-lengan", headers=petugas, json={}).status_code in (401, 403)
    assert client.put(f"{URL}/{iid}/aturan-lengan", json={}).status_code in (401, 403)


def test_ensure_schema_adds_columns_to_old_jalur_table():
    from sqlalchemy import create_engine, inspect, text
    from app.core import database
    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE jalur (id_jalur INTEGER PRIMARY KEY, id_persimpangan INTEGER, arah VARCHAR(20))"))
        c.execute(text("INSERT INTO jalur (id_jalur, id_persimpangan, arah) VALUES (1, 1, 'Utara')"))
    old = database.engine
    database.engine = eng
    try:
        database.ensure_schema()
    finally:
        database.engine = old
    cols = {c["name"] for c in inspect(eng).get_columns("jalur")}
    assert {"mode", "tujuan"} <= cols
    with eng.connect() as c:
        assert c.execute(text("SELECT mode FROM jalur")).scalar() == "DUA_ARAH"


# ---- front-end: aturan sampai ke animasi dan form --------------------------------------------------------
import shutil
import subprocess
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
JS_DIR = Path(__file__).parent / "js"


def test_dashboard_passes_rules_to_simulation():
    js = (STATIC / "dashboard.js").read_text(encoding="utf-8")
    assert "item.aturan_lengan" in js and "opts.rules" in js and "Keluar saja" in js


def test_admin_form_sends_rules_and_dialog_saves_them():
    js = (STATIC / "admin_intersections.js").read_text(encoding="utf-8")
    assert "mode_lengan: armEd.rules().mode_lengan" in js and "aturan_belok: armEd.rules().aturan_belok" in js
    assert "/aturan-lengan" in js


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js tidak terpasang")
@pytest.mark.parametrize("name", ["arm_editor", "road_illus", "traffic_anim"])
def test_arm_front_end_js_units(name):
    r = subprocess.run(["node", str(JS_DIR / f"{name}.test.js")], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr + r.stdout
