import json
from dataclasses import asdict, dataclass
from threading import Lock


@dataclass(frozen=True)
class Decision:
    status: str = ""
    note: str = ""


class ReviewStore:
    def __init__(self, path):
        self.path = path
        self.lock = Lock()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw = {}
        self.decisions = {key: Decision(**value) for key, value in raw.items()}

    def snapshot(self):
        with self.lock:
            return self.decisions.copy()

    def save(self, bank_id, status, note):
        if status not in {"approved", "flagged"}:
            raise ValueError("Choose Approve or Flag for review.")
        note = note.strip()
        if status == "flagged" and not note:
            raise ValueError("Add a note explaining what needs review.")
        if len(note) > 1000:
            raise ValueError("Keep the note to 1,000 characters or fewer.")
        with self.lock:
            updated = {**self.decisions, bank_id: Decision(status, note)}
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({key: asdict(value) for key, value in updated.items()}, indent=2) + "\n",
                encoding="utf-8",
            )
            temporary.replace(self.path)
            self.decisions = updated
