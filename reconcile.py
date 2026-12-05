import csv
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path


ZERO = Decimal("0.00")
WORKED_BANK_ID = "lar-bank-202607-0009"
OPEN_BANK_ID = "lar-bank-202610-0030"
TOM_FILE = "worked-examples/larkhall/tom-working-papers/Larkhall Working Papers Q2 Aug 2026.xlsx"
TOM_VALUES = (38, Decimal("1920"), Decimal("-45"), ZERO, Decimal("36.40"), Decimal("1838.60"))


@dataclass(frozen=True)
class Ref:
    file: str
    row: int


@dataclass(frozen=True)
class Bank:
    id: str
    ref: Ref
    day: date
    description: str
    credit: Decimal
    fingerprint: tuple


@dataclass(frozen=True)
class Item:
    id: str
    ref: Ref
    created: datetime
    available: datetime
    currency: str
    description: str
    category: str
    gross: Decimal
    fee: Decimal
    net: Decimal
    payout: str
    effective: datetime | None

    @property
    def evidence_values(self):
        return (self.created, self.available, self.currency, self.description,
                self.category, self.gross, self.fee, self.net)


@dataclass
class Review:
    bank: Bank
    candidates: list
    items: list = field(default_factory=list)
    issues: list = field(default_factory=list)

    @property
    def status(self):
        return "Review" if self.issues else "Reconciled"

    @property
    def currency(self):
        currencies = {i.currency for i in self.items}
        return next(iter(currencies)) if len(currencies) == 1 else None

    @property
    def difference(self):
        if self.currency != "GBP":
            return None
        return self.bank.credit - self.net

    @property
    def net(self):
        return sum((i.net for i in self.items), ZERO)

    @property
    def fees(self):
        return sum((i.fee for i in self.items), ZERO)

    def gross(self, category):
        return sum((i.gross for i in self.items if i.category == category), ZERO)

    @property
    def tom_agrees(self):
        return self.bank.id == WORKED_BANK_ID and self.status == "Reconciled" and (
            sum(i.category == "charge" for i in self.items),
            self.gross("charge"), self.gross("refund"), self.gross("dispute"),
            self.fees, self.net,
        ) == TOM_VALUES


@dataclass
class Ledger:
    reviews: dict = field(default_factory=dict)
    activity: dict = field(default_factory=lambda: defaultdict(list))
    pending: list = field(default_factory=list)
    orphans: dict = field(default_factory=dict)
    sources: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)


def read_rows(root, path, encoding):
    filename = path.relative_to(root).as_posix()
    with path.open(encoding=encoding, newline="") as stream:
        reader = csv.reader(stream, strict=True)
        headers = next(reader, [])
        while headers:
            line = reader.line_num + 1
            try:
                values = next(reader)
            except StopIteration:
                break
            if not values:
                continue
            if len(values) != len(headers):
                raise csv.Error(f"row {line}: expected {len(headers)} columns; found {len(values)}")
            yield Ref(filename, line), dict(zip(headers, values))


def bank_row(ref, row):
    if row["Transaction Description"].strip() != "STRIPE PAYMENTS UK LTD" or not row["Credit Amount"]:
        return None
    credit = Decimal(row["Credit Amount"])
    if credit <= ZERO:
        return None
    day = datetime.strptime(row["Transaction Date"], "%d/%m/%Y").date()
    return Bank(f"lar-bank-{Path(ref.file).stem.replace('-', '')}-{ref.row:04}",
                ref, day, row["Transaction Description"], credit, tuple(row.values()))


def stripe_row(ref, row):
    when = row.get("automatic_payout_effective_at")
    return Item(row["balance_transaction_id"], ref, datetime.fromisoformat(row["created"]),
                datetime.fromisoformat(row["available_on"]), row["currency"].upper(),
                row["description"], row["reporting_category"], Decimal(row["gross"]),
                Decimal(row["fee"]), Decimal(row["net"]), row.get("automatic_payout_id", ""),
                datetime.fromisoformat(when) if when else None)


