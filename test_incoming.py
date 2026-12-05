import unittest
from datetime import date
from pathlib import Path

from incoming import Message, load_incoming, related_messages, review_ids
from reconcile import OPEN_BANK_ID, Ref, load


class IncomingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = Path(__file__).resolve().parent / "pack"
        cls.ledger = load(cls.pack)

    def test_december_communications_have_sources_but_do_not_clear_stripe_items(self):
        messages, errors = load_incoming(self.pack)
        self.assertEqual(errors, [])
        self.assertEqual({m.channel for m in messages}, {"Email", "WhatsApp", "Transcript"})
        self.assertTrue(all(m.day >= date(2026, 12, 1) for m in messages))
        email = next(m for m in messages if m.channel == "Email")
        self.assertEqual(email.id, "<fwd-steamline-20261201@larkhallcoffee.test>")
        self.assertTrue(email.scope.startswith("Wholesale enquiry"))
        self.assertEqual(email.ref.row, 4)
        transcript = next(m for m in messages if m.channel == "Transcript")
        self.assertTrue(transcript.scope.startswith("Market-stall cash float"))
        self.assertEqual(transcript.ref.row, 1)
        identifiers = set().union(*(review_ids(r) for r in self.ledger.reviews.values()))
        identifiers.update(i.id for i in self.ledger.pending)
        self.assertEqual(related_messages(messages, identifiers), [])

    def test_exact_source_id_links_instead_of_shared_date_or_amount(self):
        review = self.ledger.reviews[OPEN_BANK_ID]
        identifiers = review_ids(review)
        ref = Ref("this-week/larkhall/transcripts/demo.txt", 1)
        m1 = Message("context", ref, review.bank.day, "Transcript", "Question", "The £1734.70 deposit")
        m2 = Message("linked", ref, review.bank.day, "Transcript", "Question", "See txn_3TmLk010724.")
        self.assertEqual(related_messages([m1, m2], identifiers), [m2])
