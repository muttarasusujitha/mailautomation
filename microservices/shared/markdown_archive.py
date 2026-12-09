"""Stable identity for one revision of a saved draft and its context note."""
import hashlib
import json


def markdown_revision(pair):
    encoded = json.dumps(pair, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
