#!/usr/bin/env python3
"""lexicons/<lang>.json: the gender, plural and verb table of every noun and
verb in a language, for the words a learner adds that no pack has.

An app downloads a language's lexicon once, when the language is installed,
and again only when the catalog lists a new sha256. It looks a new word up
there before it asks a model.

    python3 scripts/lexicon.py fr --dump PATH --date 2026-10-30

PATH is the language's Wiktionary extract from kaikki.org, plain or gzipped:
https://kaikki.org/dictionary/French/kaikki.org-dictionary-French.jsonl, and
the same for Spanish, Italian, Dutch and Swedish. `--date` is the date of
that extract, written into the file as its source. The build reads only
nouns and verbs, and never runs in CI: CI checks the committed files.

Nouns: each gender the word's entries give, the main entry first, with its
plural (and, for Swedish, its definite singular). A word with two genders
(le livre, la livre) lists both.

Verbs: the full table in the profile's tenses, written by the generator the
packs use (fr_conj, es_conj, ...) from the simple-tense forms Wiktionary
lists, and then checked back against them. A verb is left out when a person
is missing, when a form the generator derives differs from Wiktionary, or
when the generator rejects it. Regional and old forms (vos, Flemish, archaic)
never count: each language is its flag country's standard. A verb Wiktionary
marks reflexive also gets its reflexive form (se lever, levantarse, alzarsi,
zich voelen, oroa sig), conjugated the way a pack conjugates one.

The file holds one word per line, so a rebuild's diff shows what changed:

    {"format": 1, "language": "fr", "source": "...", "license": "CC-BY-SA-4.0",
     "tenses": ["présent", ...],
     "nouns": {"livre": [["m", "livres"], ["f", "livres"]], ...},
     "verbs": {"aller": [{"auxiliary": "être", ...}, [["vais", ...], ...]], ...}}

A verb's table lists six forms (1s 2s 3s 1p 2p 3p) per tense, in `tenses`
order. Its extras are the ones a pack verb carries. Wiktionary text is
CC BY-SA, and so is this file.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Callable, Iterable, Iterator

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import es_conj  # noqa: E402
import fr_conj  # noqa: E402
import it_conj  # noqa: E402
import nl_conj  # noqa: E402
import sv_conj  # noqa: E402

FORMAT = 1
LICENSE = "CC-BY-SA-4.0"
LANGS = ("fr", "es", "it", "nl", "sv")
TENSES = {
    "fr": fr_conj.TENSES,
    "es": es_conj.TENSES,
    "it": it_conj.TENSES,
    "nl": nl_conj.TENSES,
    # The profile teaches the preteritum before the perfekt. The generator
    # keeps its own order, which the packs' bytes follow; tables are read by
    # tense name, so the two orders needn't match.
    "sv": ["presens", "preteritum", "perfekt", "futurum"],
}
PERSONS = ("1s", "2s", "3s", "1p", "2p", "3p")
PERSON_TAGS = {
    "1s": {"first-person", "singular"},
    "2s": {"second-person", "singular"},
    "3s": {"third-person", "singular"},
    "1p": {"first-person", "plural"},
    "2p": {"second-person", "plural"},
    "3p": {"third-person", "plural"},
}

# The flag countries. Any other capitalised tag names a region (Flanders,
# Latin-America, Quebec) whose forms are not the standard a pack teaches.
FLAG = frozenset({"France", "Spain", "Italy", "Netherlands", "Sweden"})

# A verb form carrying one of these is not the everyday standard, or not the
# simple-tense form a slot wants. A tag the slot itself asks for passes.
OFF_VERB = frozenset(
    {
        "archaic", "obsolete", "dated", "rare", "poetic", "literary", "dialectal",
        "nonstandard", "colloquial", "slang", "regional", "misspelling", "alternative",
        "vos-form", "with-vos", "voseo", "combined-form", "majestic", "formal",
        "subordinate-clause", "imperfect-se", "multiword-construction", "historic",
        "imperative", "negative", "passive", "subjunctive", "perfect", "pluperfect",
        "anterior", "participle", "gerund", "infinitive", "auxiliary",
    }
)  # fmt: skip

# A noun's plural carrying one of these is a variant, not the plural.
OFF_NOUN = frozenset(
    {
        "archaic", "obsolete", "dated", "rare", "poetic", "literary", "dialectal",
        "nonstandard", "colloquial", "regional", "misspelling", "alternative",
        "diminutive", "augmentative", "pejorative", "endearing", "genitive",
        "proscribed", "uncommon",
    }
)  # fmt: skip

# A sense carrying one of these is not one a learner meets today.
MARKED = frozenset(
    {
        "archaic", "obsolete", "dated", "rare", "historical", "dialectal",
        "regional", "nonstandard", "misspelling", "proscribed", "uncommon",
    }
)  # fmt: skip

GENDERS = {
    "fr": {"masculine": "m", "feminine": "f"},
    "es": {"masculine": "m", "feminine": "f"},
    "it": {"masculine": "m", "feminine": "f"},
    "nl": {"masculine": "de", "feminine": "de", "common-gender": "de", "neuter": "het"},
    "sv": {"common-gender": "en", "masculine": "en", "feminine": "en", "neuter": "ett"},
}
HEAD_GENDER = {
    "m": ["masculine"],
    "f": ["feminine"],
    "n": ["neuter"],
    "c": ["common-gender"],
    "mf": ["masculine", "feminine"],
    "mfequiv": ["masculine", "feminine"],
    "mfbysense": ["masculine", "feminine"],
    "fm": ["feminine", "masculine"],
}


# ---------------------------------------------------------------------------
# Reading the dump


def entries(path: Path, lang: str) -> Iterator[dict]:
    """The language's noun and verb entries, in the dump's order."""
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("pos") not in ("noun", "verb"):
                continue
            if e.get("lang_code", lang) != lang:
                continue
            if isinstance(e.get("word"), str) and e["word"].strip():
                yield e


def tags_of(x: dict) -> set[str]:
    return set(x.get("tags") or ())


def categories(e: dict) -> set[str]:
    """Category names on the entry and its senses, as plain strings."""
    found = list(e.get("categories") or ())
    for s in e.get("senses") or ():
        found += s.get("categories") or ()
    return {c.get("name", "") if isinstance(c, dict) else str(c) for c in found}


def is_marked(tags: set[str]) -> bool:
    """A sense tagged old, rare or nonstandard, or used only outside the
    flag country (mano, "bro", in Mexico and Peru)."""
    regions = {t for t in tags if t[:1].isupper()}
    return bool(tags & MARKED) or bool(regions and not regions & FLAG)


def copied_tags(e: dict) -> set[str]:
    """Tags Wiktionary copies onto every sense from the headword: the words
    of a head qualifier (`m, (archaic) f` makes every sense look archaic),
    and a region every sense of a many-sense entry shares (boek, "book"
    and "omasum", both tagged Belgium for its Flemish diminutive)."""
    senses = e.get("senses") or []
    shared: set[str] = set()
    if len(senses) > 1:
        shared = set.intersection(*({t for t in tags_of(s) if t[:1].isupper()} for s in senses))
    return head_quals(e) | shared


def sense_marked(e: dict) -> Callable[[dict], bool]:
    """is_marked for the senses of `e`, less the tags copied onto them."""
    copied = copied_tags(e)
    return lambda s: is_marked(tags_of(s) - copied)


def head_items(e: dict) -> list[tuple[str, str]]:
    """(code, qualifier) for each gender item on the entry's head, in order:
    `m,f<q:Louisiana>` gives ("m", ""), ("f", "Louisiana")."""
    out: list[tuple[str, str]] = []
    for t in e.get("head_templates") or ():
        args = t.get("args") or {}
        keys = ("g", "g2", "g3", "g4") if t.get("name") == "head" else ("1", "g", "g2", "g3")
        for k in keys:
            for item in split_items(str(args.get(k) or "")):
                code, _, qual = item.partition("<")
                out.append((code.strip(), qual))
        if out:
            break
    return out


def split_items(value: str) -> list[str]:
    """Split a head argument on the commas that sit outside <...>."""
    items, depth, cur = [], 0, ""
    for ch in value:
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            items.append(cur)
            cur = ""
        else:
            cur += ch
    items.append(cur)
    return [i for i in (x.strip() for x in items) if i]


QUAL_KEYS = frozenset({"q", "qq", "l", "ll", "g", "t", "alt", "id", "lit", "pos"})


def qual_words(qual: str) -> set[str]:
    """The words of a head qualifier, as the tags Wiktionary turns them into."""
    words = set(re.findall(r"[A-Za-z][A-Za-z-]*", qual.replace(" ", "-")))
    words |= set(re.findall(r"[A-Za-z][A-Za-z-]*", qual))
    return {w for w in words if w not in QUAL_KEYS}


def head_quals(e: dict) -> set[str]:
    """Every word a head qualifier names. Wiktionary copies these onto each
    sense, so `m, (archaic) f` would make every sense look archaic."""
    out: set[str] = set()
    for _, qual in head_items(e):
        out |= qual_words(qual)
    return out


def lemma_senses(e: dict) -> list[dict]:
    """The senses that define the word itself, not another word's form."""
    out = []
    for s in e.get("senses") or ():
        t = tags_of(s)
        if ("form-of" in t or "alt-of" in t) and "diminutive" not in t:
            continue
        out.append(s)
    return out


