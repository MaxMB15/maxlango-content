#!/usr/bin/env python3
"""Tests for scripts/lexicon.py and the committed lexicons/.

The lexicons are written from a Wiktionary extract that CI doesn't have, so
these tests check the committed files: their shape against each language's
profile, and every pack noun and verb against them. A pack and a lexicon that
disagree mean one of them is wrong, unless the difference is a standard
variant listed in KNOWN below.

    python3 -m unittest discover -s scripts -p 'test_lexicon.py'
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import lexicon  # noqa: E402

ROOT = HERE.parent
PERSONS = ("1s", "2s", "3s", "1p", "2p", "3p")
DEFINITE_ROW = {"sv"}  # noun rows carry a definite singular as a third field

# Where a pack and its lexicon may differ, and why. Each one is a choice
# between standard forms, or a word the lexicon can't have.
KNOWN = {
    ("it", "sedersi"): "siederò and sederò are both standard; Wiktionary lists siederò first",
    ("it", "correre"): "essere with a goal, avere without; Wiktionary lists essere first",
    ("it", "riflettere"): "riflesso (light) or riflettuto (thought), by sense",
    ("nl", "keuze"): "keuzes and keuzen are both standard",
    ("nl", "zoon"): "zonen and zoons are both standard",
    ("nl", "buurman"): "buren and buurmannen are both standard",
    ("nl", "lunch"): "lunches and lunchen are both standard",
    ("sv", "val"): "en val (whale) and ett val (election) are two words",
    ("sv", "ekonomi"): "Wiktionary gives no plural",
    ("sv", "klä på sig"): "Wiktionary has no entry for the particle verb",
    ("sv", "måste"): "no infinitive, so no table to give",
    ("sv", "gökotta"): "Wiktionary has no entry",
    # Top 1000 words: the frequent sense of a word with two genders, or a
    # word Wiktionary's extract lacks.
    ("fr", "mort"): "la mort (death) and le mort (dead man) are two words",
    ("fr", "tour"): "le tour (turn, trip) and la tour (tower) are two words",
    ("fr", "poste"): "le poste (job, set) and la poste (post office) are two words",
    ("it", "gente"): "Wiktionary has no entry",
    ("it", "milione"): "Wiktionary has no entry",
    ("it", "Natale"): "Wiktionary has only lowercase natale (birthday)",
    ("sv", "gång"): "gånger (times) and gångar (passages) are two words",
    ("sv", "plan"): "en plan (plan) and ett plan (level, plane) are two words",
    ("sv", "poäng"): "en poäng takes poängen; Wiktionary gives poänget for both genders",
    ("sv", "öl"): "Wiktionary gives no definite form",
    ("sv", "chans"): "Wiktionary has no entry",
}
# A pack picks ska or kommer att verb by verb; the lexicon gives every verb
# kommer att, which fits any verb.
SKIPPED_TENSES = {"sv": {"futurum"}}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def profile(code: str) -> dict:
    return load(ROOT / "languages" / code / "profile.json")


def profile_genders(code: str) -> set[str]:
    return {c["appliesTo"]["gender"] for c in profile(code)["concepts"] if c["kind"] == "noun-class"}


def profile_tenses(code: str) -> list[str]:
    tenses = [c for c in profile(code)["concepts"] if c["kind"] == "tense"]
    return [c["id"] for c in sorted(tenses, key=lambda c: c.get("order", 0))]


def pack_items(code: str):
    for path in sorted((ROOT / "packs" / code).glob("*.json")):
        for item in load(path)["items"]:
            if item.get("kind") in ("noun", "verb"):
                yield item


def differences(code: str, lex: dict, item: dict) -> list[str]:
    """How `item` and the lexicon disagree; empty when they agree."""
    word, extras = item["primary_form"], item.get("extras", {})
    if item["kind"] == "noun":
        rows = lex["nouns"].get(word)
        if not rows:
            return ["absent"]
        genders = [r[0] for r in rows]
        wanted = (extras.get("gender") or extras.get("article") or "").split("/")
        if any(g not in genders for g in wanted):
            return [f"gender {wanted} not in {genders}"]
        out = [] if genders[0] == wanted[0] else [f"gender {wanted[0]} is not first in {genders}"]
        row = rows[genders.index(wanted[0])]
        if extras.get("plural") and row[1] != extras["plural"]:
            out.append(f"plural {extras['plural']} vs {row[1]}")
        if extras.get("definite") and row[2:3] != [extras["definite"]]:
            out.append(f"definite {extras['definite']} vs {row[2:3]}")
        return out
    got = lex["verbs"].get(word)
    if not got:
        return ["absent"]
    lex_extras, table = got
    out = []
    conj = item.get("conjugations", {})
    for tense, forms in zip(lex["tenses"], table):
        if tense in SKIPPED_TENSES.get(code, ()) or tense not in conj:
            continue
        for person, form in zip(PERSONS, forms):
            if conj[tense].get(person) != form:
                out.append(f"{tense}.{person} {conj[tense].get(person)!r} vs {form!r}")
    for key in ("auxiliary", "participle", "agreement", "past", "separable", "supine", "group", "reflexive", "particle"):
        if key in extras and extras[key] != lex_extras.get(key):
            out.append(f"{key} {extras[key]!r} vs {lex_extras.get(key)!r}")
    return out


class CommittedLexiconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        catalog = load(ROOT / "catalog.json")
        cls.codes = list(dict.fromkeys(p["language"] for p in catalog["packs"]))
        cls.entries = {e["language"]: e for e in catalog.get("lexicons", [])}
        cls.lexicons = {code: load(lexicon.lexicon_path(code)) for code in cls.codes}

    def test_every_language_with_packs_has_a_lexicon_in_the_catalog(self):
        self.assertEqual(list(self.entries), self.codes)
        for code, entry in self.entries.items():
            self.assertEqual(entry["url"], f"lexicons/{code}.json")

    def test_each_lexicon_fits_its_language_profile(self):
        for code, lex in self.lexicons.items():
            with self.subTest(language=code):
                self.assertEqual((lex["format"], lex["language"]), (lexicon.FORMAT, code))
                self.assertEqual(lex["tenses"], profile_tenses(code))
                genders = profile_genders(code)
                width = 3 if code in DEFINITE_ROW else 2
                for word, rows in lex["nouns"].items():
                    self.assertTrue(rows, word)
                    self.assertTrue(all(len(r) == width and r[0] in genders for r in rows), (word, rows))
                    self.assertEqual(len({r[0] for r in rows}), len(rows), (word, rows))
                auxiliaries = set(profile(code)["auxiliaries"])
                for word, (extras, table) in lex["verbs"].items():
                    self.assertIn(extras["auxiliary"], auxiliaries, word)
                    self.assertEqual(len(table), len(lex["tenses"]), word)
                    self.assertTrue(all(len(row) == 6 and all(row) for row in table), word)

    def test_pack_nouns_and_verbs_agree_with_the_lexicon(self):
        for code, lex in self.lexicons.items():
            for item in pack_items(code):
                if (code, item["primary_form"]) in KNOWN:
                    continue
                with self.subTest(language=code, word=item["primary_form"]):
                    self.assertEqual(differences(code, lex, item), [])

    def test_every_known_difference_is_still_one(self):
        # A fixed pack or a new extract can settle a difference; then it
        # comes off the list, so the list never hides a new one.
        seen = set()
        for code, lex in self.lexicons.items():
            for item in pack_items(code):
                key = (code, item["primary_form"])
                if key in KNOWN and differences(code, lex, item):
                    seen.add(key)
        self.assertEqual(sorted(set(KNOWN) - seen), [])


class MarkingTests(unittest.TestCase):
    def test_a_region_outside_the_flag_country_marks_a_sense(self):
        self.assertTrue(lexicon.is_marked({"masculine", "Belgium"}))
        self.assertTrue(lexicon.is_marked({"masculine", "Mexico"}))

    def test_the_flag_country_or_no_region_leaves_it_standard(self):
        self.assertFalse(lexicon.is_marked({"neuter"}))
        self.assertFalse(lexicon.is_marked({"neuter", "Netherlands", "Belgium"}))

    def test_an_old_sense_is_marked(self):
        self.assertTrue(lexicon.is_marked({"archaic"}))


class DutchAuxiliaryTests(unittest.TestCase):
    @staticmethod
    def entry(**args: str) -> dict:
        return {"inflection_templates": [{"name": "nl-conj-st", "args": args}]}

    def test_the_template_names_zijn(self):
        self.assertEqual(lexicon.nl_aux("komen", self.entry(aux="zijn")), "zijn")

    def test_an_unaccusative_verb_takes_zijn(self):
        self.assertEqual(lexicon.nl_aux("vallen", self.entry(trans="unacc")), "zijn")

    def test_a_verb_the_template_misses_takes_zijn_from_the_list(self):
        self.assertEqual(lexicon.nl_aux("ophouden", self.entry()), "zijn")

    def test_any_other_verb_takes_hebben(self):
        self.assertEqual(lexicon.nl_aux("wassen", self.entry(trans="erg")), "hebben")


class NounMergeTests(unittest.TestCase):
    """Entries of the same word merge into one row per gender."""

    def build(self, lang: str, *nouns: dict) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            dump = Path(tmp) / "dump.jsonl"
            dump.write_text("\n".join(json.dumps(n) for n in nouns), encoding="utf-8")
            built, _ = lexicon.build(lang, dump, "2026-10-30")
        return built["nouns"]

    @staticmethod
    def noun(lang: str, word: str, g: str, tag: str, forms: list[tuple[str, str]]) -> dict:
        return {
            "word": word,
            "pos": "noun",
            "lang_code": lang,
            "head_templates": [{"name": "head", "args": {"1": lang, "2": "nouns", "g": g}, "expansion": f"{word} {g}"}],
            "senses": [{"tags": [tag], "glosses": ["x"]}],
            "forms": [{"form": f, "tags": t.split(",")} for f, t in forms],
        }

    def test_a_second_entry_of_a_gender_fills_what_the_first_left_blank(self):
        care = self.noun("sv", "vara", "c", "common-gender", [])
        ware = self.noun(
            "sv", "vara", "c", "common-gender",
            [("varor", "indefinite,nominative,plural"), ("varan", "definite,nominative,singular")],
        )  # fmt: skip
        self.assertEqual(self.build("sv", care, ware)["vara"], [["en", "varor", "varan"]])

    def test_swedish_genders_keep_their_own_plurals(self):
        being = self.noun("sv", "vara", "n", "neuter", [("varat", "definite,nominative,singular")])
        ware = self.noun(
            "sv", "vara", "c", "common-gender",
            [("varor", "indefinite,nominative,plural"), ("varan", "definite,nominative,singular")],
        )  # fmt: skip
        self.assertEqual(self.build("sv", being, ware)["vara"], [["ett", "", "varat"], ["en", "varor", "varan"]])

    def test_a_gender_with_no_plural_borrows_the_other_genders(self):
        masc = self.noun("fr", "œuvre", "m", "masculine", [])
        fem = self.noun("fr", "œuvre", "f", "feminine", [("œuvres", "plural")])
        self.assertEqual(self.build("fr", masc, fem)["œuvre"], [["m", "œuvres"], ["f", "œuvres"]])


if __name__ == "__main__":
    unittest.main()
