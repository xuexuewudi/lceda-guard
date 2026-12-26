"""Normalized netlist snapshot & zero-regression semantic diff engine."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .bridge import LCEDABridge

JS_EXTRACT_NETLIST = r"""
const schUuid = __CLI__.args.schUuid;
if (schUuid) {
    const tab = await eda.dmt_EditorControl.openDocument(schUuid);
    await eda.dmt_EditorControl.waitForDocumentReady(tab);
    await eda.dmt_EditorControl.activateDocument(tab);
}
const netObj = JSON.parse(await eda.sch_Netlist.getNetlist());
const nets = {};
for (const [cid, c] of Object.entries(netObj.components || {})) {
    const ref = c.props && c.props.Designator ? c.props.Designator : cid;
    for (const [pnum, pinfo] of Object.entries(c.pinInfoMap || {})) {
        const net = typeof pinfo === 'string' ? pinfo : (pinfo.net || pinfo.netName || '');
        if (!net) continue;
        if (!nets[net]) nets[net] = [];
        nets[net].push(ref + '.' + pnum);
    }
}
for (const k of Object.keys(nets)) nets[k].sort();
return {
    componentCount: Object.keys(netObj.components || {}).length,
    netCount: Object.keys(nets).length,
    nets
};
"""


def extract_live_snapshot(
    bridge: LCEDABridge, sch_uuid: Optional[str] = None, timeout: int = 45
) -> dict[str, Any]:
    raw = bridge.invoke(JS_EXTRACT_NETLIST, args={"schUuid": sch_uuid}, timeout=timeout)
    return {
        "schema": "lceda-guard-netlist/v1",
        "capturedAt": datetime.now(timezone.utc).isoformat(),
        "schUuid": sch_uuid or "",
        "componentCount": raw["componentCount"],
        "netCount": raw["netCount"],
        "nets": {k: sorted(v) for k, v in sorted(raw["nets"].items())},
    }


def save_snapshot(snapshot: dict[str, Any], out_path: str | Path) -> Path:
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def load_snapshot(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if p.suffix.lower() in {".epro2", ".eprj3", ".epro"}:
        from .eprj3_parser import parse_epro2

        parsed = parse_epro2(p)
        return {
            "schema": "lceda-guard-netlist/v1",
            "source": str(p),
            "componentCount": parsed.component_count,
            "netCount": parsed.net_count,
            "nets": parsed.nets,
        }
    data = json.loads(p.read_text(encoding="utf-8"))
    if "nets" in data:
        return data
    if "baselineNets" in data:
        return {"nets": data["baselineNets"]}
    raise ValueError(f"无法识别的网表快照格式: {path}")


@dataclass
class NetDiffResult:
    exact_match: bool
    baseline_net_count: int
    current_net_count: int
    renamed_nets: list[dict[str, Any]] = field(default_factory=list)
    added_nets: dict[str, list[str]] = field(default_factory=dict)
    removed_nets: dict[str, list[str]] = field(default_factory=dict)
    changed_nets: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_markdown(self) -> str:
        if self.exact_match:
            return (
                "# LCEDA-Guard 网表回归比对报告\n\n"
                f"- **比对结果**：✅ **100% 完全一致（0 差异）**\n"
                f"- **网络总数**：`{self.baseline_net_count}` → `{self.current_net_count}`\n"
            )
        lines = [
            "# LCEDA-Guard 网表回归比对报告",
            "",
            "- **比对结果**：❌ **检测到网表差异**",
            f"- **网络总数**：`{self.baseline_net_count}` → `{self.current_net_count}`",
            "",
        ]
        if self.renamed_nets:
            lines.append("## 疑似网络重命名（引脚集合完全一致）")
            for item in self.renamed_nets:
                lines.append(f"- `{item['from']}` → `{item['to']}`（{len(item['pins'])} 脚）")
            lines.append("")
        if self.removed_nets:
            lines.append("## 丢失的网络")
            for k, pins in self.removed_nets.items():
                lines.append(f"- **`{k}`**：`{', '.join(pins)}`")
            lines.append("")
        if self.added_nets:
            lines.append("## 新增的网络")
            for k, pins in self.added_nets.items():
                lines.append(f"- **`{k}`**：`{', '.join(pins)}`")
            lines.append("")
        if self.changed_nets:
            lines.append("## 引脚发生变化的网络")
            lines.append("| 网络名 | 缺失引脚 (Missing) | 多出引脚 (Extra) |")
            lines.append("| :--- | :--- | :--- |")
            for item in self.changed_nets:
                m = ", ".join(item["missing"]) or "-"
                e = ", ".join(item["extra"]) or "-"
                lines.append(f"| `{item['net']}` | `{m}` | `{e}` |")
            lines.append("")
        return "\n".join(lines)


def diff_netlists(
    baseline_nets: dict[str, list[str]], current_nets: dict[str, list[str]]
) -> NetDiffResult:
    b_norm = {k: sorted(set(v)) for k, v in baseline_nets.items()}
    c_norm = {k: sorted(set(v)) for k, v in current_nets.items()}

    b_keys = set(b_norm.keys())
    c_keys = set(c_norm.keys())

    only_b = sorted(b_keys - c_keys)
    only_c = sorted(c_keys - b_keys)

    # Detect pure net renames (identical pin sets)
    renamed: list[dict[str, Any]] = []
    matched_b: set[str] = set()
    matched_c: set[str] = set()
    for kb in only_b:
        for kc in only_c:
            if kc in matched_c:
                continue
            if b_norm[kb] == c_norm[kc]:
                renamed.append({"from": kb, "to": kc, "pins": b_norm[kb]})
                matched_b.add(kb)
                matched_c.add(kc)
                break

    removed = {k: b_norm[k] for k in only_b if k not in matched_b}
    added = {k: c_norm[k] for k in only_c if k not in matched_c}

    changed: list[dict[str, Any]] = []
    for k in sorted(b_keys & c_keys):
        if b_norm[k] != c_norm[k]:
            changed.append(
                {
                    "net": k,
                    "missing": sorted(set(b_norm[k]) - set(c_norm[k])),
                    "extra": sorted(set(c_norm[k]) - set(b_norm[k])),
                }
            )

    exact = not (renamed or removed or added or changed)
    return NetDiffResult(
        exact_match=exact,
        baseline_net_count=len(b_norm),
        current_net_count=len(c_norm),
        renamed_nets=renamed,
        added_nets=added,
        removed_nets=removed,
        changed_nets=changed,
    )