def live(e: dict) -> bool:
    """True when the entry has a sense a learner meets today."""
    marked = sense_marked(e)
    return any(not marked(s) for s in lemma_senses(e))


# A form-of sense with one of these points at an inflection (chevaux,
# huset), not at a word of its own.
INFLECTION = frozenset(
    {
        "plural", "singular", "definite", "indefinite", "genitive", "dative",
        "accusative", "nominative", "vocative", "possessive", "oblique",
    }
)  # fmt: skip


def noun_senses(e: dict) -> list[dict]:
    """The senses of a noun a learner can add as a word: its own senses, an
    alternative spelling or clipping (petit-déjeuner, moto), and a gender
    counterpart (cousine, novia), but not an inflection of another noun."""
    marked = sense_marked(e)
    out = []
    for s in e.get("senses") or ():
        t = tags_of(s)
        if marked(s):
            continue
        if "form-of" in t and t & INFLECTION:
            continue
        out.append(s)
    return out


# ---------------------------------------------------------------------------
# Picking forms


def plain(form: str) -> str:
    return form


IT_ACCENTED = "àèéìíòóùú"
IT_PLAIN = str.maketrans(IT_ACCENTED, "aeeiioouu")
# Monosyllables Italian writes with an accent, to tell them from a homograph.
IT_KEEP = frozenset({"è", "dà", "può", "già", "più", "ciò", "giù", "né", "sé", "sì", "lì", "là", "tè", "dì", "piè"})


