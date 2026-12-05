import csv
from collections import defaultdict
from io import StringIO

from incoming import related_messages, review_ids
from reconcile import ZERO
from review_state import Decision


FIELDS = (
    "record_type", "bank_date", "activity_available_date", "payout_id", "bank_row_id",
    "bank_source", "stripe_sources", "communication_sources", "stripe_currency",
    "expected_stripe_net", "actual_bank_credit_gbp", "difference_gbp",
    "match_status", "flags", "reviewer_decision", "reviewer_note",
)


def refs(values):
    return "; ".join(f"{ref.file}:{ref.row}" for ref in dict.fromkeys(values))


def item_refs(ledger, items):
    return refs(ref for item in items for ref in (item.ref, *(a.ref for a in ledger.activity[item.id])))


def message_refs(messages, ids):
    return refs(m.ref for m in related_messages(messages, ids))


def safe_text(value):
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")) else value


def uniform_currency(items):
    currencies = {i.currency for i in items}
    return next(iter(currencies)) if len(currencies) == 1 else ""


def export_csv(ledger, decisions, messages):
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=FIELDS)
    writer.writeheader()
    for review in sorted(ledger.reviews.values(), key=lambda r: r.bank.day):
        bank = review.bank
        decision = decisions.get(bank.id, Decision())
        items = [i for _, candidate in review.candidates for i in candidate]
        writer.writerow({
            "record_type": "bank_credit", "bank_date": bank.day,
            "payout_id": safe_text(review.items[0].payout) if review.items else "",
            "bank_row_id": bank.id, "bank_source": refs([bank.ref]),
            "stripe_sources": item_refs(ledger, items),
            "communication_sources": message_refs(messages, review_ids(review)),
            "stripe_currency": review.currency,
            "expected_stripe_net": review.net if review.currency else None,
            "actual_bank_credit_gbp": bank.credit, "difference_gbp": review.difference,
            "match_status": review.status, "flags": " | ".join(review.issues),
            "reviewer_decision": decision.status, "reviewer_note": safe_text(decision.note),
        })
    groups = defaultdict(list)
    for item in ledger.pending:
        groups[item.available.date(), item.currency].append(item)
    for (available, currency), items in groups.items():
        writer.writerow({
            "record_type": "unlinked_stripe_activity", "activity_available_date": available,
            "stripe_sources": item_refs(ledger, items),
            "communication_sources": message_refs(messages, {i.id for i in items}),
            "stripe_currency": currency, "expected_stripe_net": sum((i.net for i in items), ZERO),
            "match_status": "Review", "flags": f"{len(items)} activity rows have no payout in the supplied exports.",
        })
    for ident, items in ledger.orphans.items():
        currency = uniform_currency(items)
        writer.writerow({
            "record_type": "unlinked_stripe_payout", "payout_id": safe_text(ident),
            "stripe_sources": item_refs(ledger, items),
            "communication_sources": message_refs(messages, {ident, *(i.id for i in items)}),
            "stripe_currency": currency,
            "expected_stripe_net": sum((i.net for i in items), ZERO) if currency else None,
            "match_status": "Review", "flags": "No bank credit on the payout effective date.",
        })
    return output.getvalue()
