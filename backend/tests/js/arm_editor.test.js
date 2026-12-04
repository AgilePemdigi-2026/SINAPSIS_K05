// Uji unit editor lengan: Rapikan (buang titik goyang saja) dan perhitungan kurva (node tests/js/arm_editor.test.js).
const assert = require('assert');
const E = require('../../app/static/arm_editor.js');

const LAT = -7.2655, LON = 112.752, C = { lat: LAT, lon: LON };
const kx = 111320 * Math.cos(LAT * Math.PI / 180), ky = 110574;
const ll = (x, y) => [LAT + y / ky, LON + x / kx];     // meter (timur, utara) -> [lat, lon]
const pts = (...m) => m.map(p => ll(p[0], p[1]));
const idx = (arr) => E.tidyKeep(C, arr);

// 1) jalan lurus dengan klik meleset <= 1 m: titik tengah dibuang, ujung tetap
let a = pts([0.5, 10], [-0.8, 20], [0.6, 30], [-0.5, 40], [0, 50]);
let k = idx(a);
assert.deepStrictEqual(k, [4], 'hanya titik terakhir yang perlu: ' + k);

// 2) tikungan siku 90 derajat: titik sudut WAJIB bertahan
a = pts([0, 10], [0, 20], [0, 30], [10, 30.2], [20, 30], [30, 30]);
k = idx(a);
assert(k.includes(2), 'titik sudut (0,30) dipertahankan: ' + k);
assert(k.includes(5), 'titik ujung dipertahankan');
assert(!k.includes(0) && !k.includes(1), 'titik lurus di segmen awal dibuang');

// 3) tikungan landai (busur, titik tiap ~10 m, simpangan ~3 m dari tali busur): jangan diratakan
const arc = [];
for (let t = 1; t <= 6; t++) { const ang = t * 0.12; arc.push([60 * Math.sin(ang), 60 * (1 - Math.cos(ang)) + 5 + t * 8]); }
a = arc.map(p => ll(p[0], p[1]));
k = idx(a);
assert(k.length >= 2, 'busur landai tidak boleh jadi garis lurus: ' + k);
const dev = (p, u, v) => { const dx = v[0] - u[0], dy = v[1] - u[1]; return Math.abs((p[0] - u[0]) * dy - (p[1] - u[1]) * dx) / Math.hypot(dx, dy); };
const worst = Math.max.apply(null, arc.map(p => dev(p, [0, 0], arc[arc.length - 1])));
if (worst > 1.5) assert(k.length > 1, 'penyimpangan ' + worst.toFixed(1) + ' m > 1,5 m harus dipertahankan');

// 4) titik yang bertahan tidak digeser dan urutannya tetap
a = pts([0, 10], [3, 20], [0, 30], [0, 40]);
const tp = E.tidyPoints(C, a);
tp.forEach(p => assert(a.some(q => q === p), 'titik asli, tidak digeser'));
assert.deepStrictEqual(tp.map(p => a.indexOf(p)), tp.map(p => a.indexOf(p)).slice().sort((x, y) => x - y));

// 5) titik berdempetan (< 2 m) dibuang, titik terakhir tetap ada
a = pts([0, 10], [0.5, 10.5], [0.2, 11], [0, 40]);
k = idx(a);
assert(k.includes(3) && !k.includes(1) && !k.includes(2), 'dempet dibuang: ' + k);

// 6) kasus tepi: 1 dan 2 titik tidak error
assert.deepStrictEqual(idx(pts([0, 10])), [0]);
assert.deepStrictEqual(idx(pts([0, 10], [0, 20])), [1]);
assert.deepStrictEqual(idx([]), []);

// 7) idempoten: merapikan hasil rapikan tidak membuang lagi
a = pts([0, 10], [0.4, 20], [0, 30], [20, 31], [40, 30], [41, 50]);
const once = E.tidyPoints(C, a), twice = E.tidyPoints(C, once);
assert.strictEqual(once.length, twice.length, 'idempoten');

console.log('arm_editor.test.js OK');