def it_plain(form: str) -> str:
    """Wiktionary marks Italian stress inside a word (vàdo, andrémo); written
    Italian marks only a stressed final vowel, and on a monosyllable only to
    tell it from a homograph (è, può). Keep just those."""
    out = []
    for tok in form.split(" "):
        if not tok or tok in IT_KEEP:
            out.append(tok)
            continue
        head, last = tok[:-1].translate(IT_PLAIN), tok[-1]
        if last in IT_ACCENTED:
            flat = last.translate(IT_PLAIN)
            if len(re.findall(r"[aeiou]+", head + flat)) < 2:
                last = flat
        out.append(head + last)
    return " ".join(out)


# Wiktionary sometimes lists a pronunciation among the forms (ɛm, pø).
IPA = re.compile("[ɛʁɔʃʒəɑɥŋɲʎɐɪʊʏæɒøːˈˌ\u0303]")


def variants(
    e: dict,
    required: set[str],
    *,
    norm: Callable[[str], str | None] = plain,
    off: frozenset[str] = OFF_VERB,
    rank: Callable[[str], int] | None = None,
) -> list[str]:
    """Every form of `e` whose tags hold all of `required` and nothing off
    standard, in the dump's order, through `norm` (None drops a form).
    `rank` reorders them, lowest first, keeping the dump's order on a tie."""
    out = []
    for f in e.get("forms") or ():
        tags = tags_of(f)
        if not required <= tags:
            continue
        extra = tags - required
        if extra & off:
            continue
        if any(t.startswith(("object-", "error-")) for t in extra):
            continue
        if any(t[:1].isupper() and t not in FLAG for t in extra):
            continue
        form = (f.get("form") or "").strip()
        if not form or form in ("-", "—", "–") or any(c in form for c in "+()/,;"):
            continue
        if IPA.search(form):
            continue
        got = norm(form)
        if got and got not in out:
            out.append(got)
    if rank:
        out.sort(key=rank)
    return out


def first(e: dict, required: set[str], **kw) -> str | None:
    got = variants(e, required, **kw)
    return got[0] if got else None


class Skip(Exception):
    """A verb the lexicon leaves out, with the reason the build counts."""


def six(e: dict, required: set[str], **kw) -> tuple[list[str], list[set[str]]]:
    """The first form per person, and every accepted form per person."""
    firsts, every = [], []
    for p in PERSONS:
        got = variants(e, required | PERSON_TAGS[p], **kw)
        if not got:
            raise Skip("missing")
        if any(" " in g for g in got[:1]):
            raise Skip("spaced")
        firsts.append(got[0])
        every.append(set(got))
    return firsts, every


def check(table: dict[str, dict[str, str]], tense: str, every: list[set[str]]) -> None:
    """Fail unless each derived form is one Wiktionary lists."""
    for p, accepted in zip(PERSONS, every):
        if table[tense][p] not in accepted:
            raise Skip("mismatch")


# ---------------------------------------------------------------------------
# Verbs, per language. Each returns {key: (extras, table)}; `refl_ok` says
# whether a reflexive form may be built, and `later` keeps what the reflexive
# forms other entries ask for need.


Built = dict[str, tuple[dict, dict[str, dict[str, str]]]]


def fr_elides(word: str, cats: set[str]) -> bool | None:
    """Whether me, te, se elide before `word`: True, False, or None when an
    h-word's h is in neither of Wiktionary's lists."""
    if word.startswith("h"):
        if any("mute h" in c for c in cats):
            return True
        if any("aspirated h" in c for c in cats):
            return False
        return None
    return word.startswith(fr_conj.VOWELS)


