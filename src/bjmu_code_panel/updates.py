"""Bounded snapshot history. Keep fingerprints only, never a second copy of task data."""

import hashlib
import json
import threading
from collections import OrderedDict

COLLECTIONS = {
    "tasks": "id",
    "projects": "id",
    "reports": "id",
    "resources": "host",
    "assets": "id",
    "documents": "id",
}


def fingerprint(record):
    data = json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    return hashlib.blake2s(data, digest_size=16).hexdigest()


class Versions:
    def __init__(self, limit=64):
        self.limit = limit
        self.history = OrderedDict()
        self.lock = threading.Lock()

    def response(self, view, doc, since):
        # Dict insertion order is significant. Reordering a list can change the page
        # even when none of the individual records changed.
        fields, rows = {}, {}
        for name, value in doc.items():
            key = COLLECTIONS.get(name)
            if key:
                rows[name] = {item[key]: fingerprint(item) for item in value}
                if len(rows[name]) != len(value):
                    # Ambiguous IDs cannot be patched safely.
                    return {"snapshot": doc, "revision": ""}
            elif name != "now":
                fields[name] = fingerprint(value)
        revision = fingerprint((view, fields, rows))
        with self.lock:
            previous = self.history.get((view, since))
            self.history[view, revision] = fields, rows
            self.history.move_to_end((view, revision))
            if len(self.history) > self.limit:
                self.history.popitem(last=False)
        if not previous:
            # Initial load, missed history or a restart all resynchronize in one request.
            return {"snapshot": doc, "revision": revision}
        old_fields, old_rows = previous
        changed = {"now": doc["now"]}
        for name, stamp in fields.items():
            if old_fields.get(name) != stamp:
                changed[name] = doc[name]
        changes = {}
        for name, stamps in rows.items():
            old = old_rows.get(name, {})
            reordered = list(old) != list(stamps)
            if not reordered and old == stamps:
                continue
            patch = {}
            if reordered:
                patch["order"] = list(stamps)
            key = COLLECTIONS[name]
            patch["items"] = [item for item in doc[name] if stamps[item[key]] != old.get(item[key])]
            changes[name] = patch
        return dict(base=since, revision=revision, fields=changed, changes=changes)
