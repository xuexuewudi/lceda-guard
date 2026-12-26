"""Offline JLCEDA Pro (.epro2 / .eprj3 / .epro) deep engineering parser & auditor.

Parses plain-text `.epru` record streams inside JLCEDA Pro v4+ `.epro2`/`.eprj3` ZIP archives
with ZERO GUI dependency:
- Extracts full component list (designator, device name, LCSC ID, footprint, coordinates)
- Extracts exact PCB pad-to-net netlist (all nets & pads)
- Runs offline anti-footgun audit:
  1. Empty-net / dropped-net PCB pads (catches `R15.1`-style silent open circuits)
  2. Single-pin dangling nets
  3. Power rail thin-track PDN audit (configurable min width in mil)
  4. Silkscreen DFM stroke/height check (JLCPCB / Jiepei >= 4 mil stroke, >= 28 mil height)
"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

LCSC_RE = re.compile(r"\bC\d{4,10}\b", re.IGNORECASE)
POWER_NET_RE = re.compile(r"^(?:\+\d+V\w*|VIN\w*|VBUS\w*|BAT\+?|VCC\w*|VDD\w*|T12_OUT|XL_SW|SW_OUT)$", re.IGNORECASE)
SIGNAL_EXCLUDE_RE = re.compile(r"(?:^ADC_|^ENC_|_PWM$|_CTRL$|_EN$|_FB$|_G$)", re.IGNORECASE)


@dataclass
class OfflineAuditFinding:
    severity: str  # "CRITICAL" | "ERROR" | "WARNING"
    code: str
    target: str
    message: str


@dataclass
class OfflineProjectData:
    file: str
    title: str
    editor_version: str
    description: str
    component_count: int
    pad_count: int
    net_count: int
    track_count: int
    via_count: int
    pour_count: int
    components: list[dict[str, Any]]
    pads: list[dict[str, Any]]
    nets: dict[str, list[str]]
    tracks: list[dict[str, Any]]
    silk_items: list[dict[str, Any]]


def _parse_epru_stream(raw_text: str) -> dict[str, Any]:
    devices: dict[str, dict[str, Any]] = {}
    footprints: dict[str, list[dict[str, Any]]] = {}
    pcb_comps: dict[str, dict[str, Any]] = {}
    pcb_attrs: dict[str, dict[str, Any]] = {}
    pcb_pad_nets: dict[tuple[str, str], str] = {}
    pcb_tracks: list[dict[str, Any]] = []
    pcb_vias: list[dict[str, Any]] = []
    pcb_pours: list[dict[str, Any]] = []
    pcb_silks: list[dict[str, Any]] = []

    cur_doc_type: Optional[str] = None
    cur_doc_uuid: Optional[str] = None

    for line in raw_text.splitlines():
        if "||" not in line:
            continue
        if line.endswith("|"):
            line = line[:-1]
        h_s, b_s = line.split("||", 1)
        try:
            h = json.loads(h_s)
            b = json.loads(b_s) if b_s else {}
        except Exception:
            continue
        if not isinstance(h, dict):
            continue
        rec_type = h.get("type")

        if rec_type == "DOCHEAD":
            cur_doc_type = b.get("docType") if isinstance(b, dict) else None
            cur_doc_uuid = b.get("uuid") if isinstance(b, dict) else None
            continue

        if cur_doc_type == "DEVICE" and rec_type == "META" and cur_doc_uuid:
            attrs = b.get("attributes") or {}
            lcsc = ""
            for k in ("Supplier Part", "LCSC Part", "LCSC"):
                if attrs.get(k):
                    m = LCSC_RE.search(str(attrs[k]))
                    if m:
                        lcsc = m.group(0).upper()
                        break
            if not lcsc:
                m = LCSC_RE.search(str(b.get("title") or ""))
                if m:
                    lcsc = m.group(0).upper()
            devices[cur_doc_uuid] = {
                "uuid": cur_doc_uuid,
                "title": str(b.get("title") or ""),
                "tags": b.get("tags") or [],
                "lcsc": lcsc,
                "manufacturer": str(attrs.get("Manufacturer") or ""),
                "mpn": str(attrs.get("Manufacturer Part") or b.get("title") or ""),
                "footprintName": str(attrs.get("Supplier Footprint") or ""),
                "value": str(attrs.get("Value") or ""),
            }

        elif cur_doc_type == "FOOTPRINT" and rec_type == "PAD" and cur_doc_uuid:
            num = str(b.get("num") or "").strip()
            if num:
                footprints.setdefault(cur_doc_uuid, []).append(
                    {
                        "num": num,
                        "cx": float(b.get("centerX") or 0),
                        "cy": float(b.get("centerY") or 0),
                    }
                )

        elif cur_doc_type == "PCB":
            if rec_type == "COMPONENT":
                cid = str(h.get("id") or "")
                if cid:
                    dev_name = ""
                    raw_dn = (b.get("attrs") or {}).get("DeviceName")
                    if raw_dn:
                        try:
                            dev_name = json.loads(raw_dn).get("name", "")
                        except Exception:
                            dev_name = str(raw_dn)
                    pcb_comps[cid] = {
                        "id": cid,
                        "x": round(float(b.get("x") or 0), 2),
                        "y": round(float(b.get("y") or 0), 2),
                        "angle": float(b.get("angle") or 0),
                        "layerId": b.get("layerId", 1),
                        "deviceName": dev_name,
                    }

            elif rec_type == "ATTR":
                parent_id = str(b.get("parentId") or "")
                key = str(b.get("key") or "")
                val = b.get("value")
                if parent_id and key:
                    pcb_attrs.setdefault(parent_id, {})[key] = val
                if b.get("valueVisible") and b.get("layerId") in (3, 4) and str(val or "").strip():
                    pcb_silks.append(
                        {
                            "text": str(val),
                            "layerId": b.get("layerId"),
                            "fontSize": float(b.get("fontSize") or 0),
                            "strokeWidth": float(b.get("strokeWidth") or 0),
                        }
                    )

            elif rec_type == "STRING":
                if b.get("layerId") in (3, 4) and str(b.get("text") or "").strip():
                    pcb_silks.append(
                        {
                            "text": str(b.get("text")),
                            "layerId": b.get("layerId"),
                            "fontSize": float(b.get("fontSize") or 0),
                            "strokeWidth": float(b.get("strokeWidth") or 0),
                        }
                    )

            elif rec_type == "PAD_NET":
                raw_id = h.get("id")
                try:
                    id_parts = json.loads(raw_id) if isinstance(raw_id, str) else raw_id
                except Exception:
                    id_parts = None
                if isinstance(id_parts, list) and len(id_parts) >= 3:
                    comp_id = str(id_parts[1])
                    pad_num = str(id_parts[2])
                    pad_net = str(b.get("padNet") or "").strip()
                    pcb_pad_nets[(comp_id, pad_num)] = pad_net

            elif rec_type == "LINE":
                pcb_tracks.append(
                    {
                        "net": str(b.get("netName") or ""),
                        "layerId": b.get("layerId", 1),
                        "width": float(b.get("width") or 0),
                        "sx": float(b.get("startX") or 0),
                        "sy": float(b.get("startY") or 0),
                        "ex": float(b.get("endX") or 0),
                        "ey": float(b.get("endY") or 0),
                    }
                )

            elif rec_type == "VIA":
                pcb_vias.append(
                    {
                        "net": str(b.get("netName") or ""),
                        "x": float(b.get("centerX") or 0),
                        "y": float(b.get("centerY") or 0),
                    }
                )

            elif rec_type == "POUR":
                pcb_pours.append({"net": str(b.get("netName") or ""), "layerId": b.get("layerId", 1)})

    return {
        "devices": devices,
        "footprints": footprints,
        "pcb_comps": pcb_comps,
        "pcb_attrs": pcb_attrs,
        "pcb_pad_nets": pcb_pad_nets,
        "pcb_tracks": pcb_tracks,
        "pcb_vias": pcb_vias,
        "pcb_pours": pcb_pours,
        "pcb_silks": pcb_silks,
    }


def parse_epro2(archive_path: str | Path) -> OfflineProjectData:
    """Parse a JLCEDA Pro .epro2 / .eprj3 / .epro archive completely offline."""
    p = Path(archive_path)
    if not p.is_file():
        raise FileNotFoundError(f"工程文件不存在: {p}")
    if not zipfile.is_zipfile(p):
        raise ValueError(f"文件不是有效的 ZIP/.epro2/.eprj3 归档: {p}")

    meta: dict[str, Any] = {}
    epru_text: Optional[str] = None

    with zipfile.ZipFile(p, "r") as zf:
        for name in zf.namelist():
            low = name.lower()
            if low.endswith("project2.json") or low.endswith("project.json"):
                try:
                    meta = json.loads(zf.read(name).decode("utf-8", errors="replace"))
                except Exception:
                    pass
            elif low.endswith(".epru"):
                epru_text = zf.read(name).decode("utf-8", errors="replace")

    if epru_text is None:
        raise ValueError(f"归档内未找到 .epru 工程数据流: {p}")

    parsed = _parse_epru_stream(epru_text)
    devices = parsed["devices"]
    footprints = parsed["footprints"]
    pcb_comps = parsed["pcb_comps"]
    pcb_attrs = parsed["pcb_attrs"]
    pcb_pad_nets = parsed["pcb_pad_nets"]

    components: list[dict[str, Any]] = []
    pads: list[dict[str, Any]] = []
    nets: dict[str, list[str]] = {}

    for cid, comp in pcb_comps.items():
        attrs = pcb_attrs.get(cid, {})
        ref = str(attrs.get("Designator") or cid)
        fp_uuid = str(attrs.get("Footprint") or "")
        dev_uuid = str(attrs.get("Device") or "")
        dev = devices.get(dev_uuid, {})

        components.append(
            {
                "ref": ref,
                "name": dev.get("mpn") or comp.get("deviceName") or dev.get("title") or "",
                "lcsc": dev.get("lcsc") or "",
                "footprint": dev.get("footprintName") or fp_uuid,
                "value": dev.get("value") or "",
                "x": comp["x"],
                "y": comp["y"],
            }
        )

        # Gather all unique pad numbers from footprint definition + PAD_NET records
        fp_pad_nums = sorted({fp["num"] for fp in footprints.get(fp_uuid, [])})
        net_pad_nums = sorted({pn for (c_id, pn) in pcb_pad_nets if c_id == cid})
        all_pad_nums = sorted(set(fp_pad_nums) | set(net_pad_nums), key=lambda s: (len(s), s))

        for pnum in all_pad_nums:
            net = pcb_pad_nets.get((cid, pnum), "")
            pads.append({"ref": ref, "pad": pnum, "net": net})
            if net:
                nets.setdefault(net, []).append(f"{ref}.{pnum}")

    for k in list(nets.keys()):
        nets[k] = sorted(set(nets[k]))
    nets = dict(sorted(nets.items()))
    components.sort(key=lambda c: c["ref"])

    return OfflineProjectData(
        file=str(p),
        title=str(meta.get("title") or p.stem),
        editor_version=str(meta.get("editorVersion") or ""),
        description=str(meta.get("description") or ""),
        component_count=len(components),
        pad_count=len(pads),
        net_count=len(nets),
        track_count=len(parsed["pcb_tracks"]),
        via_count=len(parsed["pcb_vias"]),
        pour_count=len(parsed["pcb_pours"]),
        components=components,
        pads=pads,
        nets=nets,
        tracks=parsed["pcb_tracks"],
        silk_items=parsed["pcb_silks"],
    )


def inspect_eprj3(archive_path: str | Path) -> dict[str, Any]:
    """Return concise structured summary of a JLCEDA Pro .epro2 / .eprj3 archive."""
    data = parse_epro2(archive_path)
    return {
        "file": data.file,
        "title": data.title,
        "editorVersion": data.editor_version,
        "description": data.description,
        "componentCount": data.component_count,
        "padCount": data.pad_count,
        "netCount": data.net_count,
        "trackCount": data.track_count,
        "viaCount": data.via_count,
        "pourCount": data.pour_count,
    }


def audit_epro2_offline(
    archive_path: str | Path,
    ignore_empty_refs: Iterable[str] = (),
    ignore_empty_pins: Iterable[str] = (),
    min_power_mil: float = 15.0,
    min_silk_stroke_mil: float = 3.9,
    min_silk_height_mil: float = 27.5,
) -> dict[str, Any]:
    """Run full offline anti-footgun audit directly on an .epro2/.eprj3 archive (zero GUI)."""
    data = parse_epro2(archive_path)
    ignore_refs = {r.strip().upper() for r in ignore_empty_refs if r.strip()}
    ignore_pins = {p.strip().upper() for p in ignore_empty_pins if p.strip()}
    findings: list[OfflineAuditFinding] = []

    # 1. Empty-net PCB pads (critical!)
    empty_pads: list[str] = []
    for p in data.pads:
        key = f"{p['ref']}.{p['pad']}".upper()
        if not p["net"]:
            if p["ref"].upper() in ignore_refs or key in ignore_pins:
                continue
            empty_pads.append(f"{p['ref']}.{p['pad']}")
            findings.append(
                OfflineAuditFinding(
                    severity="CRITICAL",
                    code="PCB_EMPTY_PAD",
                    target=f"{p['ref']}.{p['pad']}",
                    message="焊盘未绑定任何电气网络（极可能是原理图掉网或换器件漏连，打板必断线！）",
                )
            )

    # 2. Single-pin dangling nets
    single_pin_nets: list[str] = []
    for net, pins in data.nets.items():
        if len(pins) < 2:
            single_pin_nets.append(net)
            findings.append(
                OfflineAuditFinding(
                    severity="ERROR",
                    code="PCB_SINGLE_PIN_NET",
                    target=f"{net} ({', '.join(pins)})",
                    message="单端悬空网络（仅连接 1 个焊盘，疑似漏连或网络名拼写不一致）",
                )
            )

    # 3. Power rail thin-track PDN warning
    thin_power: dict[str, float] = {}
    for tr in data.tracks:
        net = tr["net"]
        w = tr["width"]
        if net and w > 0 and POWER_NET_RE.search(net) and not SIGNAL_EXCLUDE_RE.search(net) and w < min_power_mil:
            if net not in thin_power or w < thin_power[net]:
                thin_power[net] = w
    for net, min_w in sorted(thin_power.items()):
        findings.append(
            OfflineAuditFinding(
                severity="WARNING",
                code="PDN_THIN_POWER_TRACK",
                target=net,
                message=f"大电流/电源网络存在最细 {min_w:.1f} mil 走线（低于建议阈值 {min_power_mil:.1f} mil）",
            )
        )

    # 4. Silkscreen DFM check
    small_silks = [
        s
        for s in data.silk_items
        if (s["strokeWidth"] > 0 and s["strokeWidth"] < min_silk_stroke_mil)
        or (s["fontSize"] > 0 and s["fontSize"] < min_silk_height_mil)
    ]
    if small_silks:
        findings.append(
            OfflineAuditFinding(
                severity="WARNING",
                code="DFM_SILK_TOO_SMALL",
                target=f"{len(small_silks)} silk labels",
                message=f"有 {len(small_silks)} 处可见丝印线宽 < {min_silk_stroke_mil} mil 或字高 < {min_silk_height_mil} mil，存在印字模糊风险",
            )
        )

    has_blocking = any(f.severity in {"CRITICAL", "ERROR"} for f in findings)
    return {
        "passed": not has_blocking,
        "summary": inspect_eprj3(archive_path),
        "emptyPads": empty_pads,
        "singlePinNets": single_pin_nets,
        "findings": [asdict(f) for f in findings],
    }


def format_offline_audit_markdown(result: dict[str, Any]) -> str:
    s = result["summary"]
    status = "✅ 通过 (PASS)" if result["passed"] else "❌ 发现阻断性问题 (FAIL)"
    lines = [
        f"# LCEDA-Guard 离线工程体检报告（`{s['title']}`）",
        "",
        f"- **审计结论**：{status}",
        f"- **编辑器版本**：`JLCEDA Pro {s['editorVersion']}`",
        f"- **工程规模**：`{s['componentCount']}` 器件 | `{s['padCount']}` 焊盘 | `{s['netCount']}` 网络 | `{s['trackCount']}` 走线段 | `{s['viaCount']}` 过孔 | `{s['pourCount']}` 铺铜",
        f"- **阻断项**：空网络焊盘 `{len(result['emptyPads'])}` 处 | 单端悬空网络 `{len(result['singlePinNets'])}` 条",
        "",
    ]
    if result["findings"]:
        lines += [
            "## 问题与建议清单",
            "| 严重度 | 规则码 | 目标 | 说明 |",
            "| :---: | :--- | :--- | :--- |",
        ]
        for f in result["findings"]:
            lines.append(f"| **{f['severity']}** | `{f['code']}` | `{f['target']}` | {f['message']} |")
    else:
        lines.append("> 🎉 全板零空网络焊盘、零单端网络、电源线宽与丝印均符合规范！")
    return "\n".join(lines)