FR_PRONOUNS = ("me ", "m'", "te ", "t'", "se ", "s'", "nous ", "vous ")


def fr_bare(form: str) -> str | None:
    return None if form.startswith(FR_PRONOUNS) else form


def fr_unpronoun(form: str) -> str | None:
    for p in FR_PRONOUNS:
        if form.startswith(p):
            return form[len(p) :]
    return None


def fr_rank(word: str) -> Callable[[str], int]:
    """Orders two spellings Wiktionary lists for one slot, the one a French
    course teaches first: paie before paye, cueillerai before cueillirai,
    faillirai before faudrai, assieds before assois, and the traditional
    espérerai before the 1990 espèrerai."""

    def key(form: str) -> int:
        k = form.count("è")
        if word.endswith("ayer") and "ay" in form:
            k += 10
        if word.endswith("cueillir") and "cueillir" in form:
            k += 10
        if word == "faillir" and form.startswith("fau"):
            k += 10
        if word.endswith("asseoir") and re.search(r"ass(oi|oy)", form):
            k += 10
        return k

    return key


# Wiktionary gives these "avoir or être"; everyday French conjugates them
# with avoir (il a paru, elle a disparu).
FR_AVOIR = frozenset({"paraître", "paraitre", "disparaître", "disparaitre", "comparaître", "comparaitre", "reparaître", "reparaitre"})


def fr_verb(word: str, e: dict, cats: set[str]) -> tuple[Built, dict]:
    if " " in word or "'" in word:
        raise Skip("phrase")
    multi = [
        f.get("form", "")
        for f in e.get("forms") or ()
        if {"multiword-construction", "infinitive"} <= tags_of(f)
    ]
    auxes = list(dict.fromkeys(a for m in multi for a in re.findall(r"s'être|être|avoir", m)))
    templ = [t.get("args", {}).get("aux") for t in e.get("inflection_templates") or () if t.get("name", "").startswith("fr-conj")]
    only_pronominal = bool(auxes) and all(a == "s'être" for a in auxes)
    norm = fr_unpronoun if only_pronominal else fr_bare
    rank = fr_rank(word)

    pres, _ = six(e, {"indicative", "present"}, norm=norm, rank=rank)
    imparfait, imp_every = six(e, {"indicative", "imperfect"}, norm=norm, rank=rank)
    futur, fut_every = six(e, {"indicative", "future"}, norm=norm, rank=rank)
    _, cond_every = six(e, {"conditional"}, norm=norm, rank=rank)
    subj, _ = six(e, {"present", "subjunctive"}, norm=norm, rank=rank)
    pp = first(e, {"participle", "past"}, norm=lambda f: fr_unpronoun(f) or f)
    if not pp or " " in pp:
        raise Skip("participle")
    if not futur[0].endswith("ai") or not imparfait[0].endswith("ais"):
        raise Skip("stem")

    if only_pronominal:
        aux = "être"
    else:
        aux = "être" if templ and templ[0] in ("e", "être", "ae", "ea") and word not in FR_AVOIR else "avoir"
        if auxes and aux not in auxes:
            raise Skip("auxiliary")

    kw = dict(
        pp=pp,
        present=" ".join(pres),
        subj=" ".join(subj),
        fut=futur[0][: -len("ai")],
        imp=imparfait[0][: -len("ais")],
    )
    plain_table = fr_conj.conjugate(word, aux=aux, **kw)
    check(plain_table, "imparfait", imp_every)
    check(plain_table, "futur-simple", fut_every)
    check(plain_table, "conditionnel", cond_every)

    out: Built = {}
    elides = fr_elides(word, cats)
    refl_kw = {**kw, "aspirate": elides is False}
    if not only_pronominal:
        extras = {"auxiliary": aux, "participle": pp}
        if aux == "être":
            extras["agreement"] = fr_conj.agreement_alternatives(pp)
        out[word] = (extras, plain_table)
    wants_refl = only_pronominal or "s'être" in auxes or any(
        {"reflexive", "pronominal"} & tags_of(s) for s in lemma_senses(e)
    )
    if wants_refl and elides is not None:
        out.update(fr_reflexive(word, refl_kw, elides))
    return out, {"kw": refl_kw, "elides": elides}


def fr_reflexive(word: str, kw: dict, elides: bool | None) -> Built:
    if elides is None:
        return {}
    key = ("s'" if elides else "se ") + word
    table = fr_conj.conjugate(word, refl=True, **kw)
    extras = {"auxiliary": "être", "participle": kw["pp"], "agreement": fr_conj.agreement_alternatives(kw["pp"])}
    return {key: (extras, table)}


