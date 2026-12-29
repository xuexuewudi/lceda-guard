"""Inventory-driven BOM reconciler (matches project BOM against local Excel stock)."""

from __future__ import annotations

import csv
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

LCSC_RE = re.compile(r"\bC\d{4,10}\b", re.IGNORECASE)


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _extract_lcsc(text: Any) -> str:
    m = LCSC_RE.search(str(text or ""))
    return m.group(0).upper() if m else ""


def _to_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(str(val).strip()))
    except Exception:
        return default


def _find_col(headers: list[str], candidates: list[str]) -> Optional[int]:
    for idx, h in enumerate(headers):
        hl = h.lower()
        for cand in candidates:
            if cand in hl:
                return idx
    return None


@dataclass
class BomItem:
    designator: str
    name: str
    footprint: str
    lcsc: str
    qty: int
    desc: str = ""


@dataclass
class StockItem:
    name: str
    category: str
    lcsc: str
    available: int


@dataclass
class ReconcileRow:
    designator: str
    name: str
    footprint: str
    lcsc: str
    required_qty: int
    stock_qty: int
    shortage_qty: int
    matched_stock: str
    status: str  # "IN_STOCK" | "PARTIAL" | "MISSING"


def _detect_header_row(rows: list[list[Any]], keywords: list[str]) -> int:
    best_idx = 0
    best_hits = -1
    for i, r in enumerate(rows[:10]):
        non_empty = [_norm(x).lower() for x in r if _norm(x)]
        if len(non_empty) < 2:
            continue
        hits = sum(1 for cell in non_empty if any(k in cell for k in keywords))
        if hits > best_hits:
            best_hits = hits
            best_idx = i
    return best_idx


def load_bom(path: str | Path) -> list[BomItem]:
    p = Path(path)
    if p.suffix.lower() in {".epro2", ".eprj3", ".epro"}:
        from .eprj3_parser import parse_epro2

        parsed = parse_epro2(p)
        grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
        for comp in parsed.components:
            key = (comp["lcsc"], comp["name"], comp["footprint"])
            if key not in grouped:
                grouped[key] = {
                    "refs": [],
                    "name": comp["name"],
                    "footprint": comp["footprint"],
                    "lcsc": comp["lcsc"],
                    "desc": comp["value"],
                }
            grouped[key]["refs"].append(comp["ref"])
        return [
            BomItem(
                designator=", ".join(sorted(v["refs"])),
                name=v["name"],
                footprint=v["footprint"],
                lcsc=v["lcsc"],
                qty=len(v["refs"]),
                desc=v["desc"],
            )
            for v in grouped.values()
        ]

    rows: list[list[Any]] = []
    if p.suffix.lower() == ".csv":
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
    else:
        wb = openpyxl.load_workbook(p, data_only=True)
        ws = wb.active
        rows = [list(r) for r in ws.iter_rows(values_only=True)]

    header_row = _detect_header_row(
        rows, ["designator", "位号", "comment", "型号", "数量", "quantity", "封装", "lcsc"]
    )
    headers = [_norm(x) for x in rows[header_row]]
    c_des = _find_col(headers, ["designator", "位号", "ref"])
    c_name = _find_col(headers, ["comment", "name", "型号", "名称", "器件", "规格", "value"])
    c_fp = _find_col(headers, ["footprint", "package", "封装"])
    c_lcsc = _find_col(headers, ["lcsc", "supplier part", "立创", "编号", "料号"])
    c_qty = _find_col(headers, ["quantity", "qty", "数量", "用量"])
    c_desc = _find_col(headers, ["参数", "说明", "备注", "description", "remark", "note"])
    c_mpn = _find_col(headers, ["manufacturer part", "mpn", "原厂型号", "厂家型号"])
    c_val = _find_col(headers, ["value", "值"])

    items: list[BomItem] = []
    for r in rows[header_row + 1 :]:
        if not any(r):
            continue
        des = _norm(r[c_des]) if c_des is not None and c_des < len(r) else ""
        name = _norm(r[c_name]) if c_name is not None and c_name < len(r) else ""
        if not des and not name:
            continue
        if any(k in (des + name) for k in ["合计", "总计", "total"]):
            continue
        fp = _norm(r[c_fp]) if c_fp is not None and c_fp < len(r) else ""
        desc_parts = []
        if c_desc is not None and c_desc < len(r) and _norm(r[c_desc]):
            desc_parts.append(_norm(r[c_desc]))
        if c_mpn is not None and c_mpn < len(r) and _norm(r[c_mpn]):
            desc_parts.append(_norm(r[c_mpn]))
        if c_val is not None and c_val < len(r) and _norm(r[c_val]):
            desc_parts.append(_norm(r[c_val]))
        desc = " ".join(desc_parts)
        lcsc_raw = r[c_lcsc] if c_lcsc is not None and c_lcsc < len(r) else ""
        lcsc = _extract_lcsc(lcsc_raw) or _extract_lcsc(name)
        qty = _to_int(r[c_qty], 0) if c_qty is not None and c_qty < len(r) else 0
        if qty <= 0 and des:
            qty = len([d for d in re.split(r"[,，\s]+", des) if d])
        items.append(BomItem(designator=des, name=name, footprint=fp, lcsc=lcsc, qty=max(qty, 1), desc=desc))
    return items


