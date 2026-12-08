"""catalog.json: the index an app reads to find, install and update packs.

The catalog lists every pack in curriculum order. Each entry carries the
pack's version, so an app compares it with the version it has installed and
downloads the pack only when the number went up. sha256 and size let the app
verify the download before it touches its database.

    {
      "format": 1,
      "name": "MaxLango",
      "packs": [
        {"id": "nl-core-v1", "language": "nl", "name": "...", "version": 7,
         "url": "packs/nl/nl-core-v1.json", "sha256": "...", "size": 26034,
         "items": 120, "requires": 1, "author": "...", "license": "CC-BY-SA-4.0",
         "level": "A1", "description": "..."}
      ]
    }

`url` is relative to the catalog's own URL, so a mirror of this folder works
anywhere. `format` versions the catalog's own shape and `requires` the pack
format an app has to understand: an app skips a pack whose `requires` is
newer than it knows.

`lexicons` lists one dictionary per language (see lexicon.py): the gender
and plural of its nouns and the tables of its verbs, for a word a learner
adds that no pack has. An app downloads a language's lexicon when it
installs the language and again when the sha256 changes. Its `requires` is
the lexicon's own `format`, which an app skips if it is newer than it knows.

    "lexicons": [
      {"language": "nl", "url": "lexicons/nl.json", "sha256": "...",
       "size": 4546281, "requires": 1, "nouns": 41000, "verbs": 6300,
       "source": "Wiktionary, via kaikki.org (2026-10-30)",
       "license": "CC-BY-SA-4.0"}
    ]

The lexicons are not build output. lexicon.py writes them from a Wiktionary
extract, and the catalog lists the files committed under the repository's
lexicons/, whichever folder the packs are built into.

`level` is the CEFR level in the pack's name, as in "Nederlands · Basis (A1)",
and is left out for a pack without one. `description` is one or two sentences
from catalog_meta.json for the app's pack card. `optional: true`, also from
catalog_meta.json, marks a pack the app offers in the Library but doesn't
install with the language (the Top 1000 packs). None of them is in the pack
file, so an app that predates them reads the same packs.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

CATALOG_FORMAT = 1
# The pack format these packs are written in. Bump it, for every pack that
# uses the new shape, when a change would break an app that doesn't know it.
PACK_FORMAT = 1
CATALOG_NAME = "MaxLango"
# The lexicon formats an app of this repo's era reads (see lexicon.py).
LEXICON_FORMAT = 1
REPO = Path(__file__).resolve().parent.parent
META_PATH = Path(__file__).parent / "catalog_meta.json"
LEVEL = re.compile(r"\((A1|A2|B1|B2|C1|C2)\)\s*$")


def catalog_meta() -> dict[str, dict]:
    """Per-pack card text the pack files don't carry, keyed by pack id."""
    return json.loads(META_PATH.read_text()) if META_PATH.exists() else {}


def pack_path(code: str, pack_id: str) -> str:
    """Where a pack lives, relative to the repository root."""
    return f"packs/{code}/{pack_id}.json"


def entry_for(root: Path, pack: dict, meta: dict | None = None) -> dict:
    """The catalog entry for `pack`, read from its file under `root`."""
    rel = pack_path(pack["language"], pack["id"])
    raw = (root / rel).read_bytes()
    entry = {
        "id": pack["id"],
        "language": pack["language"],
        "name": pack["name"],
        "version": pack["version"],
        "url": rel,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "size": len(raw),
        "items": len(pack["items"]),
        "requires": PACK_FORMAT,
    }
    for key in ("author", "license"):
        if pack.get(key):
            entry[key] = pack[key]
    level = LEVEL.search(pack["name"])
    if level:
        entry["level"] = level.group(1)
    description = (meta or {}).get("description")
    if description:
        entry["description"] = description
    if (meta or {}).get("optional") is True:
        entry["optional"] = True
    return entry


def lexicon_path(code: str) -> str:
    """Where a language's lexicon lives, relative to the repository root."""
    return f"lexicons/{code}.json"


def lexicon_entry(root: Path, code: str) -> dict | None:
    """The catalog entry for `code`'s lexicon under `root`, or None if it has none."""
    rel = lexicon_path(code)
    path = root / rel
    if not path.exists():
        return None
    raw = path.read_bytes()
    lexicon = json.loads(raw)
    return {
        "language": code,
        "url": rel,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "size": len(raw),
        "requires": lexicon["format"],
        "nouns": len(lexicon["nouns"]),
        "verbs": len(lexicon["verbs"]),
        "source": lexicon["source"],
        "license": lexicon["license"],
    }


def build_catalog(root: Path, packs: list[dict], lexicon_root: Path = REPO) -> dict:
    """The catalog for `packs`, in the order given, from their files under
    `root`, and the lexicon under `lexicon_root` of each of their languages."""
    meta = catalog_meta()
    codes = list(dict.fromkeys(p["language"] for p in packs))
    lexicons = [e for e in (lexicon_entry(lexicon_root, c) for c in codes) if e]
    return {
        "format": CATALOG_FORMAT,
        "name": CATALOG_NAME,
        "packs": [entry_for(root, p, meta.get(p["id"])) for p in packs],
        "lexicons": lexicons,
    }