def es_verb(word: str, e: dict, cats: set[str]) -> tuple[Built, dict]:
    if " " in word or not word.endswith(("ar", "er", "ir", "ír")):
        raise Skip("phrase")
    pres, _ = six(e, {"indicative", "present"})
    pret, _ = six(e, {"indicative", "preterite"})
    imp, _ = six(e, {"indicative", "imperfect"})
    fut, fut_every = six(e, {"indicative", "future"})
    _, cond_every = six(e, {"conditional"})
    subj, _ = six(e, {"present", "subjunctive"})
    pp = first(e, {"participle", "past"})
    if not pp or " " in pp:
        raise Skip("participle")
    if not fut[0].endswith("é"):
        raise Skip("stem")
    kw = dict(
        pp=pp,
        present=" ".join(pres),
        pret=" ".join(pret),
        imp=" ".join(imp),
        subj=" ".join(subj),
        fut=fut[0][: -len("é")],
    )
    try:
        table = es_conj.conjugate(word, **kw)
    except ValueError as err:
        raise Skip("generator") from err
    check(table, "futuro", fut_every)
    check(table, "condicional", cond_every)
    return {word: ({"auxiliary": "haber", "participle": pp}, table)}, {"kw": kw}


def es_reflexive(word: str, kw: dict) -> Built:
    table = es_conj.conjugate(word, refl=True, **kw)
    return {word + "se": ({"auxiliary": "haber", "participle": kw["pp"]}, table)}


def it_verb(word: str, e: dict, cats: set[str]) -> tuple[Built, dict]:
    if " " in word or not word.endswith(("are", "ere", "ire", "rre")):
        raise Skip("phrase")
    pres, _ = six(e, {"indicative", "present"}, norm=it_plain)
    imperf, _ = six(e, {"indicative", "imperfect"}, norm=it_plain)
    fut, fut_every = six(e, {"indicative", "future"}, norm=it_plain)
    _, cond_every = six(e, {"conditional"}, norm=it_plain)
    subj, _ = six(e, {"present", "subjunctive"}, norm=it_plain)
    pp = first(e, {"participle", "past"}, norm=it_plain)
    if not pp or " " in pp:
        raise Skip("participle")
    aux = next(
        (it_plain(f.get("form", "")) for f in e.get("forms") or () if "auxiliary" in tags_of(f)),
        None,
    )
    if aux not in ("avere", "essere"):
        raise Skip("auxiliary")
    if not fut[0].endswith("ò"):
        raise Skip("stem")
    kw = dict(
        pp=pp,
        present=" ".join(pres),
        subj=" ".join(subj),
        imperfetto=" ".join(imperf),
        fut=fut[0][: -len("ò")],
    )
    try:
        table = it_conj.conjugate(word, aux=aux, **kw)
    except ValueError as err:
        raise Skip("generator") from err
    check(table, "futuro-semplice", fut_every)
    check(table, "condizionale", cond_every)
    extras = {"auxiliary": aux, "participle": pp}
    if aux == "essere":
        extras["agreement"] = it_conj.agreement_alternatives(pp)
    return {word: (extras, table)}, {"kw": kw}


def it_reflexive(key: str, base: str, kw: dict) -> Built:
    try:
        table = it_conj.conjugate(base, aux="essere", refl=True, **kw)
    except ValueError:
        return {}
    extras = {"auxiliary": "essere", "participle": kw["pp"], "agreement": it_conj.agreement_alternatives(kw["pp"])}
    return {key: (extras, table)}


# Wiktionary leaves the auxiliary off these, and their everyday,
# intransitive use takes zijn: we zijn verhuisd, het is ontstaan.
NL_ZIJN = frozenset(
    {
        "vertrekken", "verhuizen", "ontstaan", "ontwaken", "inslapen", "opgroeien",
        "verdrinken", "veranderen", "trouwen", "genezen", "bevriezen", "smelten",
        "instappen", "overstappen", "bezwijken", "gelukken", "opblijven", "ontslapen",
        "weglopen", "wegrijden", "stoppen", "ophouden", "bevallen", "afkoelen",
        "ontdooien", "opdrogen", "wegrennen", "wegglijden", "uitglijden", "afglijden",
        "afstappen", "afstijgen", "afspringen", "aanlopen", "binnenlopen",
        "binnenrennen", "binnenstappen", "binnenvallen", "neervallen", "opstappen",
        "opduiken", "opvliegen", "uitlopen", "terugrijden", "doorrijden", "doorfietsen",
        "voorbijlopen", "voorbijvliegen", "voorbijkruipen", "langslopen", "langsrijden",
        "meerijden", "meelopen",
    }
)  # fmt: skip


def nl_aux(word: str, e: dict) -> str:
    """zijn when the conjugation template says so (aux=zijn, or an
    unaccusative verb), or the verb is in NL_ZIJN; hebben otherwise."""
    for t in e.get("inflection_templates") or ():
        if t.get("name", "").startswith("nl-conj"):
            args = t.get("args") or {}
            if args.get("aux") == "zijn" or args.get("trans") == "unacc":
                return "zijn"
            break
    return "zijn" if word in NL_ZIJN else "hebben"


