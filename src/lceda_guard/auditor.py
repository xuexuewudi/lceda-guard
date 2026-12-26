"""Full-board schematic & PCB engineering audit engine.

Catches silent footguns that slip past 0-ratline / 0-DRC checks:
1. Unconnected / empty-net schematic pins (excluding explicit NC pins & allowlisted MCU GPIOs).
2. Unconnected / empty-net PCB SMD/TH pads.
3. High-risk `Track vs SMD Pad (minDistance=0)` DRC collisions caused by dropped nets.
4. Schematic component overlaps, SCH DRC, PCB ratlines, and PCB DRC violations.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Optional

from .bridge import LCEDABridge

JS_AUDIT_SCH = r"""
const schUuid = __CLI__.args.schUuid;
if (schUuid) {
    const tab = await eda.dmt_EditorControl.openDocument(schUuid);
    await eda.dmt_EditorControl.waitForDocumentReady(tab);
    await eda.dmt_EditorControl.activateDocument(tab);
}
const netObj = JSON.parse(await eda.sch_Netlist.getNetlist());
const pins = [];
const netMap = {};
for (const [cid, c] of Object.entries(netObj.components || {})) {
    const ref = c.props && c.props.Designator ? c.props.Designator : cid;
    for (const [pnum, pinfo] of Object.entries(c.pinInfoMap || {})) {
        const net = typeof pinfo === 'string' ? pinfo : (pinfo.net || pinfo.netName || '');
        const pname = typeof pinfo === 'object' && pinfo ? (pinfo.name || '') : '';
        pins.push({ ref, pin: String(pnum), name: String(pname), net: String(net) });
        if (net) {
            if (!netMap[net]) netMap[net] = [];
            netMap[net].push(ref + '.' + pnum);
        }
    }
}
for (const k of Object.keys(netMap)) netMap[k].sort();
const schDrc = await eda.sch_Drc.check(false, false, false);
const ov = await eda.sch_Document.checkComponentOverlaps();
return {
    componentCount: Object.keys(netObj.components || {}).length,
    netCount: Object.keys(netMap).length,
    pins,
    schDrc: Boolean(schDrc),
    overlapCount: (ov && ov.overlaps) ? ov.overlaps.length : 0,
    overlaps: (ov && ov.overlaps) ? ov.overlaps.slice(0, 20) : []
};
"""

JS_AUDIT_PCB = r"""
const pcbUuid = __CLI__.args.pcbUuid;
if (pcbUuid) {
    const tab = await eda.dmt_EditorControl.openDocument(pcbUuid);
    await eda.dmt_EditorControl.waitForDocumentReady(tab);
    await eda.dmt_EditorControl.activateDocument(tab);
}
const comps = await eda.pcb_PrimitiveComponent.getAll() || [];
const pads = [];
const padById = {};
for (const c of comps) {
    const ref = c.getState_Designator ? c.getState_Designator() : '';
    const pid = c.getState_PrimitiveId();
    const pinList = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(pid) || [];
    for (const p of pinList) {
        const padId = p.getState_PrimitiveId ? p.getState_PrimitiveId() : '';
        const item = {
            ref,
            pad: String(p.getState_PadNumber ? p.getState_PadNumber() : ''),
            net: String(p.getState_Net ? (p.getState_Net() || '') : ''),
            x: Math.round(p.getState_X ? p.getState_X() : 0),
            y: Math.round(p.getState_Y ? p.getState_Y() : 0),
            padId
        };
        pads.push(item);
        if (padId) padById[padId] = item;
    }
}
const rats = await eda.pcb_Document.getRatlines(1, 100);
const drc = await eda.pcb_Drc.checkDetailed();
const droppedNetCollisions = [];
for (const v of (drc && drc.violations) || []) {
    if (v.errorType === 'Safe Spacing' && Number(v.minDistance) === 0) {
        const padObjId = v.obj1Type === 'SMD Pad' ? v.obj1 : (v.obj2Type === 'SMD Pad' ? v.obj2 : null);
        if (padObjId && padById[padObjId] && !padById[padObjId].net) {
            droppedNetCollisions.push({
                ref: padById[padObjId].ref,
                pad: padById[padObjId].pad,
                position: v.position,
                warning: '无网络焊盘与走线发生 0 间距碰撞——极可能是原理图掉网导致，严禁盲删走线消错！'
            });
        }
    }
}
return {
    componentCount: comps.length,
    padCount: pads.length,
    pads,
    ratsTotal: rats ? Number(rats.total || 0) : 0,
    rats: rats ? (rats.items || []).slice(0, 30) : [],
    drcState: drc ? drc.state : 'unknown',
    drcCount: drc ? Number(drc.totalCount || 0) : 0,
    drcViolations: ((drc && drc.violations) || []).slice(0, 30),
    droppedNetCollisions
};
"""


def _is_explicit_nc(pin_name: str) -> bool:
    upper = pin_name.strip().upper()
    return upper in {"NC", "N.C.", "N/C", "DNC", "UNUSED"}


@dataclass
class AuditFinding:
    severity: str  # "CRITICAL" | "ERROR" | "WARNING"
    scope: str     # "SCH" | "PCB"
    code: str
    message: str
    target: str = ""


@dataclass
class AuditReport:
    passed: bool
    sch_summary: Optional[dict[str, Any]] = None
    pcb_summary: Optional[dict[str, Any]] = None
    findings: list[AuditFinding] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "sch_summary": self.sch_summary,
            "pcb_summary": self.pcb_summary,
            "findings": [asdict(f) for f in self.findings],
        }

    def to_markdown(self) -> str:
        status = "✅ 通过 (PASS)" if self.passed else "❌ 发现阻断性问题 (FAIL)"
        lines = [
            "# LCEDA-Guard 全板防呆审计报告",
            "",
            f"- **审计结论**：{status}",
            f"- **发现问题总数**：`{len(self.findings)}`",
            "",
        ]
        if self.sch_summary:
            s = self.sch_summary
            lines += [
                "## 一、原理图体检摘要",
                f"- 器件数量：`{s['componentCount']}` | 网络数量：`{s['netCount']}`",
                f"- 原理图 DRC：`{'PASS' if s['schDrc'] else 'FAIL'}` | 器件重叠：`{s['overlapCount']}`",
                f"- 异常无网络引脚数：`{len(s['emptyPins'])}`",
                "",
            ]
        if self.pcb_summary:
            p = self.pcb_summary
            lines += [
                "## 二、PCB 体检摘要",
                f"- 器件数量：`{p['componentCount']}` | 焊盘总数：`{p['padCount']}`",
                f"- 剩余飞线：`{p['ratsTotal']}` | PCB DRC：`{p['drcState']}`（`{p['drcCount']}` 条违规）",
                f"- 异常空网络焊盘数：`{len(p['emptyPads'])}`",
                f"- 疑似掉网撞盘高危项 (`minDistance=0`)：`{len(p['droppedNetCollisions'])}`",
                "",
            ]
        if self.findings:
            lines += [
                "## 三、问题清单与修复建议",
                "| 严重度 | 范围 | 规则码 | 目标 | 说明 |",
                "| :---: | :---: | :--- | :--- | :--- |",
            ]
            for f in self.findings:
                lines.append(f"| **{f.severity}** | `{f.scope}` | `{f.code}` | `{f.target}` | {f.message} |")
            lines.append("")
        else:
            lines.append("> 未发现任何异常悬空引脚、掉网焊盘、重叠或 DRC 违规，可安全进入打样/同步流程。")
        return "\n".join(lines)


def run_audit(
    bridge: LCEDABridge,
    sch_uuid: Optional[str] = None,
    pcb_uuid: Optional[str] = None,
    ignore_empty_refs: Iterable[str] = (),
    ignore_empty_pins: Iterable[str] = (),
    timeout: int = 60,
) -> AuditReport:
    """Run full schematic and/or PCB anti-footgun audit against a live JLCEDA Pro session."""
    ignore_refs = {r.strip().upper() for r in ignore_empty_refs if r.strip()}
    ignore_pins = {p.strip().upper() for p in ignore_empty_pins if p.strip()}
    findings: list[AuditFinding] = []
    sch_summary: Optional[dict[str, Any]] = None
    pcb_summary: Optional[dict[str, Any]] = None

    nc_pin_keys: set[str] = set()

    if sch_uuid is not None:
        sch = bridge.invoke(JS_AUDIT_SCH, args={"schUuid": sch_uuid}, timeout=timeout)
        empty_pins = []
        for p in sch["pins"]:
            key = f"{p['ref']}.{p['pin']}".upper()
            if _is_explicit_nc(p["name"]):
                nc_pin_keys.add(key)
                continue
            if not p["net"]:
                if p["ref"].upper() in ignore_refs or key in ignore_pins:
                    continue
                empty_pins.append(f"{p['ref']}.{p['pin']}")
                findings.append(
                    AuditFinding(
                        severity="CRITICAL",
                        scope="SCH",
                        code="SCH_EMPTY_PIN",
                        target=f"{p['ref']}.{p['pin']}",
                        message="原理图引脚未连接任何网络（疑似漏连/改图误删导线）",
                    )
                )
        if not sch["schDrc"]:
            findings.append(
                AuditFinding(
                    severity="ERROR",
                    scope="SCH",
                    code="SCH_DRC_FAIL",
                    target="Schematic",
                    message="原理图 DRC 检查未通过，请在嘉立创EDA中核查电气规则报错",
                )
            )
        if sch["overlapCount"] > 0:
            findings.append(
                AuditFinding(
                    severity="WARNING",
                    scope="SCH",
                    code="SCH_OVERLAP",
                    target=f"{sch['overlapCount']} overlaps",
                    message=f"检测到 {sch['overlapCount']} 处原理图器件重叠",
                )
            )
        sch_summary = {
            "componentCount": sch["componentCount"],
            "netCount": sch["netCount"],
            "schDrc": sch["schDrc"],
            "overlapCount": sch["overlapCount"],
            "emptyPins": empty_pins,
        }

    if pcb_uuid is not None:
        pcb = bridge.invoke(JS_AUDIT_PCB, args={"pcbUuid": pcb_uuid}, timeout=timeout)
        empty_pads = []
        for p in pcb["pads"]:
            key = f"{p['ref']}.{p['pad']}".upper()
            if not p["net"]:
                if p["ref"].upper() in ignore_refs or key in ignore_pins or key in nc_pin_keys:
                    continue
                empty_pads.append(f"{p['ref']}.{p['pad']}")
                findings.append(
                    AuditFinding(
                        severity="CRITICAL",
                        scope="PCB",
                        code="PCB_EMPTY_PAD",
                        target=f"{p['ref']}.{p['pad']}",
                        message=f"PCB 焊盘无网络（坐标 {p['x']},{p['y']}），可能导致打样断线",
                    )
                )
        for col in pcb["droppedNetCollisions"]:
            findings.append(
                AuditFinding(
                    severity="CRITICAL",
                    scope="PCB",
                    code="PCB_DROPPED_NET_COLLISION",
                    target=f"{col['ref']}.{col['pad']}",
                    message=col["warning"],
                )
            )
        if pcb["ratsTotal"] > 0:
            findings.append(
                AuditFinding(
                    severity="ERROR",
                    scope="PCB",
                    code="PCB_UNROUTED_RATLINES",
                    target=f"{pcb['ratsTotal']} ratlines",
                    message=f"PCB 仍有 {pcb['ratsTotal']} 条未布通飞线",
                )
            )
        if pcb["drcCount"] > 0 or pcb["drcState"] != "passed":
            findings.append(
                AuditFinding(
                    severity="ERROR",
                    scope="PCB",
                    code="PCB_DRC_FAIL",
                    target=f"{pcb['drcCount']} violations",
                    message=f"PCB DRC 未通过（状态={pcb['drcState']}，违规数={pcb['drcCount']}）",
                )
            )
        pcb_summary = {
            "componentCount": pcb["componentCount"],
            "padCount": pcb["padCount"],
            "ratsTotal": pcb["ratsTotal"],
            "drcState": pcb["drcState"],
            "drcCount": pcb["drcCount"],
            "emptyPads": empty_pads,
            "droppedNetCollisions": pcb["droppedNetCollisions"],
        }

    has_blocking = any(f.severity in {"CRITICAL", "ERROR"} for f in findings)
    return AuditReport(
        passed=not has_blocking,
        sch_summary=sch_summary,
        pcb_summary=pcb_summary,
        findings=findings,
    )
