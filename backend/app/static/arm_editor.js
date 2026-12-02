/* Editor lengan persimpangan: gambar garis jalan tiap lengan langsung di peta Leaflet.
   Lengan diberi nomor 1..N sesuai urutan menggambar. Titik dari tengah persimpangan keluar mengikuti bentuk jalan.
   Dipakai di form registrasi dan dialog "Gambar lengan" persimpangan yang sudah terdaftar. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory(root);
  else root.SinapsisArmEditor = factory(root);
})(typeof self !== 'undefined' ? self : this, function (root) {
  'use strict';
  var MAX_ARMS = 8, MAX_POINTS = 100;

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function btn(label, title, onClick, disabled) {
    var b = el('button', 'ae-btn', label);
    b.type = 'button';
    if (title) b.title = title;
    b.disabled = !!disabled;
    b.addEventListener('click', onClick);
    return b;
  }
  function r7(v) { return Math.round(v * 1e7) / 1e7; }

  var MODES = [['DUA_ARAH', 'Dua arah'], ['HANYA_MASUK', 'Hanya masuk'], ['HANYA_KELUAR', 'Hanya keluar']];
  var TIDY_EPS_M = 1.5, TIDY_GAP_M = 2;   // goyangan < 1,5 m dan titik berdempetan < 2 m dianggap klik meleset

  /* Rapikan jalan: buang HANYA titik goyang. Titik tikungan sungguhan (menyimpang > eps dari garis lurus
     tetangganya) tidak pernah dibuang, dan titik yang dipertahankan tidak digeser. Pusat persimpangan = titik awal tetap.
     Mengembalikan indeks titik (0-based, dari `pts`) yang dipertahankan. */
  function tidyKeep(center, pts, epsM, gapM) {
    var eps = epsM == null ? TIDY_EPS_M : epsM, gap = gapM == null ? TIDY_GAP_M : gapM;
    var kx = 111320 * Math.cos(center.lat * Math.PI / 180), ky = 110574;
    var P = [[0, 0]].concat(pts.map(function (q) { return [(q[1] - center.lon) * kx, (q[0] - center.lat) * ky]; }));
    var n = P.length, keep = [];
    for (var i = 0; i < n; i++) keep.push(true);
    // 1) titik yang berdempetan dengan titik sebelumnya (kecuali titik terakhir)
    var prev = 0;
    for (var a = 1; a < n - 1; a++) {
      if (Math.hypot(P[a][0] - P[prev][0], P[a][1] - P[prev][1]) < gap) keep[a] = false; else prev = a;
    }
    // 2) Douglas-Peucker pada titik yang tersisa
    var idx = []; for (var b = 0; b < n; b++) if (keep[b]) idx.push(b);
    function dist(p, u, v) {
      var dx = v[0] - u[0], dy = v[1] - u[1], l2 = dx * dx + dy * dy;
      if (!l2) return Math.hypot(p[0] - u[0], p[1] - u[1]);
      var t = Math.max(0, Math.min(1, ((p[0] - u[0]) * dx + (p[1] - u[1]) * dy) / l2));
      return Math.hypot(p[0] - u[0] - t * dx, p[1] - u[1] - t * dy);
    }
    var drop = {};
    (function dp(lo, hi) {   // lo, hi = posisi di idx
      if (hi - lo < 2) return;
      var worst = -1, wd = -1;
      for (var m = lo + 1; m < hi; m++) { var d = dist(P[idx[m]], P[idx[lo]], P[idx[hi]]); if (d > wd) { wd = d; worst = m; } }
      if (wd <= eps) { for (var q = lo + 1; q < hi; q++) drop[idx[q]] = true; return; }
      dp(lo, worst); dp(worst, hi);
    })(0, idx.length - 1);
    var out = [];
    for (var k = 1; k < n; k++) if (keep[k] && !drop[k]) out.push(k - 1);
    return out;
  }
  function tidyPoints(center, pts, epsM, gapM) {
    return tidyKeep(center, pts, epsM, gapM).map(function (i) { return pts[i]; });
  }

  /* Garis jalan sebagai kurva halus yang melewati semua titik (sama dengan yang dipakai animasi). */
  function curveLL(c, pts) {
    var Ill = root.SinapsisRoadIllus;
    var ll = [[c.lat, c.lon]].concat(pts);
    if (!Ill || !Ill.spline || ll.length < 3) return ll;
    var sc = Math.cos(c.lat * Math.PI / 180);
    var xy = ll.map(function (p) { return [(p[1] - c.lon) * sc, p[0] - c.lat]; });
    return Ill.spline(xy, 5.4e-5).map(function (q) { return [q[1] + c.lat, q[0] / sc + c.lon]; });   // ~6 m
  }

  /* o: { map, container, center: () => {lat, lon} | null, fixedNames?: [..], initial?: {nama: [[lat,lon],..]},
          onChange? } */
  function create(o) {
    var L = root.L, map = o.map, ui = o.container, rulesHost = o.rulesContainer || null, fixed = o.fixedNames || null;
    var arms = [], meta = [], uidSeq = 0, cur = -1, layer = L.layerGroup().addTo(map), alive = true, msg = '', keepUndo = false;
    // meta[i] sejajar dengan arms[i]: mode lengan, tujuan belok yang DILARANG (deny: {uid: true}), dan cadangan untuk "Batal rapikan"
    function newMeta() { return { uid: ++uidSeq, mode: 'DUA_ARAH', deny: {}, undo: null }; }
    if (fixed) fixed.forEach(function (n) { arms.push(o.initial && o.initial[n] ? o.initial[n].map(function (p) { return [p[0], p[1]]; }) : []); meta.push(newMeta()); });

    function center() { return o.center ? o.center() : null; }
    function names() {
      if (fixed) return fixed.slice();
      return arms.map(function (_, i) { return 'Lengan ' + (i + 1); });
    }
    function changed() {
      if (!keepUndo) undoSnap = null;   // "Batalkan" rapikan hanya berlaku sampai ada perubahan lain
      render(); if (o.onChange) o.onChange(api);
    }

    /* Titik tarik (putih) untuk membelokkan jalan, dan tanda "+" di tengah tiap ruas untuk menambah tikungan baru.
       Klik kanan / dobel-klik pada titik menghapusnya. Perubahan diterapkan saat tarikan dilepas. */
    function later(fn) { setTimeout(function () { if (alive) fn(); }, 0); }
    function addHandles(i, poly, base) {
      var pts = arms[i];
      pts.forEach(function (p, k) {
        var m = L.marker(p, { draggable: true, keyboard: false, title: 'Tarik untuk membelokkan jalan · klik kanan untuk menghapus titik',
          icon: L.divIcon({ className: '', html: '<div class="ae-vtx"></div>', iconSize: [18, 18], iconAnchor: [9, 9] }) }).addTo(layer);
        m.on('drag', function (e) { var x = base.slice(); x[k + 1] = e.latlng; poly.setLatLngs(x); });
        m.on('dragend', function (e) {
          var q = e.target.getLatLng();
          pts[k] = [r7(q.lat), r7(q.lng)];
          later(changed);
        });
        m.on('contextmenu dblclick', function (e) {
          L.DomEvent.stop(e);
          if (pts.length > 1) { pts.splice(k, 1); msg = ''; } else msg = 'Lengan minimal punya satu titik. Pakai "Hapus" untuk membuang lengan.';
          later(changed);
        });
      });
      if (pts.length >= MAX_POINTS) return;
      pts.forEach(function (p, k) {
        var a = base[k], b = base[k + 1];   // base[0] = pusat persimpangan, base[k+1] = pts[k]
        var mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        var m = L.marker(mid, { draggable: true, keyboard: false, title: 'Tarik untuk menambah tikungan',
          icon: L.divIcon({ className: '', html: '<div class="ae-mid">+</div>', iconSize: [16, 16], iconAnchor: [8, 8] }) }).addTo(layer);
        m.on('drag', function (e) { var x = base.slice(); x.splice(k + 1, 0, e.latlng); poly.setLatLngs(x); });
        m.on('dragend', function (e) {
          var q = e.target.getLatLng();
          if (arms[i].length < MAX_POINTS) arms[i].splice(k, 0, [r7(q.lat), r7(q.lng)]);
          later(changed);
        });
      });
    }

    function drawLines() {
      layer.clearLayers();
      var c = center();
      if (!c) return;
      arms.forEach(function (pts, i) {
        if (!pts.length) return;
        var active = i === cur, ll = [[c.lat, c.lon]].concat(pts);
        var poly = L.polyline(active ? ll : curveLL(c, pts), { color: active ? '#e07b00' : '#114eab', weight: 6, opacity: active ? 0.9 : 0.72, dashArray: active ? '2 8' : null, lineCap: 'round' }).addTo(layer);
        if (active) {
          pts.forEach(function (p) {
            L.circleMarker(p, { radius: 4, color: '#fff', weight: 1.5, fillColor: '#e07b00', fillOpacity: 1, interactive: false }).addTo(layer);
          });
        } else addHandles(i, poly, ll);
        var last = pts[pts.length - 1];
        L.marker(last, { interactive: false, keyboard: false,
          icon: L.divIcon({ className: '', html: '<div class="arm-line-tag' + (active ? ' act' : '') + '">' + (i + 1) + '</div>', iconSize: [24, 24], iconAnchor: [12, 12] }) }).addTo(layer);
      });
    }

    function startArm(i) {
      if (!center()) { msg = 'Tentukan titik persimpangan dulu (klik peta atau isi koordinat).'; render(); return; }
      finish(true);
      if (i == null) {
        if (arms.length >= MAX_ARMS) { msg = 'Maksimal ' + MAX_ARMS + ' lengan.'; render(); return; }
        arms.push([]); meta.push(newMeta()); i = arms.length - 1;
      } else arms[i] = [];
      cur = i; msg = '';
      if (o.zoomTo) o.zoomTo();
      changed();
    }
    function finish(silent) {
      if (cur < 0) return;
      if (!arms[cur].length && !fixed) { arms.splice(cur, 1); meta.splice(cur, 1); }
      cur = -1;
      if (!silent) changed();
    }
    function addPoint(latlng) {
      if (cur < 0 || arms[cur].length >= MAX_POINTS) return;
      arms[cur].push([r7(latlng.lat), r7(latlng.lng)]);
      msg = '';
      changed();
    }
    function undo() {
      if (cur < 0 || !arms[cur].length) return;
      arms[cur].pop();
      changed();
    }
    function removeArm(i) {
      if (fixed) arms[i] = []; else { arms.splice(i, 1); meta.splice(i, 1); }
      if (cur === i) cur = -1; else if (cur > i && !fixed) cur -= 1;
      changed();
    }
    function clearAll() {
      arms = fixed ? fixed.map(function () { return []; }) : [];
      meta = arms.map(newMeta);
      cur = -1; msg = '';
      changed();
    }

    var undoSnap = null, rulesOpen = false;   // cadangan satu langkah untuk "Batalkan" rapikan; status buka/tutup bagian aturan
    function snapshot() { return arms.map(function (pts) { return pts.map(function (q) { return [q[0], q[1]]; }); }); }
    function tidyAll() {
      var c = center(); if (!c) return;
      var before = snapshot(), total = 0, touched = 0;
      arms.forEach(function (pts, i) {
        if (pts.length < 3) return;
        var keep = tidyKeep(c, pts);
        if (keep.length < pts.length) { total += pts.length - keep.length; touched++; arms[i] = keep.map(function (k) { return pts[k]; }); }
      });
      if (!total) { msg = 'Sudah rapi: tidak ada titik goyang.'; render(); return; }
      msg = total + ' titik goyang dibuang dari ' + touched + ' lengan. Tikungan tidak berubah.';
      undoSnap = before; keepUndo = true; try { changed(); } finally { keepUndo = false; }
    }
    function untidy() {
      if (!undoSnap) return;
      arms = undoSnap; undoSnap = null; msg = 'Dikembalikan seperti sebelum dirapikan.';
      keepUndo = true; try { changed(); } finally { keepUndo = false; }
    }

    /* Aturan lengan sebagai satu tabel "dari lengan X ke lengan Y" + mode tiap lengan. Bawaan: boleh ke semua lengan lain. */
    function eligibleDest(i, j) { return j !== i && meta[j].mode !== 'HANYA_MASUK'; }
    function customCount() {
      var n = 0;
      meta.forEach(function (m, i) {
        var changedRow = m.mode !== 'DUA_ARAH';
        if (m.mode !== 'HANYA_KELUAR') arms.forEach(function (_, j) { if (eligibleDest(i, j) && m.deny[meta[j].uid]) changedRow = true; });
        if (changedRow) n++;
      });
      return n;
    }
    function rulesSection() {
      var det = el('details', 'ae-rulesec');
      if (rulesOpen) det.open = true;
      det.addEventListener('toggle', function () { rulesOpen = det.open; });
      var n = customCount(), sum = el('summary', null, 'Aturan belok dan mode lengan ');
      sum.appendChild(el('span', 'ae-badge' + (n ? ' on' : ''), n ? n + ' lengan diatur' : 'bawaan: semua boleh'));
      det.appendChild(sum);
      det.appendChild(el('p', 'ae-rnote', 'Baris = lengan asal, kolom = lengan tujuan. Tanda ✓ berarti kendaraan boleh belok ke sana. Putar balik tidak didukung.'));
      var tbl = el('table', 'ae-matrix'), head = el('tr');
      head.appendChild(el('th', null, 'Dari ↓  Ke →'));
      arms.forEach(function (_, j) { head.appendChild(el('th', null, String(j + 1))); });
      head.appendChild(el('th', null, 'Mode lengan'));
      tbl.appendChild(head);
      var dead = [];
      arms.forEach(function (_, i) {
        var m = meta[i], tr = el('tr'), th = el('th', 'ae-rowh'), allowed = 0;
        th.appendChild(el('b', 'ae-num', String(i + 1)));
        tr.appendChild(th);
        arms.forEach(function (__, j) {
          var td = el('td');
          if (j === i) td.appendChild(el('span', 'ae-na', '–'));
          else if (m.mode === 'HANYA_KELUAR' || meta[j].mode === 'HANYA_MASUK') {
            var off = el('span', 'ae-na', '·');
            off.title = m.mode === 'HANYA_KELUAR' ? 'Lengan ' + (i + 1) + ' hanya keluar' : 'Lengan ' + (j + 1) + ' hanya masuk, tidak bisa jadi tujuan';
            td.appendChild(off);
          } else {
            var on = !m.deny[meta[j].uid]; if (on) allowed++;
            var c = btn(on ? '✓' : '✕', 'Dari lengan ' + (i + 1) + ' ke lengan ' + (j + 1) + ': ' + (on ? 'boleh' : 'dilarang') + ' · klik untuk mengubah', function () {
              if (m.deny[meta[j].uid]) delete m.deny[meta[j].uid]; else m.deny[meta[j].uid] = true;
              msg = ''; changed();
            });
            c.className = 'ae-cell' + (on ? ' on' : '');
            c.setAttribute('aria-pressed', on ? 'true' : 'false');
            td.appendChild(c);
          }
          tr.appendChild(td);
        });
        if (m.mode !== 'HANYA_KELUAR' && !allowed) dead.push(i + 1);
        var tdm = el('td'), sel = el('select', 'ae-mode');
        sel.setAttribute('aria-label', 'Mode lengan ' + (i + 1));
        MODES.forEach(function (md) { var op = el('option', null, md[1]); op.value = md[0]; if (m.mode === md[0]) op.selected = true; sel.appendChild(op); });
        sel.addEventListener('change', function () { m.mode = sel.value; msg = ''; changed(); });
        tdm.appendChild(sel); tr.appendChild(tdm);
        tbl.appendChild(tr);
      });
      det.appendChild(tbl);
      if (dead.length) det.appendChild(el('p', 'ae-warn', 'Lengan ' + dead.join(', ') + ' belum punya tujuan: kendaraan dari sana tidak bisa ke mana pun. Beri minimal satu ✓ atau ubah modenya menjadi hanya keluar.'));
      return det;
    }

    function render() {
      if (!alive) return;
      drawLines();
      if (!ui) return;
      while (ui.firstChild) ui.removeChild(ui.firstChild);
      if (rulesHost && rulesHost !== ui) while (rulesHost.firstChild) rulesHost.removeChild(rulesHost.firstChild);
      var bar = el('div', 'ae-bar');
      if (!fixed) bar.appendChild(btn('+ Lengan', 'Mulai menggambar lengan berikutnya', function () { startArm(null); }));
      if (cur >= 0) {
        bar.appendChild(btn('Selesai', 'Akhiri lengan ini (Esc)', function () { finish(); }));
        bar.appendChild(btn('Urungkan titik', 'Hapus titik terakhir', undo, !arms[cur].length));
      } else {
        bar.appendChild(btn('Rapikan', 'Buang titik goyang di semua lengan; titik tikungan tidak dibuang', tidyAll, !arms.some(function (a) { return a.length >= 3; })));
      }
      if (!fixed) bar.appendChild(btn('Hapus semua', 'Hapus seluruh lengan', clearAll, !arms.length));
      ui.appendChild(bar);
      var hint = el('p', 'ae-hint');
      hint.setAttribute('role', 'status');
      hint.textContent = msg || (cur >= 0
        ? 'Lengan ' + (cur + 1) + ': klik di sepanjang jalan, dari tengah persimpangan ke luar. Kalau sudah, tekan Selesai.'
        : arms.some(function (a) { return a.length; })
          ? 'Tarik titik putih untuk membelokkan jalan, tarik tanda + di tengah garis untuk menambah tikungan, klik kanan titik untuk menghapusnya.'
          : 'Tekan "+ Lengan", lalu klik di sepanjang jalan di peta.');
      if (undoSnap && cur < 0) { hint.appendChild(document.createTextNode(' ')); hint.appendChild(btn('Batalkan', 'Kembalikan titik sebelum dirapikan', untidy)); }
      ui.appendChild(hint);
      var list = el('ul', 'ae-list');
      var nm = names();
      arms.forEach(function (pts, i) {
        var li = el('li', i === cur ? 'cur' : '');
        li.appendChild(el('b', 'ae-num', String(i + 1)));
        li.appendChild(el('span', 'ae-name', (fixed ? nm[i] + ' · ' : '') + (pts.length ? pts.length + ' titik' : 'belum digambar')));
        li.appendChild(btn('Ulang', 'Hapus garis lengan ini lalu gambar lagi', function () { startArm(i); }));
        li.appendChild(btn(fixed ? 'Kosongkan' : 'Hapus', 'Hapus lengan ini', function () { removeArm(i); }));
        list.appendChild(li);
      });
      ui.appendChild(list);
      if (arms.length >= 2 && cur < 0 && arms.some(function (a) { return a.length || fixed; })) (rulesHost || ui).appendChild(rulesSection());
    }

    var onKey = function (e) { if (e.key === 'Escape' && cur >= 0) finish(); };
    document.addEventListener('keydown', onKey);
    map.on('click', function (e) { addPoint(e.latlng); });

    var api = {
      isDrawing: function () { return cur >= 0; },
      names: names,
      count: function () { return fixed ? fixed.length : arms.filter(function (a) { return a.length; }).length; },
      // { namaLengan: [[lat,lon],...] } hanya lengan yang sudah digambar
      paths: function () {
        var out = {}, nm = names();
        arms.forEach(function (pts, i) { if (pts.length) out[nm[i]] = pts.map(function (p) { return [p[0], p[1]]; }); });
        return out;
      },
      setPaths: function (list) {   // list: array of [[lat,lon],..]; hanya mode bebas
        if (fixed) return;
        finish(true);
        arms = list.slice(0, MAX_ARMS).map(function (pts) { return pts.slice(0, MAX_POINTS).map(function (p) { return [r7(p[0]), r7(p[1])]; }); });
        meta = arms.map(newMeta);
        msg = '';
        changed();
      },
      setPath: function (name, pts) {   // isi satu lengan (mode nama tetap)
        var i = names().indexOf(name);
        if (i < 0) return;
        if (cur === i) cur = -1;
        arms[i] = pts.slice(0, MAX_POINTS).map(function (p) { return [r7(p[0]), r7(p[1])]; });
        changed();
      },
      // { mode_lengan: {nama: mode}, aturan_belok: {nama: [tujuan]} } untuk dikirim ke server; hanya yang menyimpang dari bawaan
      rules: function () {
        var nm = names(), modes = {}, turns = {};
        meta.forEach(function (m, i) {
          if (m.mode !== 'DUA_ARAH') modes[nm[i]] = m.mode;
          if (m.mode === 'HANYA_KELUAR') return;
          var denied = false, list = [];
          arms.forEach(function (_, j) {
            if (j === i) return;
            var on = !m.deny[meta[j].uid];
            if (!on && meta[j].mode !== 'HANYA_MASUK') denied = true;
            if (on) list.push(nm[j]);
          });
          if (denied) turns[nm[i]] = list;
        });
        return { mode_lengan: modes, aturan_belok: turns };
      },
      setRules: function (modes, turns) {   // muat aturan tersimpan (mode_lengan / aturan_belok dari server, kunci = nama lengan)
        var nm = names();
        meta.forEach(function (m, i) {
          m.mode = modes && modes[nm[i]] ? modes[nm[i]] : 'DUA_ARAH';
          m.deny = {};
          var list = turns && turns[nm[i]];
          if (Array.isArray(list)) arms.forEach(function (_, j) { if (j !== i && list.indexOf(nm[j]) < 0) m.deny[meta[j].uid] = true; });
        });
        render();
      },
      tidy: tidyAll,
      setMessage: function (m) { msg = m || ''; render(); },
      redraw: render,
      finish: finish,
      startArm: startArm,
      destroy: function () { alive = false; document.removeEventListener('keydown', onKey); if (rulesHost) while (rulesHost.firstChild) rulesHost.removeChild(rulesHost.firstChild); layer.clearLayers(); map.removeLayer(layer); },
    };
    render();
    return api;
  }

  return { create: create, MAX_ARMS: MAX_ARMS, tidyKeep: tidyKeep, tidyPoints: tidyPoints, curveLL: curveLL };
});