def nl_verb(word: str, e: dict, cats: set[str]) -> tuple[Built, dict]:
    if " " in word or not word.endswith("n"):
        raise Skip("phrase")

    def slot(required: set[str]) -> str:
        got = first(e, required)
        if not got:
            raise Skip("missing")
        return got

    firsts = variants(e, {"present", "first-person", "singular"})
    if not firsts:
        raise Skip("missing")
    head = firsts[0].split()
    for alt in firsts[1:]:
        # ik rijd, ik houd: the full stem before the spoken rij, hou.
        words = alt.split()
        if words[1:] == head[1:] and words[0] == head[0] + "d":
            head = words
    stem, tail = head[0], head[1:]
    prefix = "".join(tail) or None
    if prefix and not word.startswith(prefix):
        raise Skip("prefix")

    def finite(form: str) -> str:
        words = form.split()
        if words[1:] != tail:
            raise Skip("prefix")
        return words[0]

    pres = [stem] + [finite(slot({"present"} | PERSON_TAGS[p])) for p in ("2s", "3s")]
    plural = finite(slot({"present", "plural"}))
    pres += [plural] * 3
    sg = finite(slot({"past", "first-person", "singular"}))
    pl = finite(slot({"past", "plural"}))
    pp = slot({"participle", "past"})
    if " " in pp:
        raise Skip("participle")
    aux = nl_aux(word, e)
    kw = dict(aux=aux, present=" ".join(pres), past=f"{sg} {pl}", pp=pp, prefix=prefix)
    table = nl_conj.conjugate(word, stem, **kw)
    out: Built = {}
    if not only_reflexive(e):
        out[word] = (nl_extras(word, stem, kw, table), table)
    if any("reflexive" in tags_of(s) for s in lemma_senses(e)):
        out.update(nl_reflexive(word, stem, kw))
    return out, {"stem": stem, "kw": kw}


def only_reflexive(e: dict) -> bool:
    """True when every sense a learner meets is reflexive (zich vergissen)."""
    marked = sense_marked(e)
    senses = [s for s in lemma_senses(e) if not marked(s)]
    return bool(senses) and all("reflexive" in tags_of(s) for s in senses)


def nl_extras(word: str, stem: str, kw: dict, table: dict) -> dict:
    past = table["onvoltooid-verleden-tijd"]
    extras = {
        "auxiliary": kw["aux"],
        "participle": nl_conj.participle(word, stem, **kw),
        "past": past["1s"].split()[0] + " / " + past["1p"].split()[0],
    }
    if kw.get("prefix"):
        extras["separable"] = kw["prefix"]
    return extras


def nl_reflexive(word: str, stem: str, kw: dict) -> Built:
    table = nl_conj.conjugate(word, stem, refl=True, **kw)
    return {"zich " + word: (nl_extras(word, stem, kw, table), table)}


def sv_group(word: str, parts: tuple[str, str, str]) -> str:
    """The regular group whose rule gives these parts, or 4."""
    for group in ("1", "2a", "2b", "3"):
        try:
            if sv_conj.principal_parts(word, group) == parts:
                return group
        except (AssertionError, ValueError, IndexError):
            continue
    return "4"


# The future a lexicon verb gets. A pack picks ska for a plan and kommer att
# for a prediction, verb by verb; kommer att is right for every verb.
SV_FUT = "kommer att"


def sv_deponent_group(pret: str) -> str:
    """The group of an s-verb (hoppas, minnas), read off its preterite."""
    if pret.endswith("ades"):
        return "1"
    if pret.endswith("ddes"):
        return "3"
    if pret.endswith("des"):
        return "2a"
    if pret.endswith("tes"):
        return "2b"
    return "4"


def sv_verb(word: str, e: dict, cats: set[str]) -> tuple[Built, dict]:
    head, *rest = word.split()
    if len(rest) > 2 or not all(w.isalpha() for w in rest):
        raise Skip("phrase")
    if any("no-infinitive" in tags_of(s) for s in e.get("senses") or ()):
        raise Skip("defective")
    tail = " " + " ".join(rest) if rest else ""

    def part(*required: set[str]) -> list[str]:
        for req in required:
            got = [g[: -len(tail)] if tail and g.endswith(tail) else g for g in variants(e, req)]
            got = [g for g in got if " " not in g]
            if got:
                return got
        raise Skip("missing")

    pres = part({"present"})[0]
    prets = part({"preterite"}, {"indicative", "past"})
    # sade or sa, lade or la: the short form is the one people say.
    pret = min((p for p in prets if prets[0].startswith(p)), key=len)
    sup = part({"supine"})[0]
    parts = (pres, pret, sup)
    deponent = head.endswith("s") and pres.endswith("s")
    group = sv_deponent_group(pret) if deponent else sv_group(head, parts)
    table = sv_conj.conjugate(word, group=group, pres=pres, pret=pret, sup=sup, fut=SV_FUT)
    extras: dict = {"auxiliary": "ha", "supine": sup, "past": pret, "group": group}
    particles = [w for w in rest if w != "sig"]
    if particles:
        extras["particle"] = " ".join(particles)
    if "sig" in rest:
        extras["reflexive"] = True
    out: Built = {}
    if not only_reflexive(e) or rest:
        out[word] = (extras, table)
    if not rest and any("reflexive" in tags_of(s) for s in lemma_senses(e)):
        out.update(sv_reflexive(word, parts, group))
    return out, {"parts": parts, "group": group}


