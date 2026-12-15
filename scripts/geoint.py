#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""开源地理空间与时空物理核验引擎 / Zero-Dependency Spatiotemporal & Geolocation Engine (`geoint.py`).

设计哲学与三段式人机协同架构 / Design Philosophy & 3-Stage Hybrid Architecture:
本模块践行「多模态抽拓扑线索 -> 确定性程序筛坐标与算物理约束 -> 输出收敛区间交互地图供人工终核」闭环，
100% 采用 Python 3 标准库实现（零 GDAL / Pillow / GeoPandas 第三方依赖）：
Implements the deterministic middle layer of OSINT geolocation in 100% Python 3 stdlib:

1. 天体物理与太阳阴影几何硬核验（NOAA Solar Position Algorithm，`~0.05°` 精度）：
   离线计算全球任意经纬度与 UTC 时间下的太阳方位角（Azimuth）、高度角（Elevation）、理论阴影朝向角与
   物影长度比（Shadow-to-Height Ratio），支持实测阴影物理证伪与**已知阴影朝向反推当日拍摄时间窗**。
   Offline NOAA astronomical formulas computing solar azimuth, elevation, shadow bearing, and
   shadow-length ratio, plus time-window inversion from observed shadow direction.

2. 纯标准库二进制 JPEG EXIF / TIFF IFD 解析器（`struct` 字节级取证）：
   直接解析 JPEG `APP1 (0xFFE1)` 段中的 Little/Big-Endian TIFF 头、IFD0、ExifIFD 与 GPSInfo，
   提取相机型号、篡改软件痕迹（如 Photoshop）、原始拍摄时间及 DMS 度分秒 GPS 坐标与镜头罗盘朝向。
   Byte-level `struct` parser reading JPEG EXIF metadata, editing software traces, and GPS tags.

3. 多语种地理编码 + OSM Overpass 空间拓扑交集检索（免 Key 开放空间数据库）：
   将多模态提取的多个地物线索（如“铁路 150m 内有变电站且 200m 内有桥梁”）自动编译为链式 `around:<radius>`
   Overpass QL 语句，经空间距离聚类去重后从数千平方公里枚举出个位数候选坐标点。
   Compiles multi-feature spatial proximity constraints into chained Overpass QL queries.

4. 历史逐小时气象交叉核验（免 Key Open-Meteo Archive API）：
   查询候选坐标在声称拍摄日的实测云量、降雨、降雪与气温，一票证伪“暴雪阴雨日拍出晴天锐利长影”。
   Cross-checks claimed capture dates against hourly historical cloud cover, rain, and snowfall.

5. L1–L6 动态误差半径诚实表达 + 单文件交互式核验地图工作台（`geoint_map.html` & `geojson.io`）：
   严禁在证据不足时伪报米级单点坐标；自动生成免 Key 四底图切换（Esri 高清卫片 / OSM 街道 / OpenTopo 地形 /
   CARTO 情报暗色）的独立 HTML 地图（含半透明误差收敛圈、太阳/阴影矢量线与 Google/Yandex/SunCalc 复核深链）
   以及标准 `.geojson` 与免部署 `geojson.io` 预览链接。
   Generates a standalone 4-basemap Leaflet review map (`geoint_map.html`) with error-radius
   convergence circles, solar/shadow vector rays, street-view deep links, and GeoJSON outputs.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import re
import struct
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import config_loader  # noqa: E402

UA = "OSINT-Desk-GEOINT/2.0 (Standard-Library Research Client; +https://github.com/Sij-modpe/global-osint-desk)"

# 六级定位颗粒度阶梯规范：(默认代表误差半径米数, 未经人工街景/卫片像素终核时的最高信息可信度封顶说明)
# 6-Level Geolocation Granularity Ladder preventing fake decimal-degree precision hallucinations
GRANULARITY_SPECS: Dict[str, Dict[str, Any]] = {
    "L1": {"label": "国家 / 气候文化带级", "default_radius_m": 250000, "credibility_cap": "3", "note": "仅限宏观背景，禁作具体事件定位依据"},
    "L2": {"label": "省州 / 城市群级", "default_radius_m": 35000, "credibility_cap": "3", "note": "区域范围锚定，需补充局部线索继续收敛"},
    "L3": {"label": "城区 / 乡镇 / 交通走廊级", "default_radius_m": 5000, "credibility_cap": "3", "note": "中观收敛区间，尚不足以确认具体受损建筑"},
    "L4": {"label": "街区 / 路口 / 设施园区级", "default_radius_m": 300, "credibility_cap": "2", "note": "程序拓扑筛查典型颗粒度，建议人工切卫片做建筑级终核"},
    "L5": {"label": "单栋建筑 / 镜头朝向级", "default_radius_m": 30, "credibility_cap": "1", "note": "须具备同视角街景或高清卫片几何特征逐点吻合（经人工或双源确认可评 x1）"},
    "L6": {"label": "房间窗口 / 米级视线交会级", "default_radius_m": 5, "credibility_cap": "1", "note": "须经人工多遮挡物视线三角测量（Line-of-Sight Triangulation）确认"},
}

# 常用 OSINT 地面目标语义词 -> OpenStreetMap Overpass QL 标签选择器映射表
# High-frequency OSINT tactical landmark presets -> OSM Overpass tag selectors
OSM_FEATURE_PRESETS: Dict[str, str] = {
    "railway": '["railway"~"^(rail|level_crossing|station)$"]',
    "level_crossing": '["railway"="level_crossing"]',
    "bridge": '["bridge"="yes"]',
    "fuel": '["amenity"="fuel"]',
    "gas_station": '["amenity"="fuel"]',
    "substation": '["power"~"^(substation|plant|generator)$"]',
    "power_tower": '["power"="tower"]',
    "water": '["natural"="water"]',
    "river": '["waterway"~"^(river|canal)$"]',
    "hospital": '["amenity"="hospital"]',
    "school": '["amenity"="school"]',
    "worship": '["amenity"="place_of_worship"]',
    "mosque": '["amenity"="place_of_worship"]["religion"="muslim"]',
    "church": '["amenity"="place_of_worship"]["religion"="christian"]',
    "roundabout": '["junction"="roundabout"]',
    "industrial": '["landuse"="industrial"]',
    "airfield": '["aeroway"~"^(aerodrome|runway|helipad)$"]',
    "tower": '["man_made"~"^(tower|communications_tower|water_tower|chimney)$"]',
    "chimney": '["man_made"="chimney"]',
    "water_tower": '["man_made"="water_tower"]',
    "pipeline": '["man_made"="pipeline"]',
}


# ============================================================================
# 1. 天体物理与太阳阴影几何算法 / NOAA Solar & Shadow Geometry Engine
# ============================================================================

def parse_iso_to_utc(ts_str: str) -> datetime:
    """解析带时区或 Z 后缀的 ISO 8601 时间字符串并统一转换为 UTC datetime。
    Parse ISO-8601 timestamp string (with 'Z' or '+HH:MM' offset) into UTC `datetime`.
    """
    cleaned = ts_str.strip()
    if cleaned.endswith(("Z", "z")):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _angular_diff_deg(a: float, b: float) -> float:
    """计算两个罗盘方位角（0–360°）之间的最小夹角（0–180°）。
    Compute minimal circular angular difference in degrees `[0, 180]`.
    """
    diff = abs((a - b) % 360.0)
    return 360.0 - diff if diff > 180.0 else diff


