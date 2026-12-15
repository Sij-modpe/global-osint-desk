#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GEOINT 地理空间与时空物理核验模块单元测试集（纯标准库离线天体校验、二进制 EXIF、Overpass 与交互地图）。
GEOINT Spatiotemporal & Geolocation Engine Unit Test Suite (100% Python 3 Stdlib).
"""

from __future__ import annotations

import contextlib
import http.server
import io
import json
import socketserver
import struct
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import geoint  # noqa: E402
import osint  # noqa: E402


def _build_synthetic_exif_jpeg(
    make_str: str = "DJI",
    software_str: str = "Adobe Photoshop 2026",
    lat_dms: tuple = (47, 50, 24),
    lon_dms: tuple = (35, 8, 24),
) -> bytes:
    """用 struct 构造合法的含 Little-Endian TIFF IFD0 + GPSInfo 段的最小 JPEG 二进制样本。
    Build a minimal valid JPEG binary with APP1 EXIF (`II` little-endian) & GPS rational tags.
    """
    endian = "<"
    # TIFF 布局：
    # [0..8)   TIFF Header: 'II', 42, offset_ifd0=8
    # [8..50)  IFD0: 3 entries (Make=0x010F, Software=0x0131, GPSInfoOffset=0x8825) + next_ifd=0 (2 + 3*12 + 4 = 42 bytes)
    # [50..104) GPS IFD: 4 entries (LatRef=1, Lat=2, LonRef=3, Lon=4) + next_ifd=0 (2 + 4*12 + 4 = 54 bytes)
    # [104..)  Data heap for >4B strings & rationals
    heap = bytearray()
    heap_base = 104

    def alloc(data_bytes: bytes) -> int:
        off = heap_base + len(heap)
        heap.extend(data_bytes)
        if len(heap) % 2 == 1:
            heap.append(0)
        return off

    make_b = make_str.encode("ascii") + b"\x00"
    sw_b = software_str.encode("ascii") + b"\x00"
    sw_off = alloc(sw_b)

    lat_rat = b"".join(struct.pack(endian + "II", int(v), 1) for v in lat_dms)
    lon_rat = b"".join(struct.pack(endian + "II", int(v), 1) for v in lon_dms)
    lat_off = alloc(lat_rat)
    lon_off = alloc(lon_rat)

    tiff_head = struct.pack(endian + "2sHI", b"II", 42, 8)

    # Make ("DJI\0") 刚好 4 字节，内联存储
    make_inline = make_b.ljust(4, b"\x00")[:4]
    ifd0 = struct.pack(endian + "H", 3)
    ifd0 += struct.pack(endian + "HHI4s", 0x010F, 2, len(make_b), make_inline)
    ifd0 += struct.pack(endian + "HHII", 0x0131, 2, len(sw_b), sw_off)
    ifd0 += struct.pack(endian + "HHII", 0x8825, 4, 1, 50)
    ifd0 += struct.pack(endian + "I", 0)

    gps_ifd = struct.pack(endian + "H", 4)
    gps_ifd += struct.pack(endian + "HHI4s", 0x0001, 2, 2, b"N\x00\x00\x00")
    gps_ifd += struct.pack(endian + "HHII", 0x0002, 5, 3, lat_off)
    gps_ifd += struct.pack(endian + "HHI4s", 0x0003, 2, 2, b"E\x00\x00\x00")
    gps_ifd += struct.pack(endian + "HHII", 0x0004, 5, 3, lon_off)
    gps_ifd += struct.pack(endian + "I", 0)

    tiff_blob = tiff_head + ifd0 + gps_ifd + bytes(heap)
    app1_payload = b"Exif\x00\x00" + tiff_blob
    app1_seg = b"\xff\xe1" + struct.pack(">H", len(app1_payload) + 2) + app1_payload
    return b"\xff\xd8" + app1_seg + b"\xff\xd9"


class _MockGeoAPIHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        return

    def do_POST(self):  # noqa: N802
        # 模拟 Overpass API 返回：两个距离极近 (<30m) 的同路口要素 + 一个 2km 外的独立候选点
        length = int(self.headers.get("Content-Length", "0"))
        _ = self.rfile.read(length)
        payload = {
            "elements": [
                {"type": "node", "id": 101, "lat": 47.51230, "lon": 34.58550, "tags": {"power": "substation", "name": "Північна 330kV"}},
                {"type": "way", "id": 102, "center": {"lat": 47.51245, "lon": 34.58560}, "tags": {"power": "substation"}},
                {"type": "node", "id": 209, "lat": 47.53500, "lon": 34.61000, "tags": {"power": "substation", "name": "Східна"}},
            ]
        }
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        # 模拟 Open-Meteo 历史全天浓云降雪响应
        payload = {
            "hourly": {
                "temperature_2m": [-3.5, -2.0, -1.2, -2.8],
                "precipitation": [1.2, 2.4, 0.8, 0.5],
                "snowfall": [1.0, 2.1, 0.7, 0.4],
                "cloud_cover": [96, 98, 100, 95],
            }
        }
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class _ThreadedGeoServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True


class TestGeointEngine(unittest.TestCase):
    """全面验证太阳天体阴影证伪、时间反推、二进制 EXIF、Overpass 聚类与交互复核地图输出。"""

    def test_solar_shadow_geometry_and_time_inversion(self):
        # 1. 基辅冬至前夕当地正午 (50.4501N, 30.5234E, 2026-12-15 10:00 UTC)
        # 太阳应在正南附近 (~180°)，物体阴影必朝正北 (~0° / 360°)，且低高度角导致影长 > 3 倍物高
        dt = geoint.parse_iso_to_utc("2026-12-15T12:00:00+02:00")
        sol = geoint.compute_solar_position(50.4501, 30.5234, dt)
        self.assertTrue(sol["is_daylight"])
        self.assertAlmostEqual(sol["solar_azimuth_deg"], 180.0, delta=4.0)
        self.assertTrue(sol["shadow_azimuth_deg"] <= 4.0 or sol["shadow_azimuth_deg"] >= 356.0)
        self.assertGreater(sol["shadow_to_height_ratio"], 3.0)

        # 正向核验：实测朝北阴影 (1°) 应判 CONSISTENT；若画面影子朝正南 (180°) 必判 FALSIFIED
        ok_claim = geoint.verify_shadow_claim(50.4501, 30.5234, dt, observed_shadow_azimuth=1.0)
        self.assertEqual(ok_claim["verdict"], "CONSISTENT")

        fake_claim = geoint.verify_shadow_claim(50.4501, 30.5234, dt, observed_shadow_azimuth=180.0)
        self.assertEqual(fake_claim["verdict"], "FALSIFIED")

        # 夜间证伪：声称半夜拍出日光阴影 -> 一票否决
        night_dt = geoint.parse_iso_to_utc("2026-12-15T23:30:00+02:00")
        night_claim = geoint.verify_shadow_claim(50.4501, 30.5234, night_dt, observed_shadow_azimuth=10.0)
        self.assertEqual(night_claim["verdict"], "FALSIFIED")

        # 反向时间窗求解：给定正北阴影 (0°)，反推最佳时刻应落在 09:30~10:30 UTC 之间
        inv = geoint.invert_time_window_from_shadow(
            lat=50.4501,
            lon=30.5234,
            date_str="2026-12-15",
            observed_shadow_azimuth=0.0,
            azimuth_tolerance_deg=8.0,
        )
        self.assertTrue(inv["possible"])
        self.assertTrue(inv["best_fit"]["best_utc"].startswith(("09:", "10:")))

    def test_binary_jpeg_exif_gps_and_tamper_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            jpg_p = Path(tmp) / "evidence.jpg"
            jpg_p.write_bytes(_build_synthetic_exif_jpeg())

            info = geoint.extract_image_forensics(jpg_p)
            self.assertEqual(info["format"], "JPEG")
            self.assertTrue(info["has_exif"])
            self.assertEqual(info["metadata"]["Make"], "DJI")
            self.assertAlmostEqual(info["gps"]["latitude"], 47.84, places=4)
            self.assertAlmostEqual(info["gps"]["longitude"], 35.14, places=4)
            self.assertTrue(any("Photoshop" in w for w in info["tamper_warnings"]))

            png_p = Path(tmp) / "screen.png"
            png_p.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            png_info = geoint.extract_image_forensics(png_p)
            self.assertEqual(png_info["format"], "PNG")
            self.assertTrue(any("PNG" in w for w in png_info["tamper_warnings"]))

    def test_overpass_ql_clustering_and_weather_cross_check(self):
        ql = geoint.build_overpass_topology_query(
            features=["railway", "substation:200", "bridge:120"],
            bbox_swne=(47.40, 34.40, 47.65, 34.80),
        )
        self.assertIn("around.f0:200", ql)
        self.assertIn("around.f1:120", ql)

        # 超大跨度 bbox 应被主动拦截以保护公共接口
        with self.assertRaises(ValueError):
            geoint.build_overpass_topology_query(["railway"], (10.0, 10.0, 25.0, 25.0))

        srv = _ThreadedGeoServer(("127.0.0.1", 0), _MockGeoAPIHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            ovp_res = geoint.search_overpass_topology(
                features=["railway", "substation:200"],
                bbox_swne=(47.40, 34.40, 47.65, 34.80),
                endpoint=f"http://127.0.0.1:{port}/api/interpreter",
            )
            # 3 个原始要素中前两个相距 < 20m，应聚类合并为 2 个独立候选靶点
            self.assertEqual(ovp_res["raw_element_count"], 3)
            self.assertEqual(ovp_res["candidate_count"], 2)
            self.assertEqual(ovp_res["credibility_cap_without_human_review"], "2")

            w_res = geoint.fetch_historical_weather(
                47.5123, 34.5855, "2026-12-09", endpoint=f"http://127.0.0.1:{port}/v1/archive"
            )
            self.assertTrue(w_res["overcast_all_day"])
            self.assertIn("浓云覆盖", w_res["shadow_feasibility_hint"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_interactive_map_and_geojson_cli_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_html = Path(tmp) / "review_map.html"
            cands_file = Path(tmp) / "cands.json"
            cands_file.write_text(
                json.dumps(
                    [
                        {"id": "CAND-01", "name": "北岸 330kV 变电站一号门区", "latitude": 47.5123, "longitude": 34.5855},
                        {"id": "CAND-02", "name": "东侧备用开关站", "latitude": 47.5141, "longitude": 34.5892},
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = osint.main(
                    [
                        "geoint", "map",
                        "--title", "第聂伯河北岸变电站定位复核",
                        "--lat", "47.5123",
                        "--lon", "34.5855",
                        "--granularity", "L4",
                        "--time", "2026-12-09T11:00:00+02:00",
                        "--candidates-json", str(cands_file),
                        "-o", str(out_html),
                    ]
                )
            self.assertEqual(rc, 0)
            summary = json.loads(buf.getvalue())
            self.assertEqual(summary["granularity"], "L4")
            self.assertEqual(summary["credibility_cap_without_human_review"], "x2")
            self.assertTrue(out_html.is_file())

            html_text = out_html.read_text(encoding="utf-8")
            # 确认四套免 Key 底图与物理阴影辅助线均已写入交互 HTML
            self.assertIn("World_Imagery", html_text)
            self.assertIn("tile.openstreetmap.org", html_text)
            self.assertIn("opentopomap.org", html_text)
            self.assertIn("cartocdn.com", html_text)
            self.assertIn("sun_ray_origin", html_text)
            self.assertIn("suncalc.org", html_text)

            geojson_path = Path(summary["geojson_file"])
            self.assertTrue(geojson_path.is_file())
            gj = json.loads(geojson_path.read_text(encoding="utf-8"))
            self.assertEqual(gj["type"], "FeatureCollection")
            # 1 个 32 边形误差收敛圈 + 2 个候选点 = 3 个要素
            self.assertEqual(len(gj["features"]), 3)

            preview_url = summary["geojson_io_preview_url"]
            self.assertTrue(preview_url.startswith("https://geojson.io/#data=data:application/json,"))
            encoded_part = preview_url.split("data:application/json,", 1)[1]
            decoded_gj = json.loads(urllib.parse.unquote(encoded_part))
            self.assertEqual(len(decoded_gj["features"]), 3)


if __name__ == "__main__":
    unittest.main()
