"""Penghubung ke simulator.

SumoAdapter : simulator SUMO sungguhan lewat TraCI. INILAH yang dipakai untuk hasil paper.
FakeAdapter : model antrean mainan, HANYA untuk menguji alur kode tanpa SUMO. Hasilnya BUKAN
              hasil simulasi SUMO dan tidak boleh dilaporkan.
"""
from __future__ import annotations

import random
import time
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path

from . import config as C
from .metrics import Vehicle
from .netgen import find_binary


class SumoAdapter:
    backend = "sumo"

    def __init__(self, workdir: Path, net: Path, routes: dict, sumo_bin: str | None = None):
        self.workdir = Path(workdir)
        self.net, self.routes = Path(net), routes
        self.sumo_bin = sumo_bin or find_binary("sumo")
        self.version = ""
        self._signal_state = None

    # ---- siklus hidup -------------------------------------------------------
    def start(self, scenario: str, seed: int):
        import traci  # type: ignore

        self.workdir.mkdir(parents=True, exist_ok=True)
        label = f"{scenario}_{seed}_{int(time.time() * 1000) % 10**9}"
        self.tripinfo = self.workdir / f"tripinfo_{label}.xml"
        cmd = [
            self.sumo_bin, "-n", str(self.net), "-r", str(self.routes[scenario]),
            "--seed", str(seed), "--step-length", str(C.STEP_LENGTH_S),
            "--tripinfo-output", str(self.tripinfo),
            "--no-step-log", "true", "--no-warnings", "true",
            "--time-to-teleport", "-1", "--waiting-time-memory", "100000",
            "--duration-log.disable", "true",
        ]
        last = None
        for attempt in range(4):  # port acak bisa bentrok antarproses paralel -> coba lagi
            try:
                try:
                    from sumolib.miscutils import getFreeSocketPort  # type: ignore
                    port = getFreeSocketPort()
                except Exception:
                    port = None
                traci.start(cmd, port=port, label=label)
                break
            except Exception as e:  # pragma: no cover - tergantung lingkungan
                last = e
                time.sleep(0.5 + attempt)
        else:
            raise RuntimeError(f"Gagal menjalankan SUMO: {last}")
        self.conn = traci.getConnection(label)
        try:
            self.version = str(self.conn.getVersion()[1])
        except Exception:
            self.version = ""
        self.tls = "C"
        links = self.conn.trafficlight.getControlledLinks(self.tls)
        self.link_arm = []
        for grp in links:
            lane = grp[0][0] if grp and grp[0] else ""
            self.link_arm.append(lane.split("_")[0])
        if not self.link_arm or any(a not in C.ARMS for a in self.link_arm):
            raise RuntimeError(f"Pemetaan link lampu lalu lintas tidak dikenali: {self.link_arm}")
        self._depart_time: dict[str, float] = {}
        self._signal_state = None
        self.set_signal(None, "r")

    def now(self) -> float:
        return self.conn.simulation.getTime()

    def step(self):
        self._reassert()
        self.conn.simulationStep()
        t = self.now()
        for vid in self.conn.simulation.getDepartedIDList():
            self._depart_time[vid] = t

    # ---- sensor -------------------------------------------------------------
    def arm_counts(self) -> list[int]:
        return [self.conn.edge.getLastStepVehicleNumber(f"{a}_in") for a in C.ARMS]

    def arm_loads(self) -> list[float]:
        loads = []
        for a in C.ARMS:
            ids = self.conn.edge.getLastStepVehicleIDs(f"{a}_in")
            loads.append(sum(C.SMP.get(self.conn.vehicle.getTypeID(v), 1.0) for v in ids))
        return loads

    def halting(self) -> list[int]:
        return [self.conn.edge.getLastStepHaltingNumber(f"{a}_in") for a in C.ARMS]

    def n_active(self) -> int:
        return self.conn.vehicle.getIDCount()

    # ---- aktuator -----------------------------------------------------------
    def set_signal(self, arm_idx, color: str):
        """color: 'G' hijau, 'y' kuning, 'r' merah. arm_idx None = semua merah."""
        target = C.ARMS[arm_idx] if arm_idx is not None else None
        self._signal_state = "".join(
            (color if (target is not None and a == target) else "r") for a in self.link_arm
        )
        self._reassert()

    def _reassert(self):
        # Diulang tiap langkah supaya program bawaan SUMO tidak menimpa keputusan kita.
        if self._signal_state is not None:
            self.conn.trafficlight.setRedYellowGreenState(self.tls, self._signal_state)

    # ---- hasil --------------------------------------------------------------
    def close(self) -> list[Vehicle]:
        vehicles: list[Vehicle] = []
        t = self.now()
        for vid in self.conn.vehicle.getIDList():  # belum selesai (batas drain tercapai)
            try:
                arm = self.conn.vehicle.getRoute(vid)[0].split("_")[0]
                vehicles.append(Vehicle(
                    depart=self._depart_time.get(vid, t), depart_delay=0.0,
                    wait=self.conn.vehicle.getAccumulatedWaitingTime(vid),
                    duration=None, arrival=None, vtype=self.conn.vehicle.getTypeID(vid),
                    arm=arm, finished=False))
            except Exception:
                continue
        try:
            self.conn.close()
        except Exception:
            pass
        if self.tripinfo.exists():
            for _, el in ET.iterparse(self.tripinfo):
                if el.tag != "tripinfo":
                    continue
                a = el.attrib
                vehicles.append(Vehicle(
                    depart=float(a["depart"]), depart_delay=float(a.get("departDelay", 0) or 0),
                    wait=float(a["waitingTime"]), duration=float(a["duration"]),
                    arrival=float(a["arrival"]), vtype=a.get("vType", "car"),
                    arm=(a.get("departLane", "") or "?").split("_")[0], finished=True))
                el.clear()
            try:
                self.tripinfo.unlink()
            except OSError:
                pass
        return vehicles


