"""Unit, offline integration, and error-handling tests for lceda-guard."""

import tempfile
import unittest
from pathlib import Path

from lceda_guard.bom_reconciler import load_bom
from lceda_guard.cli import main as cli_main
from lceda_guard.eprj3_parser import audit_epro2_offline, parse_epro2
from lceda_guard.netlist_diff import diff_netlists, load_snapshot

ROOT = Path(__file__).resolve().parent.parent
T12_EPRO2 = ROOT / "examples" / "ProPrj_STM32_T12_Desktop_Station_2026-12-26.epro2"
T12_BROKEN = ROOT / "examples" / "cases" / "case1_t12_broken_r15.epro2"
T12_BASELINE = ROOT / "examples" / "t12_baseline_netlist.json"


class TestNetlistDiff(unittest.TestCase):
    def test_exact_match(self) -> None:
        base = {"+3V3": ["U2.5", "U4.24"], "OP_OUT": ["C13.2", "R14.2", "R15.1", "U3.1"]}
        res = diff_netlists(base, base)
        self.assertTrue(res.exact_match)
        self.assertEqual(res.changed_nets, [])
        self.assertEqual(res.renamed_nets, [])

    def test_detects_dropped_pin_like_r15_1(self) -> None:
        base = {"OP_OUT": ["C13.2", "R14.2", "R15.1", "U3.1"]}
        broken = {"OP_OUT": ["C13.2", "R14.2", "U3.1"]}
        res = diff_netlists(base, broken)
        self.assertFalse(res.exact_match)
        self.assertEqual(len(res.changed_nets), 1)
        self.assertEqual(res.changed_nets[0]["net"], "OP_OUT")
        self.assertEqual(res.changed_nets[0]["missing"], ["R15.1"])

    def test_detects_net_rename(self) -> None:
        base = {"BZ_POS": ["BZ1.1", "D7.2", "Q4.3"]}
        renamed = {"BUZ_DRV": ["BZ1.1", "D7.2", "Q4.3"]}
        res = diff_netlists(base, renamed)
        self.assertFalse(res.exact_match)
        self.assertEqual(len(res.renamed_nets), 1)
        self.assertEqual(res.renamed_nets[0]["from"], "BZ_POS")
        self.assertEqual(res.renamed_nets[0]["to"], "BUZ_DRV")


class TestOfflineEpro2(unittest.TestCase):
    def test_t12_offline_netlist_matches_live_cli_baseline(self) -> None:
        self.assertTrue(T12_EPRO2.is_file(), "T12 .epro2 archive missing")
        parsed = parse_epro2(T12_EPRO2)
        self.assertEqual(parsed.component_count, 82)
        self.assertEqual(parsed.pad_count, 237)
        self.assertEqual(parsed.net_count, 37)

        baseline = load_snapshot(T12_BASELINE)
        res = diff_netlists(baseline["nets"], parsed.nets)
        self.assertTrue(res.exact_match, f"Offline parser differed from live CLI: {res}")

    def test_t12_offline_audit_passes_with_zero_empty_pads(self) -> None:
        res = audit_epro2_offline(T12_EPRO2, ignore_empty_refs=["U4"], ignore_empty_pins=["U2.4"])
        self.assertTrue(res["passed"])
        self.assertEqual(res["emptyPads"], [])
        self.assertEqual(res["singlePinNets"], [])

    def test_offline_bom_extraction_from_epro2(self) -> None:
        items = load_bom(T12_EPRO2)
        total_qty = sum(i.qty for i in items)
        self.assertEqual(total_qty, 82)
        lcscs = {i.lcsc for i in items if i.lcsc}
        self.assertIn("C30878", lcscs)   # TI OPA333AIDBVR
        self.assertIn("C130005", lcscs)  # TI LP5907QMFX-3.3Q1


class TestCLIExitCodesAndErrorHandling(unittest.TestCase):
    def test_missing_file_returns_exit_code_2(self) -> None:
        rc = cli_main(["audit-file", "non_existent_project.epro2"])
        self.assertEqual(rc, 2)

    def test_corrupted_non_zip_file_returns_exit_code_2(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".epro2", delete=False) as tf:
            tf.write(b"not-a-valid-zip-archive")
            bad_path = Path(tf.name)
        try:
            rc = cli_main(["inspect-eprj3", str(bad_path)])
            self.assertEqual(rc, 2)
        finally:
            bad_path.unlink(missing_ok=True)

    def test_broken_r15_case_returns_exit_code_1(self) -> None:
        if T12_BROKEN.is_file():
            rc = cli_main(["audit-file", str(T12_BROKEN), "--ignore-refs", "U4", "--ignore-pins", "U2.4"])
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