def sv_reflexive(word: str, parts: tuple[str, str, str], group: str) -> Built:
    pres, pret, sup = parts
    form = f"{word} sig"
    table = sv_conj.conjugate(form, group=group, pres=pres, pret=pret, sup=sup, fut=SV_FUT)
    extras = {"auxiliary": "ha", "supine": sup, "past": pret, "group": group, "reflexive": True}
    return {form: (extras, table)}


VERB = {"fr": fr_verb, "es": es_verb, "it": it_verb, "nl": nl_verb, "sv": sv_verb}


def reflexive_base(lang: str, word: str) -> list[str]:
    """The plain infinitives a reflexive headword (se lever, levantarse,
    alzarsi, zich voelen, oroa sig) can be the reflexive of."""
    if lang == "fr":
        for p in ("se ", "s'"):
            if word.startswith(p) and " " not in word[len(p) :]:
                return [word[len(p) :]]
    if lang == "es" and word.endswith("se") and " " not in word:
        return [word[:-2]]
    if lang == "it" and word.endswith("si") and " " not in word:
        return [word[:-2] + "e", word[:-2] + "re"]
    if lang == "nl" and word.startswith("zich ") and word.count(" ") == 1:
        return [word[len("zich ") :]]
    if lang == "sv" and word.endswith(" sig") and word.count(" ") == 1:
        return [word[: -len(" sig")]]
    return []


def reflexive_of(lang: str, key: str, base: str, info: dict) -> Built:
    if lang == "fr":
        built = fr_reflexive(base, info["kw"], info["elides"])
        return built if key in built else {}
    if lang == "es":
        return es_reflexive(base, info["kw"])
    if lang == "it":
        return it_reflexive(key, base, info["kw"])
    if lang == "nl":
        return nl_reflexive(base, info["stem"], info["kw"])
    return sv_reflexive(base, info["parts"], info["group"])


# ---------------------------------------------------------------------------
# Nouns


def head_genders(e: dict) -> list[str]:
    """The genders the headword gives, in its order (Wiktionary sorts a
    sense's tags, so only the head says which comes first). An item with a
    qualifier (`m, (Louisiana) f`) drops out unless every item has one."""
    items = []
    for code, qual in head_items(e):
        names = HEAD_GENDER.get(re.sub(r"-[ps]$", "", code))
        if names:
            items.append((names, bool(qual_words(qual))))
    plain_items = [names for names, qualified in items if not qualified]
    chosen = plain_items or [names for names, _ in items]
    return list(dict.fromkeys(n for names in chosen for n in names))


def noun_rows(e: dict, lang: str) -> list[list[str]]:
    """[gender, plural(, definite)] for each gender the entry gives."""
    senses = noun_senses(e)
    if not senses:
        return []
    if all("plural-only" in tags_of(s) for s in senses):
        # gens, vacances: no singular, so no singular article to give.
        return []

    def codes_of(names: list[str]) -> list[str]:
        return list(dict.fromkeys(GENDERS[lang][n] for n in names if n in GENDERS[lang]))

    head = codes_of(head_genders(e))
    tagged = codes_of([t for s in senses for t in s.get("tags") or ()])
    codes = [c for c in head if c in tagged] or head or tagged
    if not codes:
        return []
    norm = it_plain if lang == "it" else plain
    if lang == "sv":
        plural = first(e, {"indefinite", "nominative", "plural"}, off=OFF_NOUN) or ""
        definite = first(e, {"definite", "nominative", "singular"}, off=OFF_NOUN) or ""
        return [[c, plural, definite] for c in codes]
    found = variants(e, {"plural"}, norm=norm, off=OFF_NOUN)
    exact = [f["form"] for f in e.get("forms") or () if tags_of(f) == {"plural"} and norm(f.get("form", "")) in found]
    plural = norm(exact[0]) if exact else (found[0] if found else "")
    if not plural and lang == "it":
        plural = it_head_plural(e) or ""
    if not plural and invariable(e, lang):
        plural = e["word"].strip()
    return [[c, plural] for c in codes]


