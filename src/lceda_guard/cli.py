"""Command-line entry point for lceda-guard."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .auditor import run_audit
from .bom_reconciler import export_reconcile_excel, format_reconcile_markdown, reconcile_bom
from .bridge import LCEDABridge, LCEDACLIError
from .eprj3_parser import audit_epro2_offline, format_offline_audit_markdown, inspect_eprj3
from .netlist_diff import diff_netlists, extract_live_snapshot, load_snapshot, save_snapshot


def _cmd_sessions(args: argparse.Namespace) -> int:
    bridge = LCEDABridge(exe_path=args.exe)
    sessions = bridge.list_sessions()
    print(json.dumps(sessions, ensure_ascii=False, indent=2))
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    if not args.sch_uuid and not args.pcb_uuid:
        print("错误：请至少指定 --sch-uuid 或 --pcb-uuid 之一。", file=sys.stderr)
        return 2
    bridge = LCEDABridge(exe_path=args.exe, session_id=args.session)
    report = run_audit(
        bridge,
        sch_uuid=args.sch_uuid,
        pcb_uuid=args.pcb_uuid,
        ignore_empty_refs=(args.ignore_refs or "").split(","),
        ignore_empty_pins=(args.ignore_pins or "").split(","),
        timeout=args.timeout,
    )
    md = report.to_markdown()
    print(md)
    if args.report:
        Path(args.report).write_text(md, encoding="utf-8")
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return 0 if report.passed else 1


def _cmd_snapshot(args: argparse.Namespace) -> int:
    bridge = LCEDABridge(exe_path=args.exe, session_id=args.session)
    snap = extract_live_snapshot(bridge, sch_uuid=args.sch_uuid, timeout=args.timeout)
    out = save_snapshot(snap, args.out)
    print(f"已导出网表基线快照: {out}（{snap['componentCount']} 器件 / {snap['netCount']} 网络）")
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    baseline = load_snapshot(args.baseline)
    if args.current_file:
        current = load_snapshot(args.current_file)
    else:
        bridge = LCEDABridge(exe_path=args.exe, session_id=args.session)
        current = extract_live_snapshot(bridge, sch_uuid=args.sch_uuid, timeout=args.timeout)

    res = diff_netlists(baseline["nets"], current["nets"])
    md = res.to_markdown()
    print(md)
    if args.report:
        Path(args.report).write_text(md, encoding="utf-8")
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(res.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return 0 if res.exact_match else 1


def _cmd_bom_check(args: argparse.Namespace) -> int:
    rows = reconcile_bom(args.bom, args.inventory)
    md = format_reconcile_markdown(rows)
    print(md)
    if args.out:
        p = export_reconcile_excel(rows, args.out)
        print(f"\n已导出 Excel 对账表: {p}")
    if args.report:
        Path(args.report).write_text(md, encoding="utf-8")
    return 0


def _cmd_inspect_eprj3(args: argparse.Namespace) -> int:
    info = inspect_eprj3(args.file)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def _cmd_audit_file(args: argparse.Namespace) -> int:
    res = audit_epro2_offline(
        args.file,
        ignore_empty_refs=(args.ignore_refs or "").split(","),
        ignore_empty_pins=(args.ignore_pins or "").split(","),
        min_power_mil=args.min_power_mil,
    )
    md = format_offline_audit_markdown(res)
    print(md)
    if args.report:
        Path(args.report).write_text(md, encoding="utf-8")
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return 0 if res["passed"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lceda-guard",
        description="嘉立创EDA专业版 CLI 工程防呆审计、网表零回归比对与库存 BOM 对账工具",
    )
    p.add_argument("--version", action="version", version=f"lceda-guard {__version__}")
    p.add_argument("--exe", help="显式指定 lceda-pro.exe 路径（也可设环境变量 LCEDA_PRO_PATH）")
    p.add_argument("--session", help="显式指定嘉立创EDA会话 ID")
    p.add_argument("--timeout", type=int, default=60, help="单次 CLI 调用超时时间（秒）")

    sub = p.add_subparsers(dest="command", required=True)

    s_sess = sub.add_parser("sessions", help="列出当前活跃的嘉立创EDA专业版 CLI 会话")
    s_sess.set_defaults(func=_cmd_sessions)

    s_aud = sub.add_parser("audit", help="执行全板原理图与 PCB 防呆审计（悬空引脚/掉网焊盘/DRC）")
    s_aud.add_argument("--sch-uuid", help="原理图页面 UUID")
    s_aud.add_argument("--pcb-uuid", help="PCB 文档 UUID")
    s_aud.add_argument("--ignore-refs", default="", help="忽略未用引脚检查的位号白名单（逗号分隔，如 U4）")
    s_aud.add_argument("--ignore-pins", default="", help="忽略特定引脚白名单（逗号分隔，如 U2.4）")
    s_aud.add_argument("--report", help="导出 Markdown 报告路径")
    s_aud.add_argument("--json-out", help="导出 JSON 报告路径")
    s_aud.set_defaults(func=_cmd_audit)

    s_snap = sub.add_parser("snapshot", help="导出当前原理图网表基线 JSON 快照")
    s_snap.add_argument("--sch-uuid", help="原理图页面 UUID")
    s_snap.add_argument("--out", required=True, help="输出 JSON 快照路径")
    s_snap.set_defaults(func=_cmd_snapshot)

    s_diff = sub.add_parser("diff", help="对比黄金基线与当前原理图/快照的逐引脚网表差异")
    s_diff.add_argument("--baseline", required=True, help="基准网表 JSON 路径")
    s_diff.add_argument("--sch-uuid", help="实时比对的原理图页面 UUID")
    s_diff.add_argument("--current-file", help="离线比对的另一份网表 JSON 路径")
    s_diff.add_argument("--report", help="导出 Markdown 比对报告路径")
    s_diff.add_argument("--json-out", help="导出 JSON 比对报告路径")
    s_diff.set_defaults(func=_cmd_diff)

    s_bom = sub.add_parser("bom-check", help="对照本地 Excel 库存表执行 BOM 缺料对账")
    s_bom.add_argument("--bom", required=True, help="工程 BOM 文件路径 (.xlsx/.csv)")
    s_bom.add_argument("--inventory", required=True, help="本地元器件库存表路径 (.xlsx)")
    s_bom.add_argument("--out", help="导出多 Sheet 对账 Excel 路径")
    s_bom.add_argument("--report", help="导出 Markdown 对账报告路径")
    s_bom.set_defaults(func=_cmd_bom_check)

    s_eprj = sub.add_parser("inspect-eprj3", help="离线解析 .epro2/.eprj3 工程元数据与规模统计（无需打开 GUI）")
    s_eprj.add_argument("file", help=".epro2 / .eprj3 / .epro 文件路径")
    s_eprj.set_defaults(func=_cmd_inspect_eprj3)

    s_audf = sub.add_parser("audit-file", help="纯离线执行全板防呆体检（空焊盘/单端网络/电源线宽/丝印 DFM，无需 GUI）")
    s_audf.add_argument("file", help=".epro2 / .eprj3 / .epro 文件路径")
    s_audf.add_argument("--ignore-refs", default="", help="忽略未用焊盘检查的位号白名单（逗号分隔，如 U4）")
    s_audf.add_argument("--ignore-pins", default="", help="忽略特定焊盘白名单（逗号分隔，如 U2.4）")
    s_audf.add_argument("--min-power-mil", type=float, default=15.0, help="电源网络最小线宽阈值 (mil，默认 15)")
    s_audf.add_argument("--report", help="导出 Markdown 报告路径")
    s_audf.add_argument("--json-out", help="导出 JSON 报告路径")
    s_audf.set_defaults(func=_cmd_audit_file)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except LCEDACLIError as exc:
        print(f"[LCEDA-CLI 错误] {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"[执行异常] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
