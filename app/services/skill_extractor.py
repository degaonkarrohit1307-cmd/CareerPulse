"""Dictionary-driven skill extraction.

This is NOT a trained model. It is a curated dictionary (skill_dictionary.json) plus careful
text matching:

* whole-word matching (so "Java" never matches inside "JavaScript", "SQL" not inside "MySQL")
* aliases/synonyms ("sklearn" -> Scikit-learn, "Amazon Web Services" -> AWS)
* spaces and hyphens are interchangeable ("scikit learn" == "scikit-learn")
* an optional trailing "s" ("LLMs", "REST APIs")
* case-sensitive aliases for short, ambiguous words (RAG, ML, R, Excel)
* each skill is reported once per posting, however often it is mentioned

Context rules (simple, rule-based, and therefore imperfect):

* negation: "no Java", "without Docker", "does not use JavaScript", "(not X)", "X is not required"
  -> the skill is dropped (and reported as negated). "no/without/neither/nor" cover a comma-separated
  list; verb negations ("not", "don't") stop at the next comma, "but" or sentence end.
* optional: skills after "nice to have", "preferred", "bonus", "optional"... (same sentence or under
  such a heading), or followed by "is a plus" / "(optional)" are kept but flagged as optional.
* skills listed explicitly in the required_skills column are always required.

It only knows skills that are in the dictionary or listed in the required_skills column.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DEFAULT_DICTIONARY_PATH = Path(__file__).with_name("skill_dictionary.json")
OTHER_CATEGORY = "Other"

_SEPARATORS = re.compile(r"[\s\-]+")
# A match may not touch a letter, '_', '+', '#' or '&' on either side (blocks "R&D", "C++11" tails...).
_LEFT = r"(?<![A-Za-z0-9_+#&])"
_RIGHT = r"(?![A-Za-z_+#&])"
_LISTED_SPLIT = re.compile(r"[,;|\n\u2022]+")


def _norm_key(text: str) -> str:
    return _SEPARATORS.sub(" ", text.strip().lower())


def _squash(text: str) -> str:
    return _SEPARATORS.sub(" ", text.strip())


@dataclass(frozen=True)
class ExtractedSkill:
    name: str
    category: str
    source: str  # "description" | "listed" | "both"
    matched_text: str
    is_optional: bool = False


@dataclass(frozen=True)
class ExtractionResult:
    skills: list
    negated: list  # canonical names mentioned only in a negated context


_NEG_LIST = re.compile(r"\b(?:no|without|neither|nor|zero)\b", re.I)
_NEG_VERB = re.compile(r"\b(?:not|never|cannot|can't|don't|doesn't|isn't|aren't|won't|do not|does not)\b(?!\s+(?:only|just|merely))", re.I)
_NEG_CUT = re.compile(r"\b(?:but|however|although|though|while|whereas|instead|except)\b|[;:()]\s*$", re.I)
_NEG_AFTER = re.compile(r"^\W{0,3}(?:is|are|will be|would be|be)?\s*(?:not|n't)\s+(?:be\s+)?(?:required|needed|necessary|mandatory|expected|essential)", re.I)
_OPT_PRE = re.compile(r"\b(?:nice[- ]to[- ]have|good[- ]to[- ]have|bonus|preferred|preferably|optional(?:ly)?|desirable|a plus|plus points?|ideally|advantageous|an advantage|extra credit)\b", re.I)
_OPT_AFTER = re.compile(r"^\W{0,3}(?:is|are|would be|will be)?\s*(?:a |an |highly |also )?(?:plus|bonus|advantage|advantageous|desirable|preferred|optional|nice[- ]to[- ]have|good[- ]to[- ]have)\b", re.I)
_HEADER = re.compile(r"^[\s\-*\u2022]*([^:\n.!?;]{2,45}):(.*)$")
_SENT_ONLY = re.compile(r"[.!?;](?=\s|$)")
_SENTENCE_END = re.compile(r"[.!?;](?=\s|$)|:\s")


def load_entries(*paths: str | Path | None) -> list[dict]:
    """Load and merge dictionary files. Later files may add aliases to, or add, skills."""
    merged: dict[str, dict] = {}
    for path in (DEFAULT_DICTIONARY_PATH, *paths):
        if not path:
            continue
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        for entry in data.get("skills", []):
            name = entry["name"].strip()
            slot = merged.setdefault(
                name, {"name": name, "category": entry.get("category", OTHER_CATEGORY),
                       "aliases": [], "case_sensitive_aliases": []}
            )
            slot["category"] = entry.get("category", slot["category"])
            if "match_name" in entry:
                slot["match_name"] = entry["match_name"]
            for key in ("aliases", "case_sensitive_aliases"):
                for alias in entry.get(key, []):
                    if alias not in slot[key]:
                        slot[key].append(alias)
    return list(merged.values())


class SkillExtractor:
    def __init__(self, entries: list[dict]):
        self.categories: dict[str, str] = {}
        self._ci: dict[str, str] = {}      # normalised alias -> canonical name
        self._cs: dict[str, str] = {}      # exact alias -> canonical name
        self._listed: dict[str, str] = {}  # lowercase lookup for the explicit skills column
        for entry in entries:
            name = entry["name"]
            self.categories[name] = entry.get("category", OTHER_CATEGORY)
            # The skill's own name is matched case-insensitively too, unless it is ambiguous as a
            # plain word (Go, R, RAG, Excel): those opt out via "match_name": false or by being
            # declared as case-sensitive aliases.
            name_is_safe = entry.get("match_name", True) and name not in entry.get("case_sensitive_aliases", [])
            for alias in [name, *entry.get("aliases", [])]:
                if alias != name or name_is_safe:
                    self._ci[_norm_key(alias)] = name
                self._listed[_norm_key(alias)] = name
            for alias in entry.get("case_sensitive_aliases", []):
                self._cs[_squash(alias)] = name
                self._listed[_norm_key(alias)] = name
        self._pattern_ci = self._compile(self._ci.keys(), flags=re.IGNORECASE, plural=True)
        self._pattern_cs = self._compile(self._cs.keys(), flags=0, plural=False)

    @staticmethod
    def _compile(aliases, flags: int, plural: bool):
        if not aliases:
            return None
        parts = []
        for alias in sorted(aliases, key=len, reverse=True):  # longest first: "sql server" before "sql"
            body = r"[\s\-]+".join(re.escape(token) for token in alias.split(" "))
            if plural and len(alias) >= 4 and alias[-1].isalpha():
                body += "s?"
            parts.append(body)
        return re.compile(_LEFT + "(?:" + "|".join(parts) + ")" + _RIGHT, flags)

    # ---- public API -------------------------------------------------------------------------

    @property
    def skill_names(self) -> list[str]:
        return sorted(self.categories)

    def lookup(self, token: str) -> str | None:
        """Canonical skill name for an exact (case/spacing-insensitive) alias, else None."""
        key = _norm_key(token)
        if key in self._listed:
            return self._listed[key]
        if key.endswith("s") and key[:-1] in self._listed:
            return self._listed[key[:-1]]
        return None

    def _hits(self, text: str) -> list[tuple[int, int, str, str]]:
        hits: list[tuple[int, int, str, str]] = []
        if self._pattern_ci:
            for m in self._pattern_ci.finditer(text):
                key = _norm_key(m.group(0))
                name = self._ci.get(key) or (self._ci.get(key[:-1]) if key.endswith("s") else None)
                if name:
                    hits.append((m.start(), m.end(), name, m.group(0)))
        if self._pattern_cs:
            for m in self._pattern_cs.finditer(text):
                name = self._cs.get(_squash(m.group(0)))
                if name:
                    hits.append((m.start(), m.end(), name, m.group(0)))
        return sorted(hits)

    @staticmethod
    def _line_modes(text: str) -> list[tuple[int, int, str]]:
        """(start, end, 'required'|'optional') per line, following 'Nice to have:'-style headings."""
        modes, mode, pos = [], "required", 0
        for line in text.split("\n"):
            stripped = line.strip()
            if not stripped:
                mode = "required"
            else:
                head = _HEADER.match(line)
                if head:
                    mode = "optional" if _OPT_PRE.search(head.group(1)) else "required"
            modes.append((pos, pos + len(line), mode))
            pos += len(line) + 1
        return modes

    def _classify(self, text: str, start: int, end: int, line_mode: str, line_start: int) -> str:
        """'required' | 'optional' | 'negated' for one matched mention."""
        before_all = text[line_start:start]
        cuts = list(_SENTENCE_END.finditer(before_all))
        clause_start = cuts[-1].end() if cuts else 0
        before = before_all[clause_start:]
        sentence_cuts = list(_SENT_ONLY.finditer(before_all))
        sentence_before = before_all[sentence_cuts[-1].end():] if sentence_cuts else before_all  # keeps "Nice to have:" cue
        line_end = text.find("\n", end)
        after_all = text[end: line_end if line_end != -1 else len(text)]
        after = _SENTENCE_END.split(after_all, maxsplit=1)[0]

        window = " ".join(before.split()[-8:]).rsplit(")", 1)[-1]
        for cut in _NEG_CUT.finditer(window):
            window = window[cut.end():] if cut.group(0)[0].isalpha() else window
        last_cut = max((m.end() for m in re.finditer(r"\b(?:but|however|although|though|while|whereas|instead|except)\b", window, re.I)), default=0)
        window = window[last_cut:]
        if _NEG_LIST.search(window):
            return "negated"
        verb_window = window.rsplit(",", 1)[-1]
        if _NEG_VERB.search(verb_window):
            return "negated"
        if _NEG_AFTER.match(after):
            return "negated"
        if line_mode == "optional" or _OPT_PRE.search(sentence_before) or _OPT_AFTER.match(after) \
                or re.match(r"^\s*[\(\[]\s*(?:optional|preferred|plus|bonus|nice to have)", after, re.I):
            return "optional"
        return "required"

    def from_text(self, text: str | None) -> dict[str, tuple[str, str]]:
        """Find skills in free text. Returns {skill: (first matched phrase, status)}.

        status is 'required', 'optional' or 'negated'; one entry per skill (the strongest mention wins:
        required > optional > negated).
        """
        found: dict[str, tuple[str, str]] = {}
        if not text:
            return found
        rank = {"required": 0, "optional": 1, "negated": 2}
        modes = self._line_modes(text)
        for start, end, name, matched in self._hits(text):
            line_start, _, mode = next(m for m in modes if m[0] <= start <= m[1])
            status = self._classify(text, start, end, mode, line_start)
            current = found.get(name)
            if current is None or rank[status] < rank[current[1]]:
                found[name] = (matched.strip()[:80], status)
        return found

    def from_listed(self, raw: str | None) -> dict[str, tuple[str, str]]:
        """Normalise an explicit skills column. Returns {name: (category, original token)}.

        Unknown tokens are kept (category 'Other') because the posting author listed them explicitly.
        """
        found: dict[str, tuple[str, str]] = {}
        if not raw:
            return found
        for token in _LISTED_SPLIT.split(raw):
            token = token.strip(" \t.-•*")
            if not token:
                continue
            name = self.lookup(token)
            if name:
                found.setdefault(name, (self.categories[name], token[:80]))
                continue
            cleaned = self.clean_unknown(token)
            if cleaned:
                found.setdefault(cleaned, (OTHER_CATEGORY, token[:80]))
        return found

    @staticmethod
    def clean_unknown(token: str) -> str | None:
        token = _squash(token)
        if not token or len(token) > 40 or len(token.split(" ")) > 4 or not re.search(r"[A-Za-z]", token):
            return None
        return token if any(c.isupper() for c in token) else token[0].upper() + token[1:]

    def analyse(self, text: str | None, listed: str | None = None) -> ExtractionResult:
        """Combine description matches and explicitly listed skills; drop negated, flag optional."""
        from_text = self.from_text(text)
        from_listed = self.from_listed(listed)
        results: list[ExtractedSkill] = []
        for name in dict.fromkeys([*from_listed, *[n for n, (_, st) in from_text.items() if st != "negated"]]):
            text_hit = from_text.get(name)
            in_text = text_hit is not None and text_hit[1] != "negated"
            in_list = name in from_listed
            source = "both" if in_text and in_list else ("listed" if in_list else "description")
            matched = text_hit[0] if in_text else from_listed[name][1]
            category = self.categories.get(name) or from_listed[name][0]
            optional = (not in_list) and text_hit[1] == "optional"
            results.append(ExtractedSkill(name, category, source, matched, optional))
        negated = [n for n, (_, st) in from_text.items() if st == "negated" and n not in from_listed]
        return ExtractionResult(results, negated)

    def extract(self, text: str | None, listed: str | None = None) -> list[ExtractedSkill]:
        return self.analyse(text, listed).skills


def validate_entries(entries: list[dict]) -> list[str]:
    """Return human-readable problems: an alias claimed by two skills, or a blank name."""
    owners: dict[str, str] = {}
    problems = []
    for entry in entries:
        if not entry.get("name", "").strip():
            problems.append("entry without a name")
            continue
        aliases = [entry["name"]] if entry.get("match_name", True) else []
        for alias in aliases + entry.get("aliases", []):
            key = _norm_key(alias)
            if key in owners and owners[key] != entry["name"]:
                problems.append(f"alias {alias!r} is used by both {owners[key]!r} and {entry['name']!r}")
            owners[key] = entry["name"]
    return problems


@lru_cache(maxsize=4)
def _build(extra_path: str | None) -> SkillExtractor:
    return SkillExtractor(load_entries(extra_path))


def get_extractor(extra_path: str | None = None) -> SkillExtractor:
    """Cached extractor. The cache key is the optional extra dictionary path."""
    return _build(extra_path)


def reload_extractor() -> None:
    _build.cache_clear()