def compute_solar_position(lat: float, lon: float, dt_utc: datetime) -> Dict[str, Any]:
    """基于 NOAA 天体力学公式离线计算指定经纬度与 UTC 时刻的太阳位置与阴影几何参数。
    Compute high-precision solar azimuth, elevation, and shadow geometry via NOAA equations.

    数学原理 / Mathematical Principle:
    1. 将 UTC 时间换算为儒略日（Julian Day, JD）及自 J2000.0（2000-01-01 12:00 TT）起的儒略世纪数 `T`。
    2. 求太阳几何平黄经 `L0`、平近点角 `M` 与地球轨道偏心率 `e`，由中心差方程得太阳真黄经与视黄经 `lambda`。
    3. 结合黄赤交角 `epsilon` 求得太阳赤纬 `delta`（Declination）与均时差 `EoT`（Equation of Time，分钟）。
    4. 计算当地真太阳时（True Solar Time）与时角 `H`（Hour Angle），由球面三角学余弦与正切公式解出地平坐标系下的
       天顶角、大气折射修正后的**太阳高度角 `elevation_deg`** 及**太阳方位角 `azimuth_deg`（正北 0° 顺时针）**。
    5. 物体在水平地面投射的**阴影朝向角 `shadow_azimuth_deg = (azimuth_deg + 180) % 360`**，
       **理论影长与物高之比 `shadow_length_ratio = 1 / tan(elevation)`**。
    """
    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        raise ValueError(f"经纬度超出合法物理范围 / Coordinates out of bounds: lat={lat}, lon={lon}")

    utc = dt_utc.astimezone(timezone.utc)
    # 儒略日计算（Fliegel & Van Flandern 公历转 JD 公式）
    y, m, d = utc.year, utc.month, utc.day
    if m <= 2:
        y -= 1
        m += 12
    a = y // 100
    b = 2 - a + (a // 4)
    day_fraction = (utc.hour + utc.minute / 60.0 + (utc.second + utc.microsecond / 1e6) / 3600.0) / 24.0
    jd = math.floor(365.25 * (y + 4716)) + math.floor(30.6001 * (m + 1)) + d + b - 1524.5 + day_fraction
    t_century = (jd - 2451545.0) / 36525.0

    # 太阳轨道角度参数（度）
    geom_mean_long = (280.46646 + t_century * (36000.76983 + 0.0003032 * t_century)) % 360.0
    geom_mean_anom = 357.52911 + t_century * (35999.05029 - 0.0001537 * t_century)
    eccent = 0.016708634 - t_century * (0.000042037 + 0.0000001267 * t_century)

    m_rad = math.radians(geom_mean_anom)
    sun_eq_of_ctr = (
        math.sin(m_rad) * (1.914602 - t_century * (0.004817 + 0.000014 * t_century))
        + math.sin(2 * m_rad) * (0.019993 - 0.000101 * t_century)
        + math.sin(3 * m_rad) * 0.000289
    )
    sun_true_long = geom_mean_long + sun_eq_of_ctr
    omega = 125.04 - 1934.136 * t_century
    sun_app_long = sun_true_long - 0.00569 - 0.00478 * math.sin(math.radians(omega))

    mean_obliq = 23.0 + (26.0 + (21.448 - t_century * (46.815 + t_century * (0.00059 - t_century * 0.001813))) / 60.0) / 60.0
    obliq_corr = mean_obliq + 0.00256 * math.cos(math.radians(omega))

    obliq_rad = math.radians(obliq_corr)
    app_long_rad = math.radians(sun_app_long)

    # 太阳赤纬 delta 与均时差 EoT（分钟）
    declin_rad = math.asin(math.sin(obliq_rad) * math.sin(app_long_rad))
    declin_deg = math.degrees(declin_rad)

    var_y = math.tan(obliq_rad / 2.0) ** 2
    l0_rad = math.radians(geom_mean_long)
    eq_of_time_min = 4.0 * math.degrees(
        var_y * math.sin(2 * l0_rad)
        - 2.0 * eccent * math.sin(m_rad)
        + 4.0 * eccent * var_y * math.sin(m_rad) * math.cos(2 * l0_rad)
        - 0.5 * var_y * var_y * math.sin(4 * l0_rad)
        - 1.25 * eccent * eccent * math.sin(2 * m_rad)
    )

    # 真太阳时（分钟）与时角 H（度）
    utc_minutes = utc.hour * 60.0 + utc.minute + utc.second / 60.0
    true_solar_time_min = (utc_minutes + eq_of_time_min + 4.0 * lon) % 1440.0
    hour_angle_deg = (true_solar_time_min / 4.0 - 180.0)
    if hour_angle_deg < -180.0:
        hour_angle_deg += 360.0

    lat_rad = math.radians(lat)
    ha_rad = math.radians(hour_angle_deg)

    cos_zenith = (
        math.sin(lat_rad) * math.sin(declin_rad)
        + math.cos(lat_rad) * math.cos(declin_rad) * math.cos(ha_rad)
    )
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    zenith_deg = math.degrees(math.acos(cos_zenith))
    raw_elev_deg = 90.0 - zenith_deg

    # 标准大气折射修正 / Atmospheric refraction correction
    if raw_elev_deg > 85.0:
        refrac_deg = 0.0
    else:
        te = math.tan(math.radians(raw_elev_deg))
        if raw_elev_deg > 5.0:
            refrac_sec = 58.1 / te - 0.07 / (te ** 3) + 0.000086 / (te ** 5)
        elif raw_elev_deg > -0.575:
            refrac_sec = 1735.0 + raw_elev_deg * (-518.2 + raw_elev_deg * (103.4 + raw_elev_deg * (-12.79 + raw_elev_deg * 0.711)))
        else:
            refrac_sec = -20.772 / te
        refrac_deg = refrac_sec / 3600.0

    elevation_deg = raw_elev_deg + refrac_deg

    # 太阳方位角（正北 0° 顺时针 0–360°）
    denom = math.cos(lat_rad) * math.sin(math.radians(zenith_deg))
    if abs(denom) > 1e-7:
        cos_az = (math.sin(lat_rad) * cos_zenith - math.sin(declin_rad)) / denom
        cos_az = max(-1.0, min(1.0, cos_az))
        az_base = math.degrees(math.acos(cos_az))
        azimuth_deg = (540.0 - az_base) % 360.0 if hour_angle_deg > 0 else (az_base + 180.0) % 360.0
    else:
        azimuth_deg = 180.0 if lat >= 0 else 0.0

    is_daylight = elevation_deg > 0.0
    shadow_azimuth_deg = round((azimuth_deg + 180.0) % 360.0, 2) if is_daylight else None
    shadow_ratio = (
        round(1.0 / math.tan(math.radians(elevation_deg)), 3)
        if elevation_deg > 0.5
        else None
    )

    return {
        "latitude": round(lat, 6),
        "longitude": round(lon, 6),
        "timestamp_utc": utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "solar_azimuth_deg": round(azimuth_deg, 2),
        "solar_elevation_deg": round(elevation_deg, 2),
        "solar_declination_deg": round(declin_deg, 2),
        "equation_of_time_min": round(eq_of_time_min, 2),
        "is_daylight": is_daylight,
        "shadow_azimuth_deg": shadow_azimuth_deg,
        "shadow_to_height_ratio": shadow_ratio,
    }


def verify_shadow_claim(
    lat: float,
    lon: float,
    dt_utc: datetime,
    observed_shadow_azimuth: Optional[float] = None,
    observed_shadow_ratio: Optional[float] = None,
    azimuth_tolerance_deg: float = 15.0,
    ratio_tolerance_rel: float = 0.25,
) -> Dict[str, Any]:
    """将画面观测到的阴影朝向/影长比与声称时空坐标的天体理论值做硬证伪比对。
    Verify observed shadow bearing and length ratio against astronomical ground truth.
    """
    sol = compute_solar_position(lat, lon, dt_utc)
    verdict = "CONSISTENT"
    reasons: List[str] = []

    if not sol["is_daylight"]:
        verdict = "FALSIFIED"
        reasons.append(
            f"物理证伪：声称时刻 ({sol['timestamp_utc']}) 当地太阳处于地平线以下 "
            f"(高度角 {sol['solar_elevation_deg']}°)，不可能产生自然日光阴影！"
        )
    else:
        if observed_shadow_azimuth is not None and sol["shadow_azimuth_deg"] is not None:
            ang_err = round(_angular_diff_deg(observed_shadow_azimuth, sol["shadow_azimuth_deg"]), 2)
            sol["azimuth_error_deg"] = ang_err
            if ang_err > azimuth_tolerance_deg:
                verdict = "FALSIFIED"
                reasons.append(
                    f"阴影方位角不符：画面实测朝向 {observed_shadow_azimuth}° 与理论阴影朝向 "
                    f"{sol['shadow_azimuth_deg']}° 相差 {ang_err}°（超出容差 ±{azimuth_tolerance_deg}°）"
                )
            else:
                reasons.append(
                    f"阴影方位角吻合：实测 {observed_shadow_azimuth}° vs 理论 {sol['shadow_azimuth_deg']}°（误差 {ang_err}°）"
                )

        if observed_shadow_ratio is not None and sol["shadow_to_height_ratio"] is not None:
            theo_r = sol["shadow_to_height_ratio"]
            rel_err = abs(observed_shadow_ratio - theo_r) / max(theo_r, 0.01)
            sol["ratio_relative_error"] = round(rel_err, 3)
            if rel_err > ratio_tolerance_rel:
                verdict = "FALSIFIED"
                reasons.append(
                    f"物影长度比不符：实测影长/物高={observed_shadow_ratio} vs 理论值={theo_r} "
                    f"（相对偏差 {rel_err * 100:.1f}% > 容差 {ratio_tolerance_rel * 100:.0f}%）"
                )
            else:
                reasons.append(
                    f"物影长度比吻合：实测 {observed_shadow_ratio} vs 理论 {theo_r}"
                )

    sol["verdict"] = verdict
    sol["findings"] = reasons
    return sol


def invert_time_window_from_shadow(
    lat: float,
    lon: float,
    date_str: str,
    observed_shadow_azimuth: float,
    azimuth_tolerance_deg: float = 10.0,
    step_minutes: int = 5,
) -> Dict[str, Any]:
    """已知候选坐标、日期与画面阴影朝向角，以 5 分钟步长反推当日物理可能的拍摄 UTC 时间窗。
    Invert capture UTC time window on a given date from an observed shadow azimuth bearing.
    """
    base_dt = datetime.strptime(date_str[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    matching_slots: List[Tuple[str, float, float]] = []
    best_match: Optional[Dict[str, Any]] = None

    for minutes in range(0, 1440, max(1, step_minutes)):
        curr = base_dt + timedelta(minutes=minutes)
        sol = compute_solar_position(lat, lon, curr)
        if not sol["is_daylight"] or sol["shadow_azimuth_deg"] is None:
            continue
        err = _angular_diff_deg(observed_shadow_azimuth, sol["shadow_azimuth_deg"])
        if best_match is None or err < best_match["angular_error_deg"]:
            best_match = {
                "best_utc": curr.strftime("%H:%M UTC"),
                "angular_error_deg": round(err, 2),
                "solar_elevation_deg": sol["solar_elevation_deg"],
                "shadow_to_height_ratio": sol["shadow_to_height_ratio"],
            }
        if err <= azimuth_tolerance_deg:
            matching_slots.append((curr.strftime("%H:%M"), round(err, 2), sol["solar_elevation_deg"]))

    return {
        "latitude": lat,
        "longitude": lon,
        "date": date_str[:10],
        "observed_shadow_azimuth_deg": observed_shadow_azimuth,
        "tolerance_deg": azimuth_tolerance_deg,
        "possible": len(matching_slots) > 0,
        "utc_window_start": matching_slots[0][0] + " UTC" if matching_slots else None,
        "utc_window_end": matching_slots[-1][0] + " UTC" if matching_slots else None,
        "best_fit": best_match,
    }


# ============================================================================
# 2. 纯标准库二进制 JPEG EXIF 取证解析器 / Stdlib Binary JPEG EXIF Parser
# ============================================================================

# TIFF 数据类型单元素字节长度表 / Byte sizes per TIFF field data type
_TIFF_TYPE_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}

_IFD0_TAGS = {
    0x010F: "Make",
    0x0110: "Model",
    0x0131: "Software",
    0x0132: "DateTime",
    0x8769: "ExifOffset",
    0x8825: "GPSInfoOffset",
}

_EXIF_TAGS = {
    0x9003: "DateTimeOriginal",
    0x9004: "DateTimeDigitized",
    0x9011: "OffsetTimeOriginal",
    0xA420: "ImageUniqueID",
    0xA434: "LensModel",
}

_GPS_TAGS = {
    0x0001: "GPSLatitudeRef",
    0x0002: "GPSLatitude",
    0x0003: "GPSLongitudeRef",
    0x0004: "GPSLongitude",
    0x0005: "GPSAltitudeRef",
    0x0006: "GPSAltitude",
    0x0011: "GPSImgDirection",
    0x001D: "GPSDateStamp",
}


def _parse_tiff_value(buf: bytes, endian: str, dtype: int, count: int, val_offset_bytes: bytes) -> Any:
    unit = _TIFF_TYPE_SIZES.get(dtype)
    if not unit:
        return None
    total_len = unit * count
    if total_len <= 4:
        raw = val_offset_bytes[:total_len]
    else:
        off = struct.unpack(endian + "I", val_offset_bytes)[0]
        if off + total_len > len(buf):
            return None
        raw = buf[off : off + total_len]

    if dtype == 2:  # ASCII 字符串
        return raw.rstrip(b"\x00").decode("utf-8", errors="replace").strip()
    if dtype == 1:  # BYTE
        vals = list(raw)
        return vals[0] if count == 1 else vals
    if dtype == 3:  # SHORT
        vals = list(struct.unpack(endian + f"{count}H", raw))
        return vals[0] if count == 1 else vals
    if dtype == 4:  # LONG
        vals = list(struct.unpack(endian + f"{count}I", raw))
        return vals[0] if count == 1 else vals
    if dtype == 5:  # RATIONAL (无符号分子/分母对，用于 GPS 度分秒)
        pairs = []
        for i in range(count):
            num, den = struct.unpack(endian + "II", raw[i * 8 : (i + 1) * 8])
            pairs.append((num / den) if den != 0 else 0.0)
        return pairs[0] if count == 1 else pairs
    if dtype == 10:  # SRATIONAL
        pairs = []
        for i in range(count):
            num, den = struct.unpack(endian + "ii", raw[i * 8 : (i + 1) * 8])
            pairs.append((num / den) if den != 0 else 0.0)
        return pairs[0] if count == 1 else pairs
    return None


def _read_ifd_dict(buf: bytes, endian: str, ifd_offset: int, tag_map: Dict[int, str]) -> Dict[str, Any]:
    if ifd_offset + 2 > len(buf):
        return {}
    entry_count = struct.unpack(endian + "H", buf[ifd_offset : ifd_offset + 2])[0]
    out: Dict[str, Any] = {}
    pos = ifd_offset + 2
    for _ in range(min(entry_count, 256)):
        if pos + 12 > len(buf):
            break
        tag_id, dtype, count = struct.unpack(endian + "HHI", buf[pos : pos + 8])
        val_bytes = buf[pos + 8 : pos + 12]
        pos += 12
        if tag_id in tag_map:
            val = _parse_tiff_value(buf, endian, dtype, count, val_bytes)
            if val is not None:
                out[tag_map[tag_id]] = val
    return out


def _dms_to_decimal(dms: Any, ref: str) -> Optional[float]:
    if not isinstance(dms, list) or len(dms) != 3:
        return None
    deg = float(dms[0]) + float(dms[1]) / 60.0 + float(dms[2]) / 3600.0
    if str(ref).strip().upper() in {"S", "W"}:
        deg = -deg
    return round(deg, 6)


def extract_image_forensics(file_path: Path) -> Dict[str, Any]:
    """纯标准库提取图像文件 SHA256 与 JPEG EXIF 元数据（含 GPS 坐标与后期编辑软件告警）。
    Extract SHA256 hash and JPEG EXIF metadata (camera, timestamps, editing traces, GPS) via `struct`.
    """
    raw = file_path.read_bytes()
    sha256_hex = hashlib.sha256(raw).hexdigest()
    result: Dict[str, Any] = {
        "file": str(file_path),
        "size_bytes": len(raw),
        "sha256": sha256_hex,
        "format": "UNKNOWN",
        "has_exif": False,
        "metadata": {},
        "gps": None,
        "tamper_warnings": [],
        "tradecraft_note": "EXIF 可被轻易清除或伪造，仅可作初始搜索线索，严禁不经卫片/阴影核验直接定为确证坐标。",
    }

    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        result["format"] = "PNG"
        result["tamper_warnings"].append("PNG 格式通常为截图或二次导出文件，原始相机拍摄 EXIF 已丢失")
        return result

    if not raw.startswith(b"\xff\xd8"):
        return result

    result["format"] = "JPEG"
    idx = 2
    n = len(raw)
    while idx + 4 <= n:
        if raw[idx] != 0xFF:
            break
        marker = raw[idx + 1]
        # SOS (0xDA) 或 EOI (0xD9) 标志着图像压缩流开始，元数据区结束
        if marker in {0xDA, 0xD9}:
            break
        seg_len = struct.unpack(">H", raw[idx + 2 : idx + 4])[0]
        if seg_len < 2 or idx + 2 + seg_len > n:
            break
        if marker == 0xE1:  # APP1 段
            payload = raw[idx + 4 : idx + 2 + seg_len]
            if payload.startswith(b"Exif\x00\x00"):
                tiff = payload[6:]
                if len(tiff) >= 8 and tiff[:2] in {b"II", b"MM"}:
                    endian = "<" if tiff[:2] == b"II" else ">"
                    magic, first_ifd = struct.unpack(endian + "HI", tiff[2:8])
                    if magic == 42:
                        result["has_exif"] = True
                        ifd0 = _read_ifd_dict(tiff, endian, first_ifd, _IFD0_TAGS)
                        meta: Dict[str, Any] = {
                            k: v for k, v in ifd0.items() if k not in {"ExifOffset", "GPSInfoOffset"}
                        }
                        if isinstance(ifd0.get("ExifOffset"), int):
                            meta.update(_read_ifd_dict(tiff, endian, ifd0["ExifOffset"], _EXIF_TAGS))
                        if isinstance(ifd0.get("GPSInfoOffset"), int):
                            gps_raw = _read_ifd_dict(tiff, endian, ifd0["GPSInfoOffset"], _GPS_TAGS)
                            lat = _dms_to_decimal(gps_raw.get("GPSLatitude"), str(gps_raw.get("GPSLatitudeRef", "N")))
                            lon = _dms_to_decimal(gps_raw.get("GPSLongitude"), str(gps_raw.get("GPSLongitudeRef", "E")))
                            if lat is not None and lon is not None:
                                result["gps"] = {
                                    "latitude": lat,
                                    "longitude": lon,
                                    "altitude_m": gps_raw.get("GPSAltitude"),
                                    "compass_direction_deg": gps_raw.get("GPSImgDirection"),
                                    "gps_date": gps_raw.get("GPSDateStamp"),
                                }
                        result["metadata"] = meta

                        sw = str(meta.get("Software", "")).lower()
                        for editor in ("photoshop", "gimp", "lightroom", "canva", "capcut", "meitu", "snapseed"):
                            if editor in sw:
                                result["tamper_warnings"].append(
                                    f"检测到后期编辑软件签名 (`Software={meta.get('Software')}`)，须重点排查裁剪或合成痕迹"
                                )
                break
        idx += 2 + seg_len

    if not result["has_exif"]:
        result["tamper_warnings"].append("未检出 EXIF 段（常见于社交平台转发压缩图或截图，需索取原图）")
    return result


# ============================================================================
# 3. 开放空间数据库与历史气象接口 / Nominatim, Overpass & Open-Meteo Clients
# ============================================================================

def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """计算球面两点间大圆距离（米）/ Compute Haversine great-circle distance in meters."""
    r_earth = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r_earth * math.asin(math.sqrt(min(1.0, a)))


def geocode_nominatim(query: str, limit: int = 3, timeout: int = 15) -> List[Dict[str, Any]]:
    """调用免 Key OSM Nominatim 接口执行多语种地名正地理编码，返回候选坐标与边界框 bbox。
    Query free zero-key OSM Nominatim geocoder (with compliant custom User-Agent).
    """
    config_loader.load_osint_config()
    opener = config_loader.build_url_opener()
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
        {"q": query, "format": "jsonv2", "limit": str(max(1, min(limit, 10)))}
    )
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with opener.open(req, timeout=timeout) as resp:
        items = json.loads(resp.read().decode("utf-8", "ignore"))

    results: List[Dict[str, Any]] = []
    for it in items if isinstance(items, list) else []:
        bb = it.get("boundingbox") or []
        bbox_tuple = (
            [float(bb[0]), float(bb[2]), float(bb[1]), float(bb[3])]  # [south, west, north, east]
            if len(bb) == 4
            else None
        )
        results.append(
            {
                "display_name": it.get("display_name", ""),
                "latitude": round(float(it["lat"]), 6),
                "longitude": round(float(it["lon"]), 6),
                "type": it.get("type", ""),
                "bbox_swne": bbox_tuple,
            }
        )
    return results


def parse_feature_spec(spec: str, default_radius_m: int = 150) -> Tuple[str, str, int]:
    """解析地物约束表达式：支持预置词 `fuel:120` 或原生键值 `highway=bus_stop:100`。
    Parse feature specification into `(label, overpass_selector, radius_m)`.
    """
    raw = spec.strip()
    radius = default_radius_m
    if ":" in raw:
        head, tail = raw.rsplit(":", 1)
        if tail.isdigit():
            raw = head.strip()
            radius = max(10, min(int(tail), 5000))

    key_low = raw.lower()
    if key_low in OSM_FEATURE_PRESETS:
        return key_low, OSM_FEATURE_PRESETS[key_low], radius

    if "=" in raw:
        k, v = raw.split("=", 1)
        k, v = k.strip().strip('"'), v.strip().strip('"')
        return f"{k}={v}", f'["{k}"="{v}"]', radius

    if raw.startswith("[") and raw.endswith("]"):
        return raw, raw, radius

    raise ValueError(
        f"无法识别的 OSM 地物特征表达式 `{spec}`。可用预置词：{', '.join(sorted(OSM_FEATURE_PRESETS))} 或 `key=value[:radius_m]`"
    )


def build_overpass_topology_query(
    features: List[str],
    bbox_swne: Tuple[float, float, float, float],
    default_radius_m: int = 150,
    max_results: int = 30,
    timeout_sec: int = 25,
) -> str:
    """将多个地物的空间邻近关系编译为链式 `around:<radius>` Overpass QL 查询语句。
    Compile multi-feature spatial proximity constraints into chained Overpass QL.

    算法原理 / Algorithmic Principle:
    设画面中观察到特征序列 $F_0, F_1, \\dots, F_k$ 及各自与锚点的邻近半径 $r_1, \\dots, r_k$：
    1. 先在候选行政区边界框 `bbox(south, west, north, east)` 内检索第一锚点集合 `.f0`；
    2. 依次用 `nwr(around.f{i-1}:{r_i})[selector] -> .f{i}` 做空间缓冲区交集收敛，每加一个正交地物特征，
       候选集通常呈指数级衰减（3 个地物交集即可从数千平方公里收敛至个位数路口）；
    3. 最终输出末端交集几何中心 `out center <max_results>;`。
    """
    if not features:
        raise ValueError("至少需要提供 1 个地物特征（建议 2–4 个组合交集定位）")
    s, w, n, e = bbox_swne
    if s >= n or w >= e:
        raise ValueError(f"非法的 bbox (south,west,north,east)：{bbox_swne}")
    if (n - s) > 6.0 or (e - w) > 6.0:
        raise ValueError(
            f"Overpass 拓扑查询边界框跨度过大 ({n - s:.2f}° × {e - w:.2f}°)，请先收敛至省州/城市范围（跨度 <= 6°）以保护公共接口"
        )

    parsed = [parse_feature_spec(f, default_radius_m=default_radius_m) for f in features]
    ql_lines = [f"[out:json][timeout:{int(timeout_sec)}];"]

    _, first_sel, _ = parsed[0]
    ql_lines.append(f"nwr{first_sel}({s:.5f},{w:.5f},{n:.5f},{e:.5f})->.f0;")

    for idx in range(1, len(parsed)):
        _, sel, rad = parsed[idx]
        ql_lines.append(f"nwr(around.f{idx - 1}:{rad}){sel}({s:.5f},{w:.5f},{n:.5f},{e:.5f})->.f{idx};")

    last_idx = len(parsed) - 1
    ql_lines.append(f".f{last_idx} out center {int(max_results)};")
    return "\n".join(ql_lines)


def cluster_overpass_elements(
    elements: List[Dict[str, Any]],
    merge_radius_m: float = 80.0,
) -> List[Dict[str, Any]]:
    """对 Overpass 返回的相邻节点/路段中心点做贪心空间聚类去重（合并同一路口重复要素）。
    Deduplicate nearby OSM nodes/ways within `merge_radius_m` into distinct candidate sites.
    """
    clusters: List[Dict[str, Any]] = []
    for el in elements:
        lat = el.get("lat")
        lon = el.get("lon")
        if lat is None or lon is None:
            ctr = el.get("center") or {}
            lat, lon = ctr.get("lat"), ctr.get("lon")
        if lat is None or lon is None:
            continue
        lat_f, lon_f = float(lat), float(lon)
        tags = el.get("tags") or {}
        name = tags.get("name") or tags.get("name:en") or f"{el.get('type', 'osm')}/{el.get('id', '')}"

        merged = False
        for c in clusters:
            if haversine_distance_m(lat_f, lon_f, c["latitude"], c["longitude"]) <= merge_radius_m:
                c["member_count"] += 1
                if name and name not in c["matched_labels"]:
                    c["matched_labels"].append(name)
                merged = True
                break

        if not merged:
            clusters.append(
                {
                    "id": f"CAND-{len(clusters) + 1:02d}",
                    "latitude": round(lat_f, 6),
                    "longitude": round(lon_f, 6),
                    "osm_ref": f"{el.get('type', 'node')}/{el.get('id', '')}",
                    "name": name,
                    "matched_labels": [name],
                    "tags": tags,
                    "member_count": 1,
                }
            )
    return clusters


def search_overpass_topology(
    features: List[str],
    bbox_swne: Tuple[float, float, float, float],
    default_radius_m: int = 150,
    merge_radius_m: float = 80.0,
    endpoint: str = "https://overpass-api.de/api/interpreter",
    timeout: int = 30,
) -> Dict[str, Any]:
    """执行 Overpass 空间拓扑交集查询并返回去重后的候选靶点清单。
    Execute Overpass QL topological intersection search and return clustered candidate points.
    """
    config_loader.load_osint_config()
    ql = build_overpass_topology_query(
        features=features,
        bbox_swne=bbox_swne,
        default_radius_m=default_radius_m,
        timeout_sec=max(10, timeout - 5),
    )
    opener = config_loader.build_url_opener()
    body = urllib.parse.urlencode({"data": ql}).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "User-Agent": UA,
            "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
        },
    )
    with opener.open(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8", "ignore"))

    candidates = cluster_overpass_elements(payload.get("elements") or [], merge_radius_m=merge_radius_m)
    return {
        "query_ql": ql,
        "bbox_swne": list(bbox_swne),
        "features": features,
        "raw_element_count": len(payload.get("elements") or []),
        "candidate_count": len(candidates),
        "granularity_level": "L4",
        "recommended_error_radius_m": max(default_radius_m, 200),
        "credibility_cap_without_human_review": "2",
        "candidates": candidates,
    }


def fetch_historical_weather(
    lat: float,
    lon: float,
    date_str: str,
    endpoint: str = "https://archive-api.open-meteo.com/v1/archive",
    timeout: int = 15,
) -> Dict[str, Any]:
    """调用免 Key Open-Meteo Archive API 查询拍摄日逐小时云量、降雨、降雪与气温，辅助证伪假时间/假地点。
    Query zero-key Open-Meteo historical weather archive for cloud cover, rain, and snowfall verification.
    """
    config_loader.load_osint_config()
    d = date_str[:10]
    params = urllib.parse.urlencode(
        {
            "latitude": f"{lat:.5f}",
            "longitude": f"{lon:.5f}",
            "start_date": d,
            "end_date": d,
            "hourly": "temperature_2m,precipitation,snowfall,cloud_cover",
            "timezone": "UTC",
        }
    )
    opener = config_loader.build_url_opener()
    req = urllib.request.Request(f"{endpoint}?{params}", headers={"User-Agent": UA})
    with opener.open(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", "ignore"))

    hourly = data.get("hourly") or {}
    clouds = [float(x) for x in (hourly.get("cloud_cover") or []) if x is not None]
    precip = [float(x) for x in (hourly.get("precipitation") or []) if x is not None]
    snow = [float(x) for x in (hourly.get("snowfall") or []) if x is not None]
    temps = [float(x) for x in (hourly.get("temperature_2m") or []) if x is not None]

    avg_cloud = round(sum(clouds) / len(clouds), 1) if clouds else None
    total_precip = round(sum(precip), 2) if precip else 0.0
    total_snow = round(sum(snow), 2) if snow else 0.0

    # 若全天最低云量仍 >= 90% 且伴随降水，提醒人工复核画面是否出现反常的“万里无云锐利日光长影”
    overcast_all_day = bool(clouds and min(clouds) >= 90.0)
    return {
        "latitude": round(lat, 5),
        "longitude": round(lon, 5),
        "date_utc": d,
        "temp_min_c": min(temps) if temps else None,
        "temp_max_c": max(temps) if temps else None,
        "mean_cloud_cover_pct": avg_cloud,
        "min_cloud_cover_pct": min(clouds) if clouds else None,
        "total_precipitation_mm": total_precip,
        "total_snowfall_cm": total_snow,
        "overcast_all_day": overcast_all_day,
        "shadow_feasibility_hint": (
            "当日全天浓云覆盖 (>=90%)，若待核画面呈现清晰锐利的强阳光投影，高度疑似拍摄日期不符！"
            if overcast_all_day
            else "当日存在晴间多云或日照窗口，物理上具备形成日光阴影的气象条件。"
        ),
    }


# ============================================================================
# 4. 收敛区间地图化输出：GeoJSON + geojson.io 深链 + 单文件四底图 Leaflet HTML
# ============================================================================

def build_verification_links(lat: float, lon: float, dt_utc: Optional[datetime] = None) -> Dict[str, str]:
    """为候选点生成免 Key 的多平台人工复核直达深链（Google 卫片/街景、Yandex 全景、SunCalc、OSM）。
    Generate zero-key deep links for one-click human visual verification across satellite & street-level platforms.
    """
    dt = dt_utc or datetime.now(timezone.utc)
    suncalc_date = dt.strftime("%Y.%m.%d/%H:%M")
    return {
        "google_satellite": f"https://www.google.com/maps/@?api=1&map_action=map&center={lat:.6f},{lon:.6f}&zoom=18&basemap=satellite",
        "google_streetview": f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={lat:.6f},{lon:.6f}",
        "yandex_maps": f"https://yandex.com/maps/?ll={lon:.6f}%2C{lat:.6f}&z=18&l=sat%2Cskl",
        "openstreetmap": f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=17/{lat:.6f}/{lon:.6f}",
        "suncalc": f"https://www.suncalc.org/#/{lat:.6f},{lon:.6f},18/{suncalc_date}/1/3",
        "copernicus_sentinel": f"https://browser.dataspace.copernicus.eu/?zoom=15&lat={lat:.6f}&lng={lon:.6f}",
    }


def _destination_point(lat: float, lon: float, bearing_deg: float, dist_m: float) -> Tuple[float, float]:
    """由起点经纬度、方位角（度）与距离（米）推算终点经纬度（用于在地图上绘制太阳/阴影方向射线或近似圆多边形）。
    Compute destination `(lat, lon)` given start coordinates, bearing, and distance in meters.
    """
    r_earth = 6371000.0
    ang_dist = dist_m / r_earth
    brng = math.radians(bearing_deg)
    lat1 = math.radians(lat)
    lon1 = math.radians(lon)

    lat2 = math.asin(
        math.sin(lat1) * math.cos(ang_dist)
        + math.cos(lat1) * math.sin(ang_dist) * math.cos(brng)
    )
    lon2 = lon1 + math.atan2(
        math.sin(brng) * math.sin(ang_dist) * math.cos(lat1),
        math.cos(ang_dist) - math.sin(lat1) * math.sin(lat2),
    )
    return round(math.degrees(lat2), 6), round(math.degrees(lon2), 6)


def build_candidates_geojson(
    title: str,
    granularity: str,
    center_lat: float,
    center_lon: float,
    radius_m: float,
    candidates: List[Dict[str, Any]],
    solar_info: Optional[Dict[str, Any]] = None,
    bbox_swne: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """构造包含误差收敛多边形、搜索框与全部候选靶点的标准 RFC 7946 GeoJSON（兼容 Google Earth / QGIS / geojson.io）。
    Construct RFC-7946 GeoJSON containing the convergence circle polygon, optional bbox, and candidate pins.
    """
    spec = GRANULARITY_SPECS.get(granularity.upper(), GRANULARITY_SPECS["L4"])
    features: List[Dict[str, Any]] = []

    # 用 32 边形近似误差收敛圆（因标准 GeoJSON 不支持原生 Circle 几何类型，32 边形在所有 GIS 软件中通用渲染）
    ring: List[List[float]] = []
    for step in range(33):
        deg = (step % 32) * (360.0 / 32.0)
        p_lat, p_lon = _destination_point(center_lat, center_lon, deg, max(radius_m, 15.0))
        ring.append([p_lon, p_lat])

    features.append(
        {
            "type": "Feature",
            "properties": {
                "name": f"{title} · 收敛区间 ({granularity.upper()} ±{int(radius_m)}m)",
                "feature_role": "convergence_zone",
                "granularity": granularity.upper(),
                "granularity_label": spec["label"],
                "error_radius_m": radius_m,
                "credibility_cap": f"x{spec['credibility_cap']}",
                "stroke": "#f59e0b",
                "stroke-width": 2,
                "fill": "#fbbf24",
                "fill-opacity": 0.18,
            },
            "geometry": {"type": "Polygon", "coordinates": [ring]},
        }
    )

    if bbox_swne and len(bbox_swne) == 4:
        s, w, n, e = bbox_swne
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "name": "搜索边界框 (Search BBox)",
                    "feature_role": "search_bbox",
                    "stroke": "#64748b",
                    "stroke-width": 1,
                    "fill-opacity": 0.02,
                },
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]],
                },
            }
        )

    for idx, c in enumerate(candidates, start=1):
        clat, clon = float(c["latitude"]), float(c["longitude"])
        props = {
            "id": c.get("id", f"CAND-{idx:02d}"),
            "rank": idx,
            "name": c.get("name", f"候选点 #{idx}"),
            "notes": c.get("notes", ""),
            "marker-color": "#dc2626" if idx == 1 else "#2563eb",
            "marker-symbol": str(min(idx, 9)),
        }
        if solar_info and solar_info.get("is_daylight"):
            props["solar_azimuth_deg"] = solar_info["solar_azimuth_deg"]
            props["shadow_azimuth_deg"] = solar_info["shadow_azimuth_deg"]
        features.append(
            {
                "type": "Feature",
                "properties": props,
                "geometry": {"type": "Point", "coordinates": [clon, clat]},
            }
        )

    return {"type": "FeatureCollection", "features": features}


