import unittest
from decimal import Decimal
from pathlib import Path

from reconcile import OPEN_BANK_ID, WORKED_BANK_ID, load


class PackReconciliationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = load(Path(__file__).resolve().parent / "pack")

    def test_worked_example_agrees_with_tom(self):
        review = self.ledger.reviews[WORKED_BANK_ID]
        self.assertTrue(review.tom_agrees)
        self.assertEqual(review.bank.ref.row, 9)
        self.assertEqual(review.items[0].payout, "po_1TmLk20260703a")
        self.assertEqual({i.ref.row for i in review.items}, set(range(2, 41)))
        self.assertEqual(review.difference, Decimal("0.00"))

    def test_open_example_accounts_for_refund_and_dispute(self):
        review = self.ledger.reviews[OPEN_BANK_ID]
        self.assertEqual(review.status, "Reconciled")
        self.assertEqual(review.bank.ref.row, 30)
        self.assertEqual(review.gross("charge"), Decimal("1860.00"))
        self.assertEqual(review.gross("refund"), Decimal("-28.00"))
        self.assertEqual(review.gross("dispute"), Decimal("-42.00"))
        self.assertEqual(review.fees, Decimal("55.30"))
        self.assertEqual(review.net, Decimal("1734.70"))
        dispute = next(i for i in review.items if i.category == "dispute")
        self.assertEqual(dispute.ref.row, 114)
        self.assertEqual(self.ledger.activity[dispute.id][0].ref.row, 75)

    def test_pending_not_counted_as_payouts(self):
        self.assertEqual(len(self.ledger.reviews), 26)
        self.assertFalse(self.ledger.errors)
        self.assertFalse(self.ledger.orphans)
        self.assertTrue(all(r.status == "Reconciled" for r in self.ledger.reviews.values()))
        self.assertEqual(len(self.ledger.pending), 59)
        self.assertEqual({i.available.date().isoformat() for i in self.ledger.pending}, {"2026-12-04"})
        self.assertEqual(sum(i.net for i in self.ledger.pending), Decimal("2955.02"))


if __name__ == "__main__":
    unittest.main()