def it_head_plural(e: dict) -> str | None:
    """The first plural an Italian headword spells out (braccia<g:f>,bracci)."""
    for t in e.get("head_templates") or ():
        if t.get("name") != "it-noun":
            continue
        for item in split_items(str((t.get("args") or {}).get("2") or "")):
            word = item.split("<")[0].strip()
            if re.fullmatch(r"[a-zàèéìíòóùú]+", word):
                return it_plain(word)
    return None


def invariable(e: dict, lang: str) -> bool:
    """True when the plural is the singular: the headword says so (héros,
    città, crisis), or it is an Italian noun ending in a consonant, which
    Italian never inflects (il bar, i bar; lo sport, gli sport)."""
    word = e["word"].strip()
    if lang == "it" and re.fullmatch(r"[a-z]*[b-df-hj-np-tv-z]", word):
        return True
    return any(
        re.search(r"\binvariable\b|\bplural same as singular\b", t.get("expansion") or "")
        for t in e.get("head_templates") or ()
    )


# ---------------------------------------------------------------------------
# Build


def build(lang: str, dump: Path, date: str) -> tuple[dict, Counter]:
    stats: Counter = Counter()
    noun_entries: dict[str, list[list[list[str]]]] = {}
    verbs: Built = {}
    infos: dict[str, dict] = {}
    reflexive_keys: list[str] = []

    for e in entries(dump, lang):
        word = e["word"].strip()
        if e["pos"] == "noun":
            rows = noun_rows(e, lang)
            if rows:
                noun_entries.setdefault(word, []).append(rows)
            continue
        if reflexive_base(lang, word):
            reflexive_keys.append(word)
        if word in infos or not e.get("forms") or not live(e):
            continue
        stats["verb entries"] += 1
        try:
            built, info = VERB[lang](word, e, categories(e))
        except Skip as why:
            stats[f"skipped: {why.args[0]}"] += 1
            continue
        infos[word] = info
        for key, value in built.items():
            verbs.setdefault(key, value)

    for key in reflexive_keys:
        if key in verbs:
            continue
        for base in reflexive_base(lang, key):
            if base in infos:
                verbs.update(reflexive_of(lang, key, base, infos[base]))
                break

    nouns: dict[str, list[list[str]]] = {}
    for word, groups in noun_entries.items():
        rows: list[list[str]] = []
        for group in groups:
            for row in group:
                same = next((r for r in rows if r[0] == row[0]), None)
                if same is None:
                    rows.append(row)
                else:  # a second entry of the same gender fills what the first left blank
                    same[:] = [a or b for a, b in zip(same, row)]
        # A gender's entry with no plural of its own (le œuvre) shares the
        # plural another entry spells out (œuvres). Not in Swedish, where the
        # plural follows the gender's declension (ett vara has none, en vara
        # has varor).
        if lang != "sv":
            spelled = next((r[1] for r in rows if r[1]), "")
            for r in rows:
                r[1] = r[1] or spelled
        nouns[word] = rows

    stats["nouns"] = len(nouns)
    stats["verbs"] = len(verbs)
    lexicon = {
        "format": FORMAT,
        "language": lang,
        "source": f"Wiktionary, via kaikki.org ({date})",
        "license": LICENSE,
        "tenses": list(TENSES[lang]),
        "nouns": nouns,
        "verbs": {k: [extras, [list(table[t].values()) for t in TENSES[lang]]] for k, (extras, table) in verbs.items()},
    }
    return lexicon, stats


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def render(lexicon: dict) -> str:
    """One word per line, keys sorted, so a rebuild diffs line by line."""
    lines = ["{"]
    for key in ("format", "language", "source", "license", "tenses"):
        lines.append(f"{dumps(key)}:{dumps(lexicon[key])},")
    for section in ("nouns", "verbs"):
        words = sorted(lexicon[section])
        lines.append(f"{dumps(section)}:{{")
        for i, w in enumerate(words):
            comma = "," if i < len(words) - 1 else ""
            lines.append(f"{dumps(w)}:{dumps(lexicon[section][w])}{comma}")
        lines.append("}," if section == "nouns" else "}")
    lines.append("}")
    return "\n".join(lines) + "\n"


def lexicon_path(lang: str) -> Path:
    return ROOT / "lexicons" / f"{lang}.json"


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("lang", choices=LANGS)
    ap.add_argument("--dump", required=True, type=Path, help="kaikki.org extract, .jsonl or .jsonl.gz")
    ap.add_argument("--date", required=True, help="the extract's date, YYYY-MM-DD")
    ap.add_argument("--out", type=Path, help="where to write (default lexicons/<lang>.json)")
    args = ap.parse_args(list(argv) if argv is not None else None)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.date):
        ap.error("--date takes YYYY-MM-DD")
    lexicon, stats = build(args.lang, args.dump, args.date)
    out = args.out or lexicon_path(args.lang)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(lexicon), encoding="utf-8")
    for key, n in sorted(stats.items()):
        print(f"{args.lang} {key}: {n}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
