"""One-click reproducible benchmark suite for LCEDA-Guard (3 independent test cases, 100% offline)."""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from lceda_guard.bom_reconciler import format_reconcile_markdown, reconcile_bom
from lceda_guard.eprj3_parser import (
    audit_epro2_offline,
    format_offline_audit_markdown,
    parse_epro2,
)
from lceda_guard.netlist_diff import diff_netlists, load_snapshot


def _make_synthetic_epro2(path: Path, title: str, epru_lines: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {"title": title, "editorVersion": "4.1.128", "description": f"Synthetic test case: {title}"}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("project2.json", json.dumps(meta, ensure_ascii=False, indent=2))
        zf.writestr(f"{title}.epru", "\n".join(epru_lines) + "\n")
    return path


def _build_broken_r15_clone(src_epro2: Path, dst_epro2: Path) -> Path:
    """Reproduce the real-world R15.1 dropped-net bug by clearing R15 pad 1's PAD_NET entry."""
    with zipfile.ZipFile(src_epro2, "r") as zin:
        epru_name = next(n for n in zin.namelist() if n.endswith(".epru"))
        raw = zin.read(epru_name).decode("utf-8")
        # Find R15's PCB component ID (specifically inside DOCHEAD docType=PCB!)
        r15_cid = None
        in_pcb = False
        for line in raw.splitlines():
            if '"type":"DOCHEAD"' in line:
                in_pcb = '"docType":"PCB"' in line
            elif in_pcb and '"key":"Designator"' in line and '"value":"R15"' in line:
                _, b_s = line.rstrip("|").split("||", 1)
                r15_cid = json.loads(b_s).get("parentId")
                break
        assert r15_cid, "Could not locate R15 PCB component ID in T12 .epro2"

        new_lines = []
        removed = 0
        for line in raw.splitlines():
            if f'["PAD_NET","{r15_cid}","1"' in line.replace('\\"', '"'):
                removed += 1
                continue
            new_lines.append(line)
        assert removed >= 1, "Failed to inject R15.1 dropped-net fault"

        dst_epro2.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dst_epro2, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if item.filename == epru_name:
                    zout.writestr(item, "\n".join(new_lines) + "\n")
                else:
                    zout.writestr(item, zin.read(item.filename))
    return dst_epro2


def _build_case2_buck_faulty(dst: Path) -> Path:
    """Case 2: Buck/LDO power board with single-pin net typo, thin +24V track (6 mil), and tiny silk (2.5 mil)."""
    lines = [
        '{"type":"DOCHEAD","ticket":1}||{"docType":"FOOTPRINT","uuid":"fp_2p"}|',
        '{"type":"PAD","ticket":2,"id":"p1"}||{"num":"1","centerX":-30,"centerY":0}|',
        '{"type":"PAD","ticket":3,"id":"p2"}||{"num":"2","centerX":30,"centerY":0}|',
        '{"type":"DOCHEAD","ticket":4}||{"docType":"PCB","uuid":"pcb_case2"}|',
        '{"type":"COMPONENT","ticket":5,"id":"c_u1"}||{"x":100,"y":100,"angle":0,"layerId":1}|',
        '{"type":"ATTR","ticket":6,"id":"a1"}||{"parentId":"c_u1","key":"Designator","value":"R1","layerId":3,"valueVisible":true,"fontSize":20,"strokeWidth":2.5}|',
        '{"type":"ATTR","ticket":7,"id":"a2"}||{"parentId":"c_u1","key":"Footprint","value":"fp_2p","layerId":3}|',
        '{"type":"COMPONENT","ticket":8,"id":"c_u2"}||{"x":200,"y":100,"angle":0,"layerId":1}|',
        '{"type":"ATTR","ticket":9,"id":"a3"}||{"parentId":"c_u2","key":"Designator","value":"R2","layerId":3,"valueVisible":true,"fontSize":35,"strokeWidth":6}|',
        '{"type":"ATTR","ticket":10,"id":"a4"}||{"parentId":"c_u2","key":"Footprint","value":"fp_2p","layerId":3}|',
        '{"type":"PAD_NET","ticket":11,"id":"[\\"PAD_NET\\",\\"c_u1\\",\\"1\\",\\"p1\\"]"}||{"padNet":"+24V"}|',
        '{"type":"PAD_NET","ticket":12,"id":"[\\"PAD_NET\\",\\"c_u1\\",\\"2\\",\\"p2\\"]"}||{"padNet":"XL_FB_TYPO"}|',
        '{"type":"PAD_NET","ticket":13,"id":"[\\"PAD_NET\\",\\"c_u2\\",\\"1\\",\\"p1\\"]"}||{"padNet":"+24V"}|',
        '{"type":"PAD_NET","ticket":14,"id":"[\\"PAD_NET\\",\\"c_u2\\",\\"2\\",\\"p2\\"]"}||{"padNet":"GND"}|',
        '{"type":"LINE","ticket":15,"id":"l1"}||{"netName":"+24V","layerId":1,"startX":100,"startY":100,"endX":200,"endY":100,"width":6}|',
    ]
    return _make_synthetic_epro2(dst, "Case2_Buck_PDN_Faulty", lines)


def _build_case3_sensor_afe_pair(v1_path: Path, v2_path: Path) -> tuple[Path, Path]:
    """Case 3: Sensor AFE revision v1 -> v2 (net rename AMP_OUT -> ADC_SENSE, zero empty pads)."""
    base_head = [
        '{"type":"DOCHEAD","ticket":1}||{"docType":"FOOTPRINT","uuid":"fp_2p"}|',
        '{"type":"PAD","ticket":2,"id":"p1"}||{"num":"1","centerX":-30,"centerY":0}|',
        '{"type":"PAD","ticket":3,"id":"p2"}||{"num":"2","centerX":30,"centerY":0}|',
        '{"type":"DOCHEAD","ticket":4}||{"docType":"PCB","uuid":"pcb_case3"}|',
        '{"type":"COMPONENT","ticket":5,"id":"c_r1"}||{"x":100,"y":100,"angle":0,"layerId":1}|',
        '{"type":"ATTR","ticket":6,"id":"a1"}||{"parentId":"c_r1","key":"Designator","value":"R1","layerId":3,"valueVisible":true,"fontSize":35,"strokeWidth":6}|',
        '{"type":"ATTR","ticket":7,"id":"a2"}||{"parentId":"c_r1","key":"Footprint","value":"fp_2p","layerId":3}|',
        '{"type":"COMPONENT","ticket":8,"id":"c_c1"}||{"x":200,"y":100,"angle":0,"layerId":1}|',
        '{"type":"ATTR","ticket":9,"id":"a3"}||{"parentId":"c_c1","key":"Designator","value":"C1","layerId":3,"valueVisible":true,"fontSize":35,"strokeWidth":6}|',
        '{"type":"ATTR","ticket":10,"id":"a4"}||{"parentId":"c_c1","key":"Footprint","value":"fp_2p","layerId":3}|',
    ]
    v1_nets = [
        '{"type":"PAD_NET","ticket":11,"id":"[\\"PAD_NET\\",\\"c_r1\\",\\"1\\",\\"p1\\"]"}||{"padNet":"AMP_OUT"}|',
        '{"type":"PAD_NET","ticket":12,"id":"[\\"PAD_NET\\",\\"c_r1\\",\\"2\\",\\"p2\\"]"}||{"padNet":"GND"}|',
        '{"type":"PAD_NET","ticket":13,"id":"[\\"PAD_NET\\",\\"c_c1\\",\\"1\\",\\"p1\\"]"}||{"padNet":"AMP_OUT"}|',
        '{"type":"PAD_NET","ticket":14,"id":"[\\"PAD_NET\\",\\"c_c1\\",\\"2\\",\\"p2\\"]"}||{"padNet":"GND"}|',
    ]
    v2_nets = [s.replace("AMP_OUT", "ADC_SENSE") for s in v1_nets]
    return (
        _make_synthetic_epro2(v1_path, "Case3_Sensor_AFE_v1", base_head + v1_nets),
        _make_synthetic_epro2(v2_path, "Case3_Sensor_AFE_v2", base_head + v2_nets),
    )


def main() -> int:
    ex_dir = ROOT / "examples"
    cases_dir = ex_dir / "cases"
    t12_fixed = ex_dir / "ProPrj_STM32_T12_Desktop_Station_2026-12-26.epro2"
    t12_broken = cases_dir / "case1_t12_broken_r15.epro2"
    case2_path = cases_dir / "case2_buck_pdn_faulty.epro2"
    case3_v1 = cases_dir / "case3_sensor_afe_v1.epro2"
    case3_v2 = cases_dir / "case3_sensor_afe_v2.epro2"

    _build_broken_r15_clone(t12_fixed, t12_broken)
    _build_case2_buck_faulty(case2_path)
    _build_case3_sensor_afe_pair(case3_v1, case3_v2)

    print("================ CASE 1: STM32 T12 Real Project (Fixed vs R15.1 Fault) ================")
    res_broken = audit_epro2_offline(t12_broken, ignore_empty_refs=["U4"], ignore_empty_pins=["U2.4"])
    assert not res_broken["passed"] and "R15.1" in res_broken["emptyPads"], "Case 1 failed to catch R15.1!"
    print("[Case 1A - Fault Injected] Caught emptyPads:", res_broken["emptyPads"])

    res_fixed = audit_epro2_offline(t12_fixed, ignore_empty_refs=["U4"], ignore_empty_pins=["U2.4"])
    assert res_fixed["passed"] and not res_fixed["emptyPads"], "Case 1 fixed should pass!"
    print(format_offline_audit_markdown(res_fixed))

    diff_1 = diff_netlists(load_snapshot(t12_fixed)["nets"], load_snapshot(t12_broken)["nets"])
    assert not diff_1.exact_match and diff_1.changed_nets[0]["missing"] == ["R15.1"]
    print("[Case 1B - Netlist Diff] Exact pin drop detected:", diff_1.changed_nets)

    print("\n================ CASE 2: Buck PDN / Single-Pin Net / Silkscreen DFM ================")
    res_2 = audit_epro2_offline(case2_path)
    codes_2 = {f["code"] for f in res_2["findings"]}
    assert not res_2["passed"]
    assert {"PCB_SINGLE_PIN_NET", "PDN_THIN_POWER_TRACK", "DFM_SILK_TOO_SMALL"}.issubset(codes_2)
    print(format_offline_audit_markdown(res_2))

    print("\n================ CASE 3: Sensor AFE Revision Net Rename Detection ================")
    res_3_v1 = audit_epro2_offline(case3_v1)
    res_3_v2 = audit_epro2_offline(case3_v2)
    assert res_3_v1["passed"] and res_3_v2["passed"]
    diff_3 = diff_netlists(parse_epro2(case3_v1).nets, parse_epro2(case3_v2).nets)
    assert not diff_3.exact_match and len(diff_3.renamed_nets) == 1
    print(diff_3.to_markdown())

    print("\n✅ ALL 3 REPRODUCIBLE TEST CASES PASSED 100% OFFLINE!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
