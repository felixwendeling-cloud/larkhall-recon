import re
from dataclasses import dataclass
from datetime import date, datetime
from email import policy
from email.parser import BytesParser

from reconcile import Ref


CHAT = re.compile(r"^\[(\d{2}/\d{2}/\d{4}), (\d{2}:\d{2}:\d{2})\] ([^:]+): (.*)$")
TRANSCRIPT = re.compile(r"(\d{4}-\d{2}-\d{2})-\d{2}-\d{2}-\d{2}")
IDENTIFIER = re.compile(r"\b(?:po_[A-Za-z0-9_]+|txn_[A-Za-z0-9_]+|lar-bank-[\d-]+)\b")


@dataclass(frozen=True)
class Message:
    id: str
    ref: Ref
    day: date
    channel: str
    title: str
    text: str

    @property
    def identifiers(self):
        return set(IDENTIFIER.findall(self.title + "\n" + self.text))

    @property
    def scope(self):
        text = self.text.casefold()
        if "steamline" in text or "supply from january" in self.title.casefold():
            return "Wholesale enquiry; not a Stripe settlement record."
        if "cash" in text and "float" in text:
            return "Market-stall cash float; outside Stripe payout review."
        if "£" in text or "-photo-" in text:
            return "Expense follow-up; no Stripe payout or bank deposit identified."
        return "No Stripe payout or bank deposit identified."


def load_incoming(root):
    messages, errors = [], []
    folder = root / "this-week" / "larkhall"
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        filename = path.relative_to(root).as_posix()
        try:
            if path.suffix == ".eml":
                raw = path.read_bytes()
                message = BytesParser(policy=policy.default).parsebytes(raw)
                body = message.get_body(preferencelist=("plain",))
                subject_line = next((i for i, line in enumerate(raw.splitlines(), 1)
                                     if line.lower().startswith(b"subject:")), 1)
                messages.append(Message(
                    str(message["Message-ID"] or filename), Ref(filename, subject_line),
                    message["Date"].datetime.date(), "Email", str(message["Subject"] or path.name),
                    body.get_content() if body else "",
                ))
            elif path.name == "_chat.txt":
                for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
                    match = CHAT.match(line)
                    if not match:
                        continue
                    day, time, author, body = match.groups()
                    when = datetime.strptime(day, "%d/%m/%Y").date()
                    if when >= date(2026, 12, 1):
                        messages.append(Message(
                            f"{filename}#{line_no}", Ref(filename, line_no), when,
                            "WhatsApp", f"{author} · {time}", body,
                        ))
            elif path.suffix == ".txt" and "transcripts" in path.parts:
                match = TRANSCRIPT.search(path.name)
                if not match:
                    raise ValueError("missing transcript date in filename")
                messages.append(Message(
                    path.stem, Ref(filename, 1), date.fromisoformat(match.group(1)),
                    "Transcript", path.stem, path.read_text(encoding="utf-8-sig"),
                ))
        except (OSError, ValueError, TypeError, AttributeError, LookupError) as exc:
            errors.append(f"{filename}: {exc}")
    return sorted(messages, key=lambda message: (message.day, message.ref.file, message.ref.row)), errors


def review_ids(review):
    return {review.bank.id} | {ident for ident, _ in review.candidates} | {
        item.id for _, items in review.candidates for item in items
    }


def related_messages(messages, identifiers):
    return [message for message in messages if message.identifiers & identifiers]