def load_inventory(path: str | Path) -> list[StockItem]:
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb.active
    rows = [list(r) for r in ws.iter_rows(values_only=True)]

    header_row = _detect_header_row(
        rows, ["名称", "型号", "器件", "商品", "类别", "分类", "当前库存", "剩余", "入库", "数量"]
    )
    headers = [_norm(x) for x in rows[header_row]]
    c_name = _find_col(headers, ["商品名称", "名称", "型号", "器件", "品名", "name"])
    c_cat = _find_col(headers, ["分类", "类别", "category"])
    c_lcsc = _find_col(headers, ["立创", "lcsc", "料号", "编号"])
    c_avail = _find_col(headers, ["当前库存", "剩余", "可用", "available", "stock"])
    if c_avail is None:
        c_avail = _find_col(headers, ["入库数量", "数量", "qty"])

    items: list[StockItem] = []
    for r in rows[header_row + 1 :]:
        if not any(r):
            continue
        name = _norm(r[c_name]) if c_name is not None and c_name < len(r) else ""
        if not name or any(k in name for k in ["合计", "总计", "汇总"]):
            continue
        cat = _norm(r[c_cat]) if c_cat is not None and c_cat < len(r) else ""
        lcsc_raw = r[c_lcsc] if c_lcsc is not None and c_lcsc < len(r) else ""
        lcsc = _extract_lcsc(lcsc_raw) or _extract_lcsc(name)
        avail = _to_int(r[c_avail], 0) if c_avail is not None and c_avail < len(r) else 0
        items.append(StockItem(name=name, category=cat, lcsc=lcsc, available=max(avail, 0)))
    return items


def _extract_pkg(text: str) -> str:
    up = text.upper()
    for pkg in ["0402", "0603", "0805", "1206", "SOT-23-5", "SOT-23", "TO-252", "LQFP-48", "SOD-123", "SMA", "SMB", "SMC"]:
        if pkg in up:
            return pkg
    return ""


def _norm_val_tokens(text: str) -> set[str]:
    s = text.lower().replace("μ", "u").replace("µ", "u")
    s = s.replace("kω", "k").replace("mω", "m").replace("ω", "r")
    # Normalize capacitor/resistor values like 100nf, 0.1uf, 10k, 4.7k, 22pf, 100r, 22r
    toks = set(re.findall(r"\b\d+(?:\.\d+)?(?:pf|nf|uf|k|m|r|uh|mh|v|a)\b", s))
    if "0.1uf" in toks:
        toks.add("100nf")
    if "100nf" in toks:
        toks.add("0.1uf")
    if "0.01uf" in toks:
        toks.add("10nf")
    if "10nf" in toks:
        toks.add("0.01uf")
    return toks


def _match_stock(bom: BomItem, stocks: list[StockItem]) -> Optional[StockItem]:
    if bom.lcsc:
        for s in stocks:
            if s.lcsc and s.lcsc == bom.lcsc:
                return s

    b_text = f"{bom.name} {bom.desc} {bom.footprint}"
    b_mpns = [t.upper() for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-/]{4,}", f"{bom.name} {bom.desc}") if any(c.isalpha() for c in t) and any(c.isdigit() for c in t)]
    b_pkg = _extract_pkg(f"{bom.footprint} {bom.name}")
    b_vals = _norm_val_tokens(b_text)
    is_res = bom.designator.upper().startswith("R") and not bom.designator.upper().startswith("RT")
    is_cap = bom.designator.upper().startswith("C")
    is_sw = bom.designator.upper().startswith(("SW", "KEY"))
    is_conn = bom.designator.upper().startswith(("J", "P", "CN", "H"))

    best: tuple[int, Optional[StockItem]] = (0, None)
    for s in stocks:
        s_up = s.name.upper()
        s_cat = s.category
        if is_res and any(x in s.name.upper() for x in ["NTC", "热敏", "排阻"]) and not any(x in b_text.upper() for x in ["NTC", "热敏", "排阻"]):
            continue
        score = 0
        # 1. Exact MPN substring match (strongest)
        for mpn in b_mpns:
            base_mpn = mpn.split("-")[0]
            if len(mpn) >= 5 and mpn in s_up:
                score += 10
            elif len(base_mpn) >= 5 and base_mpn in s_up:
                score += 6
        # 2. Passive value + package match (e.g. 0603 + 10k / 100nF)
        s_vals = _norm_val_tokens(s.name)
        s_pkg = _extract_pkg(s.name)
        if b_vals and s_vals and (b_vals & s_vals):
            if (is_res and ("电阻" in s_cat or "电阻" in s.name)) or (is_cap and ("电容" in s_cat or "电容" in s.name)):
                score += 5
                if b_pkg and s_pkg == b_pkg:
                    score += 4
        elif b_pkg and s_pkg and b_pkg == s_pkg and score >= 6:
            score += 2
        # 3. Tactile switch dimension match (e.g. 4*4*1.5 / 4x4x1.5)
        if is_sw and ("开关" in s_cat or "轻触开关" in s.name):
            b_dims = re.findall(r"\d+\s*[\*x×]\s*\d+(?:\s*[\*x×]\s*\d+(?:\.\d+)?)?", b_text.lower())
            for dm in b_dims:
                norm_dm = re.sub(r"\s*[\*x×]\s*", "*", dm)
                norm_sn = re.sub(r"\s*[\*x×]\s*", "*", s.name.lower())
                if norm_dm in norm_sn:
                    score += 9
        # 4. Pin header / socket pitch & pin-count match (e.g. 2.54mm 4P / 04P)
        if is_conn and ("连接器" in s_cat or "母座" in s.name or "排针" in s.name or "排座" in s.name):
            if ("2.54" in b_text or "PM254" in b_text.upper()) and "2.54" in s.name:
                b_pins = set(int(x) for x in re.findall(r"(?:^|[^0-9.])0?(\d{1,2})\s*P(?:IN|\b|[^0-9A-Z])", b_text.upper()))
                s_pins = set(int(x) for x in re.findall(r"(?:^|[^0-9.])0?(\d{1,2})\s*P(?:IN|\b|[^0-9A-Z])", s.name.upper()))
                if b_pins and (b_pins & s_pins):
                    score += 8

        if score > best[0]:
            best = (score, s)

    return best[1] if best[0] >= 6 else None


