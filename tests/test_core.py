"""Unit tests for lceda-guard core netlist diff & offline audit logic."""

import unittest

from lceda_guard.netlist_diff import diff_netlists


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


if __name__ == "__main__":
    unittest.main()