def build_geojson_io_url(geojson_obj: Dict[str, Any]) -> str:
    """生成零服务器、免 API Key 的 geojson.io 一键在线交互预览链接。
    Encode GeoJSON FeatureCollection into a zero-key `geojson.io` data-URI link.
    """
    compact = json.dumps(geojson_obj, ensure_ascii=False, separators=(",", ":"))
    encoded = urllib.parse.quote(compact, safe="")
    return f"https://geojson.io/#data=data:application/json,{encoded}"


def render_interactive_review_html(
    title: str,
    granularity: str,
    center_lat: float,
    center_lon: float,
    radius_m: float,
    candidates: List[Dict[str, Any]],
    solar_info: Optional[Dict[str, Any]] = None,
    weather_info: Optional[Dict[str, Any]] = None,
    dt_utc: Optional[datetime] = None,
) -> str:
    """生成单文件免 Key 四底图（Esri 卫片 / OSM 街道 / OpenTopo 地形 / CARTO 暗色）Leaflet 人工核验工作台 HTML。
    Render a standalone zero-key 4-basemap Leaflet interactive geolocation review workbench HTML.
    """
    spec = GRANULARITY_SPECS.get(granularity.upper(), GRANULARITY_SPECS["L4"])
    enriched_candidates: List[Dict[str, Any]] = []
    ray_len_m = max(60.0, min(radius_m * 0.65, 450.0))

    for idx, c in enumerate(candidates, start=1):
        clat, clon = float(c["latitude"]), float(c["longitude"])
        item = {
            "rank": idx,
            "id": c.get("id", f"CAND-{idx:02d}"),
            "name": c.get("name", f"候选靶点 #{idx}"),
            "latitude": clat,
            "longitude": clon,
            "notes": c.get("notes", "") or "待人工比对屋顶轮廓、道路夹角与周边地物",
            "links": build_verification_links(clat, clon, dt_utc=dt_utc),
            "sun_ray_origin": None,
            "shadow_ray_end": None,
        }
        if solar_info and solar_info.get("is_daylight") and solar_info.get("shadow_azimuth_deg") is not None:
            # 太阳光线来向点（从太阳方向射向候选点）与阴影投射终点（从候选点沿阴影方位射出）
            item["sun_ray_origin"] = list(
                _destination_point(clat, clon, float(solar_info["solar_azimuth_deg"]), ray_len_m)
            )
            item["shadow_ray_end"] = list(
                _destination_point(clat, clon, float(solar_info["shadow_azimuth_deg"]), ray_len_m)
            )
        enriched_candidates.append(item)

    # 若尚未枚举出离散候选点，默认在收敛中心放一个中心参考锚点方便外跳查看卫片
    if not enriched_candidates:
        enriched_candidates.append(
            {
                "rank": 1,
                "id": "CENTER-01",
                "name": "收敛区间中心锚点",
                "latitude": center_lat,
                "longitude": center_lon,
                "notes": "区间中心参考点（请切换右上角 Esri 卫星底图在黄圈范围内核对目标特征）",
                "links": build_verification_links(center_lat, center_lon, dt_utc=dt_utc),
                "sun_ray_origin": (
                    list(_destination_point(center_lat, center_lon, float(solar_info["solar_azimuth_deg"]), ray_len_m))
                    if solar_info and solar_info.get("is_daylight")
                    else None
                ),
                "shadow_ray_end": (
                    list(_destination_point(center_lat, center_lon, float(solar_info["shadow_azimuth_deg"]), ray_len_m))
                    if solar_info and solar_info.get("is_daylight") and solar_info.get("shadow_azimuth_deg") is not None
                    else None
                ),
            }
        )

    payload_obj = {
        "title": title,
        "is_default_view": False,
        "center": [center_lat, center_lon],
        "granularity": granularity.upper(),
        "granularity_label": spec["label"],
        "granularity_specs": GRANULARITY_SPECS,
        "radius_m": radius_m,
        "credibility_cap": f"x{spec['credibility_cap']}",
        "tradecraft_note": spec["note"],
        "timestamp_input": dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ") if dt_utc else "",
        "solar": solar_info,
        "weather": weather_info,
        "candidates": enriched_candidates,
    }

    # 优先复用统一的 Google Material Design 3 单文件交互内核（内联 Leaflet 与完整微调定标能力，免外部 JS CDN）
    # Prefer the unified Google Material Design 3 single-file app template when present
    md3_template_path = SCRIPT_DIR.parent / "assets" / "geoint_mcp_app.html"
    if md3_template_path.is_file():
        tpl = md3_template_path.read_text(encoding="utf-8")
        # 防止 JSON 内部出现 `</script>` 提前闭合标签
        safe_json = json.dumps(payload_obj, ensure_ascii=False).replace("</", "<\\/")
        injection = f"<script>window.__OSINT_INITIAL_DATA__ = {safe_json};</script>"
        if "<!-- __OSINT_INITIAL_DATA_SLOT__ -->" in tpl:
            return tpl.replace("<!-- __OSINT_INITIAL_DATA_SLOT__ -->", injection, 1)

    payload_js = json.dumps(
        {
            "center": [center_lat, center_lon],
            "radius_m": radius_m,
            "granularity": granularity.upper(),
            "candidates": enriched_candidates,
        },
        ensure_ascii=False,
    )

    safe_title = html.escape(title)
    solar_badge = ""
    if solar_info:
        if solar_info.get("is_daylight"):
            solar_badge = (
                f"<div class='meta-card'><b>☀️ 天体几何校验 ({html.escape(solar_info['timestamp_utc'])})</b><br>"
                f"太阳方位角: <code>{solar_info['solar_azimuth_deg']}°</code> ｜ "
                f"高度角: <code>{solar_info['solar_elevation_deg']}°</code><br>"
                f"理论阴影朝向: <code>{solar_info['shadow_azimuth_deg']}°</code> ｜ "
                f"影长/物高比: <code>{solar_info['shadow_to_height_ratio']}x</code></div>"
            )
        else:
            solar_badge = (
                f"<div class='meta-card warn'><b>🌙 夜间物理预警 ({html.escape(solar_info['timestamp_utc'])})</b><br>"
                f"太阳高度角 <code>{solar_info['solar_elevation_deg']}°</code>（地平线以下），不可能存在自然日光投影！</div>"
            )

    weather_badge = ""
    if weather_info:
        cls = "meta-card warn" if weather_info.get("overcast_all_day") else "meta-card"
        weather_badge = (
            f"<div class='{cls}'><b>🌦️ 历史气象记录 ({html.escape(weather_info['date_utc'])})</b><br>"
            f"平均云量: <code>{weather_info.get('mean_cloud_cover_pct')}%</code> ｜ "
            f"降水: <code>{weather_info.get('total_precipitation_mm')} mm</code> ｜ "
            f"降雪: <code>{weather_info.get('total_snowfall_cm')} cm</code><br>"
            f"{html.escape(weather_info.get('shadow_feasibility_hint', ''))}</div>"
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>OSINT 地理定位人工复核工作台 · {safe_title}</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" crossorigin="" />
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; display: flex; height: 100vh; color: #0f172a; background: #f8fafc; }}
    #sidebar {{ width: 380px; min-width: 320px; background: #ffffff; border-right: 1px solid #e2e8f0; display: flex; flex-direction: column; overflow-y: auto; padding: 16px; gap: 12px; z-index: 500; }}
    #map {{ flex: 1; height: 100%; }}
    h1 {{ font-size: 16px; line-height: 1.4; color: #0f172a; }}
    .badge {{ display: inline-block; padding: 3px 8px; border-radius: 4px; font-size: 12px; font-weight: 600; background: #fef3c7; color: #92400e; border: 1px solid #f59e0b; margin-top: 4px; }}
    .cap-note {{ font-size: 12px; color: #475569; background: #f1f5f9; padding: 8px 10px; border-radius: 6px; border-left: 3px solid #0284c7; line-height: 1.5; }}
    .meta-card {{ font-size: 12px; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; padding: 9px 10px; line-height: 1.55; }}
    .meta-card.warn {{ background: #fef2f2; border-color: #f87171; color: #991b1b; }}
    .legend {{ font-size: 12px; color: #334155; display: flex; gap: 12px; flex-wrap: wrap; padding: 4px 0; }}
    .cand-item {{ border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px; cursor: pointer; transition: border-color 0.15s, background 0.15s; }}
    .cand-item:hover {{ border-color: #2563eb; background: #eff6ff; }}
    .cand-title {{ font-size: 13px; font-weight: 600; color: #1e293b; }}
    .cand-coord {{ font-family: ui-monospace, Consolas, monospace; font-size: 12px; color: #475569; margin: 3px 0; }}
    .btn-row {{ display: flex; flex-wrap: wrap; gap: 5px; margin-top: 6px; }}
    .ext-btn {{ text-decoration: none; font-size: 11px; padding: 3px 7px; border-radius: 4px; background: #e2e8f0; color: #1e293b; font-weight: 500; }}
    .ext-btn:hover {{ background: #2563eb; color: #ffffff; }}
    code {{ font-family: ui-monospace, Consolas, monospace; background: rgba(15,23,42,0.06); padding: 1px 4px; border-radius: 3px; }}
  </style>
</head>
<body>
  <aside id="sidebar">
    <div>
      <h1>📍 {safe_title}</h1>
      <span class="badge">收敛等级：{html.escape(granularity.upper())}（{html.escape(spec['label'])} · 半径 ±{int(radius_m)}m）</span>
    </div>
    <div class="cap-note">
      <b>纪律提示</b>：{html.escape(spec['note'])}。未经人工比对卫片/街景确认前，建议信息评级上限封顶为 <code>x{html.escape(spec['credibility_cap'])}</code>。
    </div>
    {solar_badge}
    {weather_badge}
    <div class="legend">
      <span>🟡 误差收敛圈</span>
      <span>🟠 太阳来向线</span>
      <span>🔵 理论阴影朝向虚线</span>
    </div>
    <div id="cand-list" style="display:flex;flex-direction:column;gap:8px;"></div>
  </aside>
  <main id="map"></main>

  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" crossorigin=""></script>
  <script>
    const DATA = {payload_js};

    // 四套免 API Key 公开图层：默认优先展示 Esri 高清卫星底图便于直接核对屋顶与道路几何
    const esriSat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}", {{
      maxZoom: 19,
      attribution: "Tiles &copy; Esri"
    }});
    const osmStreet = L.tileLayer("https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors"
    }});
    const openTopo = L.tileLayer("https://{{s}}.tile.opentopomap.org/{{z}}/{{x}}/{{y}}.png", {{
      maxZoom: 17,
      attribution: "&copy; OpenTopoMap (CC-BY-SA)"
    }});
    const cartoDark = L.tileLayer("https://{{s}}.basemaps.cartocdn.com/dark_all/{{z}}/{{x}}/{{y}}{{r}}.png", {{
      maxZoom: 19,
      attribution: "&copy; CARTO"
    }});

    const map = L.map("map", {{
      center: DATA.center,
      zoom: DATA.radius_m <= 100 ? 18 : (DATA.radius_m <= 600 ? 16 : (DATA.radius_m <= 6000 ? 13 : 9)),
      layers: [esriSat]
    }});

    L.control.layers({{
      "🛰️ Esri 高清卫星影像 (核对建筑屋顶)": esriSat,
      "🗺️ OpenStreetMap 矢量街道 (核对路网铁轨)": osmStreet,
      "⛰️ OpenTopoMap 等高线地形 (核对山脊河谷)": openTopo,
      "🌑 CARTO 情报深色态势底图": cartoDark
    }}, null, {{ collapsed: false }}).addTo(map);

    // 绘制误差半径半透明收敛圈
    const convCircle = L.circle(DATA.center, {{
      radius: Math.max(DATA.radius_m, 15),
      color: "#f59e0b",
      weight: 2,
      fillColor: "#fbbf24",
      fillOpacity: 0.16
    }}).addTo(map);

    const listEl = document.getElementById("cand-list");
    const markers = [];

    DATA.candidates.forEach((c) => {{
      const pos = [c.latitude, c.longitude];
      const marker = L.marker(pos).addTo(map);

      if (c.sun_ray_origin) {{
        L.polyline([c.sun_ray_origin, pos], {{ color: "#f97316", weight: 3, opacity: 0.9 }}).addTo(map);
      }}
      if (c.shadow_ray_end) {{
        L.polyline([pos, c.shadow_ray_end], {{ color: "#38bdf8", weight: 3, dashArray: "6,6", opacity: 0.95 }}).addTo(map);
      }}

      const popupHtml = `
        <div style="min-width:220px;line-height:1.5;">
          <b>#${{c.rank}} ${{c.name}}</b><br/>
          <code>${{c.latitude.toFixed(5)}}, ${{c.longitude.toFixed(5)}}</code><br/>
          <span style="font-size:12px;color:#475569;">${{c.notes}}</span>
          <div style="margin-top:6px;display:flex;flex-wrap:wrap;gap:4px;">
            <a href="${{c.links.google_satellite}}" target="_blank" rel="noopener">Google卫片</a> ·
            <a href="${{c.links.google_streetview}}" target="_blank" rel="noopener">Google街景</a> ·
            <a href="${{c.links.yandex_maps}}" target="_blank" rel="noopener">Yandex全景</a> ·
            <a href="${{c.links.suncalc}}" target="_blank" rel="noopener">SunCalc阴影</a> ·
            <a href="${{c.links.copernicus_sentinel}}" target="_blank" rel="noopener">Sentinel遥感</a>
          </div>
        </div>`;
      marker.bindPopup(popupHtml);
      markers.push(marker);

      const card = document.createElement("div");
      card.className = "cand-item";
      card.innerHTML = `
        <div class="cand-title">#${{c.rank}} ${{c.name}} (${{c.id}})</div>
        <div class="cand-coord">${{c.latitude.toFixed(5)}}, ${{c.longitude.toFixed(5)}}</div>
        <div style="font-size:12px;color:#64748b;">${{c.notes}}</div>
        <div class="btn-row">
          <a class="ext-btn" href="${{c.links.google_satellite}}" target="_blank" rel="noopener">Google卫片</a>
          <a class="ext-btn" href="${{c.links.google_streetview}}" target="_blank" rel="noopener">街景</a>
          <a class="ext-btn" href="${{c.links.yandex_maps}}" target="_blank" rel="noopener">Yandex</a>
          <a class="ext-btn" href="${{c.links.suncalc}}" target="_blank" rel="noopener">SunCalc</a>
        </div>`;
      card.addEventListener("click", (ev) => {{
        if (ev.target.tagName.toLowerCase() === "a") return;
        map.setView(pos, Math.max(map.getZoom(), 18));
        marker.openPopup();
      }});
      listEl.appendChild(card);
    }});

    if (markers.length > 0) {{
      markers[0].openPopup();
    }}
  </script>
</body>
</html>
"""


# ============================================================================
# 5. CLI 参数解析与调度入口 / CLI Subcommands & Dispatcher
# ============================================================================

def build_arg_parser(subparser: Optional[argparse.ArgumentParser] = None) -> argparse.ArgumentParser:
    ap = subparser or argparse.ArgumentParser(
        description="开源地理定位与时空物理核验引擎（太阳阴影几何 + EXIF + Overpass 拓扑 + 交互地图）"
    )
    sub = ap.add_subparsers(dest="geoint_action", required=True)

    # 1. sun: 太阳方位角/高度角/阴影核验与时间反推
    p_sun = sub.add_parser("sun", help="计算太阳高度角/阴影方位与影长比，或由阴影朝向反推拍摄时间窗")
    p_sun.add_argument("--lat", type=float, required=True, help="候选纬度 (-90 ~ 90)")
    p_sun.add_argument("--lon", type=float, required=True, help="候选经度 (-180 ~ 180)")
    p_sun.add_argument("--time", default="", help="声称拍摄时间 ISO-8601（如 2026-12-14T13:30:00+02:00）")
    p_sun.add_argument("--date", default="", help="结合 --observed-azimuth 反推当日可能拍摄时间窗的日期 (YYYY-MM-DD)")
    p_sun.add_argument("--observed-azimuth", type=float, default=None, help="画面实测物体阴影朝向角（0-360°，正北为0顺时针）")
    p_sun.add_argument("--observed-ratio", type=float, default=None, help="画面实测影长与物体高度之比 (L/H)")
    p_sun.add_argument("--tolerance-deg", type=float, default=15.0, help="阴影方位角容差度数（默认 15°）")

    # 2. exif: 原图二进制 EXIF / GPS 取证
    p_exif = sub.add_parser("exif", help="纯标准库二进制解析原图 EXIF、GPS 坐标与后期编辑软件篡改痕迹")
    p_exif.add_argument("image", help="待取证的本地图片文件路径")

    # 3. geocode: 多语种地名转坐标与边界框
    p_geo = sub.add_parser("geocode", help="调用免 Key OSM Nominatim 进行多语种地名与路牌地理编码")
    p_geo.add_argument("query", help="地名或地址关键词（支持俄/乌/阿/中等任意当地语种）")
    p_geo.add_argument("--limit", type=int, default=3, help="最多返回候选数（默认 3）")

    # 4. overpass: 多地物空间拓扑交集搜坐标
    p_ovp = sub.add_parser("overpass", help="基于 OSM Overpass API 执行多地物空间邻近交集枚举搜坐标")
    p_ovp.add_argument(
        "--bbox",
        required=True,
        help="搜索边界框 south,west,north,east（如 47.45,35.75,47.65,36.05，可先由 geocode 获取）",
    )
    p_ovp.add_argument(
        "--feature",
        action="append",
        required=True,
        help="地物特征及邻近米数（可重复传入 2–4 个求交集，如 --feature railway --feature substation:200）",
    )
    p_ovp.add_argument("--radius", type=int, default=150, help="未显式指定时的默认邻近半径米数（默认 150m）")
    p_ovp.add_argument("--map-out", default="", help="可选：直接将筛出的候选点渲染为单文件交互复核地图 HTML")

    # 5. weather: 历史逐小时气象交叉核验
    p_wth = sub.add_parser("weather", help="调用免 Key Open-Meteo 查询候选坐标在拍摄日的云量与雨雪记录")
    p_wth.add_argument("--lat", type=float, required=True, help="候选纬度")
    p_wth.add_argument("--lon", type=float, required=True, help="候选经度")
    p_wth.add_argument("--date", required=True, help="待核拍摄日期 (YYYY-MM-DD)")

    # 6. map: 生成收敛区间交互核验地图 HTML + GeoJSON + geojson.io 链接
    p_map = sub.add_parser("map", help="生成带误差收敛圈、太阳/阴影辅助线与四底图切换的人工复核地图工作台")
    p_map.add_argument("--title", default="待核影像空间收敛区间", help="核验任务标题")
    p_map.add_argument("--lat", type=float, required=True, help="收敛区间中心纬度")
    p_map.add_argument("--lon", type=float, required=True, help="收敛区间中心经度")
    p_map.add_argument(
        "--granularity",
        choices=["L1", "L2", "L3", "L4", "L5", "L6"],
        default="L4",
        help="当前证据支撑的定位颗粒度等级（默认 L4 街区/路口级）",
    )
    p_map.add_argument("--radius", type=float, default=0.0, help="自定义误差收敛半径米数（默认按颗粒度等级自动匹配）")
    p_map.add_argument("--time", default="", help="可选声称拍摄时间 ISO-8601（传入后自动在图上绘出太阳与理论阴影方向线）")
    p_map.add_argument("--check-weather", action="store_true", help="联网拉取当日历史云量/雨雪数据嵌入地图侧栏")
    p_map.add_argument("--candidates-json", default="", help="可选候选点列表 JSON 文件路径（如 overpass 输出结果）")
    p_map.add_argument("-o", "--output", default="geoint_map.html", help="输出交互式 HTML 地图路径")

    return ap


def run_cli(args: argparse.Namespace) -> int:
    act = args.geoint_action

    if act == "sun":
        if args.date and args.observed_azimuth is not None and not args.time:
            inv = invert_time_window_from_shadow(
                lat=args.lat,
                lon=args.lon,
                date_str=args.date,
                observed_shadow_azimuth=args.observed_azimuth,
                azimuth_tolerance_deg=args.tolerance_deg,
            )
            print(json.dumps(inv, ensure_ascii=False, indent=2))
            return 0 if inv["possible"] else 1

        if not args.time:
            print("[错误] 必须提供 --time（正向核验）或同时提供 --date 与 --observed-azimuth（时间反推）", file=sys.stderr)
            return 2

        dt_utc = parse_iso_to_utc(args.time)
        res = verify_shadow_claim(
            lat=args.lat,
            lon=args.lon,
            dt_utc=dt_utc,
            observed_shadow_azimuth=args.observed_azimuth,
            observed_shadow_ratio=args.observed_ratio,
            azimuth_tolerance_deg=args.tolerance_deg,
        )
        res["verification_links"] = build_verification_links(args.lat, args.lon, dt_utc=dt_utc)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["verdict"] == "CONSISTENT" else 1

    if act == "exif":
        img_p = Path(args.image)
        if not img_p.is_file():
            print(f"[错误] 图像文件不存在：{img_p}", file=sys.stderr)
            return 2
        res = extract_image_forensics(img_p)
        if res.get("gps"):
            res["verification_links"] = build_verification_links(
                res["gps"]["latitude"], res["gps"]["longitude"]
            )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if act == "geocode":
        res = geocode_nominatim(args.query, limit=args.limit)
        print(json.dumps({"query": args.query, "results": res}, ensure_ascii=False, indent=2))
        return 0

    if act == "overpass":
        parts = [float(x.strip()) for x in args.bbox.split(",")]
        if len(parts) != 4:
            print("[错误] --bbox 必须为 4 个逗号分隔浮点数：south,west,north,east", file=sys.stderr)
            return 2
        bbox = (parts[0], parts[1], parts[2], parts[3])
        res = search_overpass_topology(
            features=args.feature,
            bbox_swne=bbox,
            default_radius_m=args.radius,
        )
        if args.map_out:
            cands = res["candidates"]
            clat = cands[0]["latitude"] if cands else (bbox[0] + bbox[2]) / 2.0
            clon = cands[0]["longitude"] if cands else (bbox[1] + bbox[3]) / 2.0
            rad = float(res["recommended_error_radius_m"])
            html_doc = render_interactive_review_html(
                title=f"OSM 拓扑交集核验 ({' + '.join(args.feature)})",
                granularity="L4",
                center_lat=clat,
                center_lon=clon,
                radius_m=rad,
                candidates=cands,
            )
            out_p = Path(args.map_out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(html_doc, encoding="utf-8")
            res["interactive_map_html"] = str(out_p)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if act == "weather":
        res = fetch_historical_weather(args.lat, args.lon, args.date)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if act == "map":
        gran = args.granularity.upper()
        spec = GRANULARITY_SPECS[gran]
        rad = args.radius if args.radius > 0 else float(spec["default_radius_m"])

        dt_utc = parse_iso_to_utc(args.time) if args.time else None
        solar = compute_solar_position(args.lat, args.lon, dt_utc) if dt_utc else None
        weather = None
        if args.check_weather and dt_utc:
            try:
                weather = fetch_historical_weather(args.lat, args.lon, dt_utc.strftime("%Y-%m-%d"))
            except Exception:
                weather = None

        candidates: List[Dict[str, Any]] = []
        if args.candidates_json:
            raw_c = json.loads(Path(args.candidates_json).read_text(encoding="utf-8"))
            candidates = raw_c.get("candidates", raw_c) if isinstance(raw_c, dict) else raw_c

        html_doc = render_interactive_review_html(
            title=args.title,
            granularity=gran,
            center_lat=args.lat,
            center_lon=args.lon,
            radius_m=rad,
            candidates=candidates,
            solar_info=solar,
            weather_info=weather,
            dt_utc=dt_utc,
        )
        out_html = Path(args.output)
        out_html.parent.mkdir(parents=True, exist_ok=True)
        out_html.write_text(html_doc, encoding="utf-8")

        geojson_obj = build_candidates_geojson(
            title=args.title,
            granularity=gran,
            center_lat=args.lat,
            center_lon=args.lon,
            radius_m=rad,
            candidates=candidates
            or [{"id": "CENTER-01", "name": args.title, "latitude": args.lat, "longitude": args.lon}],
            solar_info=solar,
        )
        out_geojson = out_html.with_suffix(".geojson")
        out_geojson.write_text(json.dumps(geojson_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        summary = {
            "granularity": gran,
            "granularity_label": spec["label"],
            "error_radius_m": rad,
            "credibility_cap_without_human_review": f"x{spec['credibility_cap']}",
            "interactive_map_html": str(out_html),
            "geojson_file": str(out_geojson),
            "geojson_io_preview_url": build_geojson_io_url(geojson_obj),
            "verification_links": build_verification_links(args.lat, args.lon, dt_utc=dt_utc),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    return 2


def main(argv: Optional[List[str]] = None) -> int:
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    return run_cli(args)


if __name__ == "__main__":
    sys.exit(main())
