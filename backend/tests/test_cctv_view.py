"""Pilihan tampilan dashboard: Animasi | CCTV (hanya frontend, memakai payload yang sudah ada)."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"
TEMPLATE = Path(__file__).resolve().parents[1] / "app" / "templates" / "dashboard.html"
ADMIN_CSS = STATIC / "admin.css"


def test_dashboard_has_view_switch(client):
    page = client.get("/dashboard").text
    assert 'id="viewAnim"' in page and 'id="viewCctv"' in page
    assert "Diagram skematik persimpangan aktif" in page


def test_view_switch_reads_existing_snapshots_only():
    js = (STATIC / "dashboard.js").read_text(encoding="utf-8")
    assert "renderCctvWall" in js and "item.snapshots" in js
    assert "sinapsis_view" in js
    css = (STATIC / "dashboard.css").read_text(encoding="utf-8")
    assert ".cctv-wall" in css and ".view-seg" in css


def test_dashboard_reuses_video_media_for_unchanged_source():
    js = (STATIC / "dashboard.js").read_text(encoding="utf-8")
    assert "function updateCctvMedia" in js
    assert 'media.getAttribute("src") === source' in js
    assert "var reusableCctvWall" in js
    assert "media.loop = true;" in js
    assert '"timeupdate"' in js
    assert "body.timeline_counts" in js


def test_cctv_wall_overlays_follow_live_lane_telemetry_and_signal():
    js = (STATIC / "dashboard.js").read_text(encoding="utf-8")
    wall_start = js.index("function renderCctvWall(")
    wall_end = js.index("\n  function appendDiagramStatus(", wall_start)
    wall = js[wall_start:wall_end]
    assert 'var detectionCountForLane = detectionCount(item, arah);' in wall
    assert 'cameraLabel.textContent = cctvCountText(' in wall
    assert 'el("span", "cctv-noimg", "Belum ada feed")' in wall
    assert 'bindCctvTimeline(' in wall
    assert "figcaption" not in wall
    assert "cctvLaneText" not in js
    assert 'var labelPrefix = "CAM " + (i + 1) + " · " + arah + " · ";' in wall
    assert 'String(lane.sinyal || "").toUpperCase() === "HIJAU"' in js
    assert 'signal.textContent = on ? "HIJAU" : "MERAH";' in js
    realtime_start = js.index("function onRealtimeData(data)")
    realtime_end = js.index("\n  function tick(", realtime_start)
    assert "render(data);" in js[realtime_start:realtime_end]
    assert "onRealtimeData(JSON.parse(event.data))" in js


def test_dashboard_poll_interval_options_are_between_11_and_15_seconds():
    html = TEMPLATE.read_text(encoding="utf-8")
    assert '<option value="11000">11 detik</option>' in html
    assert '<option value="12000" selected>12 detik</option>' in html
    assert '<option value="15000">15 detik</option>' in html
    assert 'value="3000"' not in html


def test_cctv_video_slots_contain_full_frames_on_black_background():
    css = (STATIC / "dashboard.css").read_text(encoding="utf-8")
    assert ".cctv-screen img,\n.cctv-screen video" in css
    assert ".cctv-snapshot img,\n.cctv-snapshot video" in css
    assert "object-fit: contain !important;" in css
    assert "object-fit: cover" not in css
    assert css.count("background-color: #000;") >= 3

    def rule(selector):
        start = css.index(selector)
        return css[start:css.index("}", start)]

    grid = rule(".cctv-grid {")
    assert "display: grid;" in grid
    assert "grid-template-columns: repeat(2, 1fr);" in grid
    assert "gap: 8px;" in grid
    assert "align-items: center;" in grid
    assert "height: auto;" in grid
    assert "max-height:" not in grid

    for selector in (".cctv-tile {", ".cctv-screen {", ".cctv-snapshot {"):
        slot = rule(selector)
        assert "max-height:" not in slot
    assert "height: auto;" in rule(".cctv-tile {")
    assert "height: auto;" in rule(".cctv-snapshot {")
    assert "aspect-ratio: 16 / 9;" in rule(".cctv-tile {")
    assert "aspect-ratio: 16 / 9;" in rule(".cctv-snapshot {")
    assert "height: 100%;" in rule(".cctv-screen {")

    wall = rule(".cctv-wall {")
    assert "display: grid;" in wall
    assert "grid-template-columns: 1fr 1fr;" in wall
    assert "gap: 8px;" in wall
    assert "align-items: center;" in wall
    assert "height: auto;" in wall
    assert "max-height:" not in wall

    tile = rule(".cctv-tile {")
    assert "display: flex;" in tile
    assert "align-items: center;" in tile
    assert "justify-content: center;" in tile
    assert "position: relative;" in tile
    assert "border-radius: 8px;" in tile
    assert "overflow: hidden;" in tile

    screen = rule(".cctv-screen {")
    assert "width: 100%;" in screen
    assert "height: 100%;" in screen
    assert "display: flex;" in screen
    assert "align-items: center;" in screen
    assert "justify-content: center;" in screen
    assert "overflow: hidden;" not in screen

    wall_media = rule(".cctv-screen img,\n.cctv-screen video {")
    assert "width: 100%;" in wall_media
    assert "height: 100%;" in wall_media
    assert "object-fit: contain !important;" in wall_media
    assert "display: block;" in wall_media
    assert "margin: auto;" in wall_media

    snapshot_media = rule(".cctv-snapshot img,\n.cctv-snapshot video {")
    assert "width: 100%;" in snapshot_media
    assert "height: 100%;" in snapshot_media
    assert "object-fit: contain;" in snapshot_media

    assert "border-radius: 8px;" in rule(".cctv-snapshot {")
    assert "position: absolute;" in rule(".cctv-cam,\n.cctv-sig {")
    assert "z-index: 10;" in rule(".cctv-cam,\n.cctv-sig {")
    assert "left: 6px;" in rule(".cctv-cam {")
    assert ".cctv-tile figcaption" not in css

    js = (STATIC / "dashboard.js").read_text(encoding="utf-8")
    assert 'media.style.setProperty("object-fit", "contain", "important")' in js
    assert "object-fit: cover" not in js


def test_admin_vision_previews_preserve_media_aspect_ratio():
    css = ADMIN_CSS.read_text(encoding="utf-8")

    def rule(selector):
        start = css.index(selector)
        return css[start:css.index("}", start)]

    preview = rule(".vision-preview {")
    assert "aspect-ratio: 16 / 9;" in preview
    for selector in (".vision-media {", ".vision-placeholder-image {"):
        media = rule(selector)
        assert "object-fit: contain;" in media
        assert "object-fit: cover;" not in media


def test_admin_video_upload_limit_and_trim_notice_are_present():
    js = (STATIC / "admin_intersections.js").read_text(encoding="utf-8")
    assert "40 * 1024 * 1024" in js
    assert "file.size > MAX_VIDEO_UPLOAD_BYTES" in js
    assert "Ukuran video maksimal 40 MB." in js
    assert "body.trimmed === true" in js
    assert "Video melebihi 60 detik" in js