def load(root):
    ledger = Ledger()
    banks = []
    payouts = defaultdict(list)
    for period in ("worked-examples", "clients"):
        base = root / period / "larkhall"
        for folder, prefix, encoding in (
            ("bank", "", "cp1252"), ("stripe", "payout_reconciliation_", "utf-8"),
            ("stripe", "balance_change_from_activity_", "utf-8"),
        ):
            files = sorted((base / folder).glob(f"{prefix}*.csv"))
            if not files:
                ledger.errors.append(f"No {prefix or 'bank '}CSV files under {period}/larkhall/{folder}.")
            for path in files:
                filename = path.relative_to(root).as_posix()
                ledger.sources[filename] = encoding
                try:
                    for ref, row in read_rows(root, path, encoding):
                        try:
                            if folder == "bank":
                                bank = bank_row(ref, row)
                                if bank:
                                    banks.append(bank)
                            else:
                                item = stripe_row(ref, row)
                                if prefix == "payout_reconciliation_":
                                    if not item.payout or not item.effective:
                                        raise ValueError("missing payout ID or effective date")
                                    payouts[item.payout].append(item)
                                else:
                                    ledger.activity[item.id].append(item)
                        except (KeyError, ValueError, ArithmeticError, TypeError, AttributeError) as exc:
                            ledger.errors.append(f"{ref.file}, row {ref.row}: {exc}")
                except (OSError, UnicodeError, csv.Error) as exc:
                    ledger.errors.append(f"{filename} ({encoding}): {exc}")

    by_date = defaultdict(list)
    for payout_id, items in payouts.items():
        for day in sorted({i.effective.date() for i in items}):
            by_date[day].append(payout_id)
    payout_counts = Counter(i.id for items in payouts.values() for i in items)
    fingerprints = Counter(b.fingerprint for b in banks)
    bank_uses = Counter(p for b in banks for p in by_date[b.day])
    ledger.pending = sorted(
        (i for ident, items in ledger.activity.items() if ident not in payout_counts for i in items),
        key=lambda i: (i.available, i.ref.file, i.ref.row),
    )
    ledger.orphans = {p: items for p, items in payouts.items() if not bank_uses[p]}
    for bank in banks:
        candidates = by_date[bank.day]
        exact = [
            p for p in candidates if all(i.currency == "GBP" for i in payouts[p])
            and sum((i.net for i in payouts[p]), ZERO) == bank.credit
        ]
        selected = exact[0] if len(exact) == 1 else candidates[0] if len(candidates) == 1 else None
        review = Review(bank, [(p, payouts[p]) for p in candidates], payouts[selected] if selected else [])
        ledger.reviews[bank.id] = review
        if fingerprints[bank.fingerprint] > 1:
            review.issues.append("Duplicate bank row. Do not count it twice.")
        if ledger.errors:
            review.issues.append("Some input could not be read; check the input warnings before signing off.")
        if not selected:
            review.issues.append(
                "Multiple Stripe payouts on the bank date; no unique GBP amount match."
                if candidates else "No Stripe payout found on the bank date. Check the payout export and date window."
            )
            continue
        if bank_uses[selected] > 1:
            review.issues.append("More than one bank credit could use this payout. Confirm the assignment.")
        if review.currency != "GBP":
            review.issues.append("Stripe currency is not exclusively GBP; no conversion or difference calculated.")
        elif review.difference != ZERO:
            review.issues.append("The bank credit does not equal the sum of the Stripe net rows.")
        if any(i.effective.date() != bank.day or i.created.date() < bank.day - timedelta(days=7)
               or i.created.date() >= bank.day or i.available.date() > bank.day for i in review.items):
            review.issues.append("A Stripe date is outside the expected Friday–Thursday activity or payout window (UTC).")
        if any(payout_counts[i.id] > 1 or len(ledger.activity[i.id]) > 1 for i in review.items):
            review.issues.append("Duplicate Stripe balance transaction ID. Raw rows are shown without deduplication.")
        if any(i.net != i.gross - i.fee for i in review.items):
            review.issues.append("A Stripe row does not satisfy net = gross − fee.")
        if any(i.category not in {"charge", "refund", "dispute"} for i in review.items):
            review.issues.append("A Stripe row has an unexpected reporting category.")
        if any(i.evidence_values not in [a.evidence_values for a in ledger.activity[i.id]]
               for i in review.items):
            review.issues.append("Some payout rows are missing from or disagree with the Stripe activity export.")
    return ledger