def reconcile_bom(bom_path: str | Path, inventory_path: str | Path) -> list[ReconcileRow]:
    bom_items = load_bom(bom_path)
    stock_items = load_inventory(inventory_path)
    results: list[ReconcileRow] = []
    for b in bom_items:
        match = _match_stock(b, stock_items)
        stock_qty = match.available if match else 0
        shortage = max(0, b.qty - stock_qty)
        if shortage == 0:
            status = "IN_STOCK"
        elif stock_qty > 0:
            status = "PARTIAL"
        else:
            status = "MISSING"
        results.append(
            ReconcileRow(
                designator=b.designator,
                name=b.name,
                footprint=b.footprint,
                lcsc=b.lcsc,
                required_qty=b.qty,
                stock_qty=stock_qty,
                shortage_qty=shortage,
                matched_stock=match.name if match else "",
                status=status,
            )
        )
    return results


def export_reconcile_excel(rows: list[ReconcileRow], out_path: str | Path) -> Path:
    wb = openpyxl.Workbook()
    headers = ["位号", "型号/规格", "封装", "立创编号", "需求数量", "库存可用", "需补购数量", "匹配库存项", "状态"]
    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(bold=True, color="FFFFFF")
    fills = {
        "IN_STOCK": PatternFill("solid", fgColor="E2EFDA"),
        "PARTIAL": PatternFill("solid", fgColor="FFF2CC"),
        "MISSING": PatternFill("solid", fgColor="FCE4D6"),
    }

    sheets = [
        ("全量BOM对账", rows),
        ("缺料采购清单", [r for r in rows if r.shortage_qty > 0]),
        ("库存直接复用", [r for r in rows if r.shortage_qty == 0]),
    ]

    for idx, (title, subset) in enumerate(sheets):
        ws = wb.active if idx == 0 else wb.create_sheet(title)
        ws.title = title
        ws.append(headers)
        for col in range(1, len(headers) + 1):
            c = ws.cell(1, col)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center")
        for r in subset:
            ws.append(
                [
                    r.designator,
                    r.name,
                    r.footprint,
                    r.lcsc,
                    r.required_qty,
                    r.stock_qty,
                    r.shortage_qty,
                    r.matched_stock,
                    r.status,
                ]
            )
            ws.cell(ws.max_row, 9).fill = fills.get(r.status, PatternFill())
        widths = [18, 30, 14, 14, 10, 10, 12, 34, 12]
        for col, w in enumerate(widths, 1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = w

    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    wb.save(p)
    return p


def format_reconcile_markdown(rows: list[ReconcileRow]) -> str:
    in_stock = sum(1 for r in rows if r.status == "IN_STOCK")
    missing = [r for r in rows if r.shortage_qty > 0]
    lines = [
        "# LCEDA-Guard 库存驱动 BOM 对账报告",
        "",
        f"- **BOM 种类数**：`{len(rows)}` | **库存直接满足**：`{in_stock}` | **需补购种类**：`{len(missing)}`",
        "",
    ]
    if missing:
        lines += [
            "## 缺料补购清单",
            "| 位号 | 型号/规格 | 封装 | 立创编号 | 需求 | 库存 | 需补购 |",
            "| :--- | :--- | :--- | :--- | :---: | :---: | :---: |",
        ]
        for r in missing:
            lines.append(
                f"| `{r.designator}` | {r.name} | `{r.footprint}` | `{r.lcsc or '-'}` | {r.required_qty} | {r.stock_qty} | **{r.shortage_qty}** |"
            )
    else:
        lines.append("> 🎉 所有 BOM 器件均在本地库存中满足，无需补购！")
    return "\n".join(lines)