class FakeAdapter:
    """Model antrean sangat sederhana. HANYA untuk uji alur kode. BUKAN SUMO."""

    backend = "fake"
    version = "FakeAdapter (model mainan, bukan SUMO)"
    SAT_RATE = 0.5  # kendaraan/detik saat hijau

    def start(self, scenario: str, seed: int):
        self.sc = C.SCENARIOS[scenario]
        self.rng = random.Random(seed)
        self.t = 0.0
        self.q = {a: deque() for a in C.ARMS}
        self.done: list[Vehicle] = []
        self.signal = (None, "r")
        self.credit = 0.0
        self.end_arrivals = C.WARMUP_S + C.MEASURE_S
        self._types = list(C.VTYPE_PROB)
        self._w = [C.VTYPE_PROB[k] for k in self._types]

    def now(self):
        return self.t

    def step(self):
        if self.t < self.end_arrivals:
            for a in C.ARMS:
                if self.rng.random() < self.sc["demand"][a] / 3600.0:
                    vt = self.rng.choices(self._types, self._w)[0]
                    self.q[a].append((self.t, vt))
        arm_idx, color = self.signal
        if arm_idx is not None and color in ("G", "y"):
            a = C.ARMS[arm_idx]
            self.credit += self.SAT_RATE * (1.0 if color == "G" else 0.4)
            while self.credit >= 1.0 and self.q[a]:
                self.credit -= 1.0
                t0, vt = self.q[a].popleft()
                wait = self.t - t0
                self.done.append(Vehicle(depart=t0, depart_delay=0.0, wait=wait,
                                         duration=wait + 40.0, arrival=self.t + 40.0,
                                         vtype=vt, arm=a, finished=True))
            self.credit = min(self.credit, 2.0)
        else:
            self.credit = 0.0
        self.t += C.STEP_LENGTH_S

    def arm_counts(self):
        return [len(self.q[a]) for a in C.ARMS]

    def arm_loads(self):
        return [sum(C.SMP[vt] for _, vt in self.q[a]) for a in C.ARMS]

    def halting(self):
        return [len(self.q[a]) for a in C.ARMS]

    def n_active(self):
        return sum(len(v) for v in self.q.values())

    def set_signal(self, arm_idx, color):
        self.signal = (arm_idx, color)

    def close(self):
        out = list(self.done)
        for a in C.ARMS:
            for t0, vt in self.q[a]:
                out.append(Vehicle(depart=t0, depart_delay=0.0, wait=self.t - t0, duration=None,
                                   arrival=None, vtype=vt, arm=a, finished=False))
        return out
