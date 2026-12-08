"""The 1000 most frequent words of a language, as one opt-in pack.

A learner downloads it from the Library instead of, or beside, the course
packs; the app never installs it on its own (catalog_meta.json marks it
optional). The words come from scripts/top1000/<lang>.txt, ranked by
wordfreq (https://github.com/rspeer/wordfreq, data CC BY-SA 4.0) and folded
into dictionary forms with the language's lexicon, then checked by hand.

Each line of a list is one Word, most frequent first:

    form | kind | gloss [| key=value ...]

kind is noun, verb, adjective, phrase, conjunction or connective. A Word a
Base Pack already has (same kind and form) is copied from it, gloss and
example and all: the app keeps one entry for a word every pack shares, and
two glosses for it would ask the learner to pick one. The list's gloss is
for the Words built here:

- noun: gender, plural and (sv) definite form from the lexicon; the article
  from the language's rules. `g=` picks a gender the lexicon lists, `pl=`
  and `def=` give a form it lacks (`pl=-` for none), `art=` sets the article
  (es `art=el` for a feminine noun with a stressed a-, fr `art=le` for an h
  aspiré noun).
- verb: the lexicon's tables and auxiliary, so the infinitive must be in it.
- adjective: every form in the profile's order, comma-separated
  (`bueno, buena, buenos, buenas`; nl `groot, grote`; sv `stor, stort, stora`).
- phrase: any other word (pronoun, preposition, adverb, number, ...).
- conjunction, connective: `role=` (a conn-/conj- concept) and `ex=` with
  the word once, plus `ex_en=`.

Any kind takes `note=`, `tag=` (extra tags, comma-separated), `id=`, and
`ex=` with `ex_en=` for an example sentence.

    python3 scripts/top1000.py es      # check one list and summarise it
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from common import PERSONS, pack, slug  # noqa: E402

SOURCE_DIR = HERE / "top1000"
VERSION = 1
UNIT_SIZE = 10
KINDS = ("noun", "verb", "adjective", "phrase", "conjunction", "connective")

NAMES = {
    "es": "Español · Las 1000 palabras más frecuentes",
    "fr": "Français · Les 1000 mots les plus fréquents",
    "nl": "Nederlands · De 1000 meest gebruikte woorden",
    "it": "Italiano · Le 1000 parole più comuni",
    "sv": "Svenska · De 1000 vanligaste orden",
}
# A Unit is named for the ranks it covers: "Palabras 1–10".
UNIT_WORD = {"es": "Palabras", "fr": "Mots", "nl": "Woorden", "it": "Parole", "sv": "Ord"}
GENDER_TAG = {
    "es": {"m": "masculino", "f": "femenino"},
    "fr": {"m": "masculin", "f": "féminin"},
    "it": {"m": "maschile", "f": "femminile"},
}
ADJECTIVE_TAG = {
    "es": "adjetivos",
    "fr": "adjectifs",
    "nl": "bijvoeglijke-naamwoorden",
    "it": "aggettivi",
    "sv": "adjektiv",
}
FR_VOWEL_START = tuple("aeiouyéèêâîôûœh")
FR_ASPIRE = "*"
ES_EL_FEMININE = {"agua", "hambre", "aula", "alma", "área", "águila", "hacha", "arma", "ala", "habla"}


class ListError(ValueError):
    pass


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def profile(code: str) -> dict:
    return load(ROOT / "languages" / code / "profile.json")


def lexicon(code: str) -> dict:
    return load(ROOT / "lexicons" / f"{code}.json")


def parse_line(line: str, lineno: int) -> dict:
    fields = [f.strip() for f in line.split("|")]
    if len(fields) < 3 or not all(fields[:3]):
        raise ListError(f"line {lineno}: needs form | kind | gloss")
    form, kind, gloss = fields[:3]
    if kind not in KINDS:
        raise ListError(f"line {lineno}: unknown kind {kind!r}")
    opts = {}
    for f in fields[3:]:
        if not f:
            continue
        key, sep, value = f.partition("=")
        if not sep:
            raise ListError(f"line {lineno}: {f!r} is not key=value")
        opts[key.strip()] = value.strip()
    return {"form": form, "kind": kind, "gloss": gloss, "opts": opts, "line": lineno}


def read_list(code: str, path: Path | None = None) -> list[dict]:
    path = path or SOURCE_DIR / f"{code}.txt"
    out = []
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if line and not line.startswith("#"):
            out.append(parse_line(line, n))
    return out


def base_index(code: str, base_packs: list[dict]) -> dict[tuple[str, str], dict]:
    """The first Base Pack Word of each (kind, form), with its example."""
    from build import apply_examples, examples_for

    index: dict[tuple[str, str], dict] = {}
    for p in base_packs:
        p = {"id": p["id"], "items": copy.deepcopy(p["items"])}
        apply_examples(p, examples_for(p["id"]))
        for it in p["items"]:
            if it["kind"] != "misc":
                index.setdefault((it["kind"], it["primary_form"]), it)
    return index


def noun(code: str, entry: dict, lex: dict) -> dict:
    form, opts = entry["form"], entry["opts"]
    aspire = form.startswith(FR_ASPIRE)
    form = form.lstrip(FR_ASPIRE)
    rows = lex["nouns"].get(form)
    if not rows and "g" not in opts:
        raise ListError(f"line {entry['line']}: noun {form!r} is not in the lexicon; give g=")
    rows = rows or []
    genders = [r[0] for r in rows]
    gender = opts.get("g") or genders[0]
    row = rows[genders.index(gender)] if gender in genders else [gender, "", ""]
    plural = opts.get("pl", row[1])
    extras: dict = {}
    if code in ("nl", "sv"):
        extras["article"] = opts.get("art", gender)
        if code == "sv":
            definite = opts.get("def") or (row[2] if len(row) > 2 else "")
            if not definite:
                raise ListError(f"line {entry['line']}: {form!r} has no definite form; give def=")
            extras["definite"] = definite
        tags = [gender]
    else:
        if code == "es":
            article = "el" if gender == "m" or form in ES_EL_FEMININE else "la"
        elif code == "fr":
            if aspire or not form.startswith(FR_VOWEL_START):
                article = "le" if gender == "m" else "la"
            else:
                article = "l'"
        else:
            from it_common import article_for

            article = article_for(form, gender)
        extras = {"gender": gender, "article": opts.get("art", article)}
        tags = [GENDER_TAG[code][gender]]
    if plural and plural != "-":
        extras["plural"] = plural
    return {"kind": "noun", "id": slug(form), "primary_form": form, "extras": extras, "tags": tags}


def verb(code: str, entry: dict, lex: dict, prof: dict) -> dict:
    form = entry["form"]
    got = lex["verbs"].get(form)
    if not got:
        raise ListError(f"line {entry['line']}: verb {form!r} is in neither a Base Pack nor the lexicon")
    extras, table = got
    conj = {t: dict(zip(PERSONS, row)) for t, row in zip(lex["tenses"], table)}
    first = min((c for c in prof["concepts"] if c["kind"] == "tense"), key=lambda c: c.get("order", 0))
    return {
        "kind": "verb",
        "id": slug(form),
        "primary_form": form,
        "extras": copy.deepcopy(extras),
        "tags": [first["id"]],
        "conjugations": conj,
    }


def adjective(code: str, entry: dict, prof: dict) -> dict:
    keys = [f["key"] for f in prof["adjectiveForms"]]
    forms = [f.strip() for f in entry["form"].split(",")]
    if len(forms) != len(keys) or not all(forms):
        raise ListError(f"line {entry['line']}: adjective needs {len(keys)} forms ({', '.join(keys)})")
    return {
        "kind": "adjective",
        "id": slug(forms[0]),
        "primary_form": forms[0],
        "extras": {"forms": dict(zip(keys, forms))},
        "tags": [ADJECTIVE_TAG[code]],
    }


def linker(entry: dict) -> dict:
    opts = entry["opts"]
    if not opts.get("role") or not opts.get("ex"):
        raise ListError(f"line {entry['line']}: a new {entry['kind']} needs role= and ex=")
    return {
        "kind": entry["kind"],
        "id": slug(entry["form"]),
        "primary_form": entry["form"],
        "extras": {"role": opts["role"]},
        "tags": [],
    }


def word(code: str, entry: dict, base: dict, lex: dict, prof: dict) -> dict:
    kind, opts = entry["kind"], entry["opts"]
    form = entry["form"].lstrip(FR_ASPIRE) if kind == "noun" else entry["form"]
    primary = form.split(",")[0].strip() if kind == "adjective" else form
    found = base.get((kind, primary))
    if found:
        item = copy.deepcopy(found)
        item["id"] = slug(primary)
        if kind == "adjective" and "," in form:
            given = [f.strip() for f in form.split(",")]
            if given != list(item["extras"]["forms"].values()):
                raise ListError(f"line {entry['line']}: forms {given} differ from the Base Pack's")
    elif kind == "noun":
        item = noun(code, entry, lex)
    elif kind == "verb":
        item = verb(code, entry, lex, prof)
    elif kind == "adjective":
        item = adjective(code, entry, prof)
    elif kind in ("conjunction", "connective"):
        item = linker(entry)
    else:
        item = {"kind": "phrase", "id": slug(form), "primary_form": form, "tags": []}
    if not found:
        item["gloss"] = entry["gloss"]
    extras = item.setdefault("extras", {})
    if opts.get("note"):
        extras["note"] = opts["note"]
    if opts.get("ex"):
        extras["example"] = opts["ex"]
        extras.pop("example_alternatives", None)
        if opts.get("ex_en"):
            extras["example_en"] = opts["ex_en"]
        else:
            extras.pop("example_en", None)
    if not extras:
        del item["extras"]
    if opts.get("tag"):
        item["tags"] = item.get("tags", []) + [t.strip() for t in opts["tag"].split(",") if t.strip()]
    if opts.get("id"):
        item["id"] = opts["id"]
    # Key order as the Base Packs write it.
    order = ("kind", "id", "primary_form", "gloss", "extras", "tags", "conjugations")
    return {k: item[k] for k in order if k in item} | {k: v for k, v in item.items() if k not in order}


def units(code: str, items: list[dict]) -> list[dict]:
    """Units of ten in rank order, named for the ranks they cover."""
    out = []
    for start in range(0, len(items), UNIT_SIZE):
        chunk = items[start : start + UNIT_SIZE]
        title = f"{UNIT_WORD[code]} {start + 1}–{start + len(chunk)}"
        out.append({"title": title, "word_ids": [it["id"] for it in chunk]})
    return out


def build_pack(code: str, base_packs: list[dict], entries: list[dict] | None = None) -> dict:
    """The language's Top 1000 pack, built from its list and Base Packs."""
    entries = read_list(code) if entries is None else entries
    if len(entries) % UNIT_SIZE:
        raise ListError(f"{code}: {len(entries)} words, which doesn't split into Units of {UNIT_SIZE}")
    base = base_index(code, base_packs)
    lex, prof = lexicon(code), profile(code)
    items = [word(code, e, base, lex, prof) for e in entries]
    seen: dict[tuple[str, str], int] = {}
    for e, it in zip(entries, items):
        key = (it["kind"], it["primary_form"])
        if key in seen:
            raise ListError(f"line {e['line']}: {key} repeats line {seen[key]}")
        seen[key] = e["line"]
    out = pack(f"{code}-top1000-v1", VERSION, code, NAMES[code], items)
    out["units"] = units(code, out["items"])
    return out


def extend(packs: list[dict], code: str) -> None:
    """Append the language's Top 1000 pack to `packs`, its Base Packs, once
    the language has a list."""
    if (SOURCE_DIR / f"{code}.txt").exists():
        packs.append(build_pack(code, packs))


def main(argv: list[str]) -> int:
    import importlib

    code = argv[0]
    try:
        module = importlib.import_module(code)
    except ListError as e:
        print(f"ERROR {e}")
        return 1
    base_packs = [p for p in module.PACKS if not p["id"].endswith("-top1000-v1")]
    built = next(p for p in module.PACKS if p["id"].endswith("-top1000-v1"))
    base = base_index(code, base_packs)
    kinds: dict[str, int] = {}
    copied = 0
    for it in built["items"]:
        kinds[it["kind"]] = kinds.get(it["kind"], 0) + 1
        copied += (it["kind"], it["primary_form"]) in base
    print(f"{built['id']}: {len(built['items'])} words, {copied} from Base Packs, {kinds}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
