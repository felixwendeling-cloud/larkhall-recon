import tempfile
import unittest
from pathlib import Path

from review_state import Decision, ReviewStore


class ReviewStoreTest(unittest.TestCase):
    def test_reloads_decisions_and_updates_independently(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "review_state.json"
            store = ReviewStore(path)
            store.save("a", "approved", "")
            store.save("b", "flagged", "  Request next payout.  ")
            self.assertEqual(ReviewStore(path).snapshot(), {
                "a": Decision("approved", ""), "b": Decision("flagged", "Request next payout."),
            })
            store.save("b", "approved", "Received")
            self.assertEqual(ReviewStore(path).snapshot()["b"], Decision("approved", "Received"))

    def test_flag_requires_note_and_invalid_decisions_do_not_write(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "review_state.json"
            store = ReviewStore(path)
            for status, note in (("flagged", " "), ("invalid", "note"), ("approved", "a" * 1001)):
                with self.subTest(status=status), self.assertRaises(ValueError):
                    store.save("a", status, note)
            self.assertFalse(path.exists())
