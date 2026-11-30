"""
Test cepat: validasi bahwa ketika SEMUA 4 jalur kritis (≥17 kendaraan),
hanya 1 jalur yang mendapat HIJAU (rank #1), bukan semua hijau sekaligus.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 
                                "..", "..", "..", "..", 
                                "Documents", "SINAPSIS", "SINAPSIS_K05", "backend"))

from app.services.neuromorphic import IntersectionEngine, Params

def test_all_critical_only_one_green():
    """Semua jalur >=17 kendaraan -> hanya 1 HIJAU (interlocking safety)."""
    engine = IntersectionEngine(n_lanes=4)
    params = Params()
    
    result = engine.step([20, 19, 18, 17], hour=14, params=params)
    
    greens = [l for l in result["lanes"] if l["signal"] == "HIJAU"]
    reds   = [l for l in result["lanes"] if l["signal"] == "MERAH"]
    
    print(f"\n=== Siklus 1: counts=[20, 19, 18, 17] ===")
    for l in result["lanes"]:
        print(f"  Jalur {l['lane_index']}: {l['signal']} (rank #{l['priority_rank']}, skor {l['priority_score']:.4f}) - {l['reason']}")
    
    assert len(greens) == 1, f"Seharusnya hanya 1 HIJAU, tapi ada {len(greens)}!"
    assert len(reds) == 3, f"Seharusnya 3 MERAH, tapi ada {len(reds)}!"
    assert greens[0]["priority_rank"] == 1, "Yang HIJAU harus rank #1!"
    print(f"  PASS: Hanya jalur {greens[0]['lane_index']} (rank #1) yang HIJAU")

def test_all_critical_equal_counts():
    """Semua jalur sama persis (20,20,20,20) -> tetap hanya 1 HIJAU."""
    engine = IntersectionEngine(n_lanes=4)
    params = Params()
    
    result = engine.step([20, 20, 20, 20], hour=14, params=params)
    
    greens = [l for l in result["lanes"] if l["signal"] == "HIJAU"]
    
    print(f"\n=== Siklus 1: counts=[20, 20, 20, 20] ===")
    for l in result["lanes"]:
        print(f"  Jalur {l['lane_index']}: {l['signal']} (rank #{l['priority_rank']}, skor {l['priority_score']:.4f}) - {l['reason']}")
    
    assert len(greens) == 1, f"Seharusnya hanya 1 HIJAU, tapi ada {len(greens)}!"
    print(f"  PASS: Hanya 1 jalur HIJAU meskipun semua sama rata")

def test_critical_rotation_via_refractory():
    """Jalankan beberapa siklus -> neuron yang spike masuk refractory -> giliran pindah."""
    engine = IntersectionEngine(n_lanes=4)
    params = Params()
    
    winners = []
    print(f"\n=== Rotasi lewat refractory (counts=[20,19,18,17]) ===")
    for cycle in range(6):
        result = engine.step([20, 19, 18, 17], hour=14, params=params)
        green = [l for l in result["lanes"] if l["signal"] == "HIJAU"]
        assert len(green) == 1, f"Siklus {cycle+1}: ada {len(green)} HIJAU!"
        winner = green[0]["lane_index"]
        winners.append(winner)
        print(f"  Siklus {cycle+1}: Jalur {winner} HIJAU (rank #1)")
    
    unique = set(winners)
    print(f"  Jalur yang pernah HIJAU: {unique}")
    assert len(unique) > 1, "Seharusnya ada rotasi - tidak boleh hanya 1 jalur terus!"
    print(f"  PASS: Ada rotasi alami, {len(unique)} jalur berbeda mendapat giliran HIJAU")

def test_single_critical_still_gets_green():
    """Hanya 1 jalur kritis (>=17) -> jalur itu tetap dapat HIJAU."""
    engine = IntersectionEngine(n_lanes=4)
    params = Params()
    
    result = engine.step([20, 5, 3, 2], hour=14, params=params)
    
    greens = [l for l in result["lanes"] if l["signal"] == "HIJAU"]
    
    print(f"\n=== 1 jalur kritis: counts=[20, 5, 3, 2] ===")
    for l in result["lanes"]:
        print(f"  Jalur {l['lane_index']}: {l['signal']} (rank #{l['priority_rank']}) - {l['reason']}")
    
    assert len(greens) == 1, f"Seharusnya 1 HIJAU, tapi ada {len(greens)}!"
    assert greens[0]["lane_index"] == 0, "Jalur 0 (kritis) harus HIJAU!"
    print(f"  PASS: Jalur kritis tunggal tetap dapat HIJAU")


if __name__ == "__main__":
    test_all_critical_only_one_green()
    test_all_critical_equal_counts()
    test_critical_rotation_via_refractory()
    test_single_critical_still_gets_green()
    print("\n=== SEMUA TEST LULUS! ===")
