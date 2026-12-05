import csv
import unittest
from pathlib import Path

from export_review import export_csv
from reconcile import OPEN_BANK_ID, load
from review_state import Decision


class ExportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = load(Path(__file__).resolve().parent / "pack")

    def test_bank_credit_and_reviewer_decision_are_auditable(self):
        data = export_csv(self.ledger, {OPEN_BANK_ID: Decision("flagged", "Check, then close.")}, [])
        rows = list(csv.DictReader(data.splitlines()))
        bank = next(row for row in rows if row["bank_row_id"] == OPEN_BANK_ID)
        self.assertEqual(bank["payout_id"], "po_1TmLk20261016a")
        self.assertEqual(bank["bank_source"], "clients/larkhall/bank/2026-10.csv:30")
        self.assertIn("payout_reconciliation_2026-10.csv:114", bank["stripe_sources"])
        self.assertIn("balance_change_from_activity_2026-10.csv:75", bank["stripe_sources"])
        self.assertEqual(bank["expected_stripe_net"], "1734.70")
        self.assertEqual(bank["actual_bank_credit_gbp"], "1734.70")
        self.assertEqual(bank["difference_gbp"], "0.00")
        self.assertEqual(bank["match_status"], "Reconciled")
        self.assertEqual(bank["reviewer_decision"], "flagged")
        self.assertEqual(bank["reviewer_note"], "Check, then close.")

    def test_pending_has_flag_without_fabricated_bank_amount(self):
        rows = list(csv.DictReader(export_csv(self.ledger, {}, []).splitlines()))
        pending = [row for row in rows if row["record_type"] == "unlinked_stripe_activity"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["expected_stripe_net"], "2955.02")
        self.assertEqual(pending[0]["activity_available_date"], "2026-12-04")
        self.assertEqual(pending[0]["actual_bank_credit_gbp"], "")
        self.assertEqual(pending[0]["difference_gbp"], "")
        self.assertIn("59 activity rows", pending[0]["flags"])

    def test_spreadsheet_does_not_execute_formula_in_reviewer_note(self):
        data = export_csv(self.ledger, {OPEN_BANK_ID: Decision("flagged", "=1+1")}, [])
        row = next(row for row in csv.DictReader(data.splitlines()) if row["bank_row_id"] == OPEN_BANK_ID)
        self.assertEqual(row["reviewer_note"], "'=1+1")
