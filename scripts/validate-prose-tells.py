#!/usr/bin/env python3
"""
Scan client-facing deliverables for AI-writing tells before they ship.

Deterministic layer of the humanization pass (see
.claude/skills/qa-review/references/humanize.md for the full checklist and the judgment
layer). Works on .html (visible text), .md/.txt, and .json (string values — e.g.
readme-sections.json, content-plan.json).

  FAIL: em dashes in client prose (house rule) · banned phrases from
        .claude/skills/seo-growth-roadmap/banned-title-phrases.yaml + the client's own
        banned-title-phrases.yaml · chatbot leakage ("I hope this helps", "as an AI")
  WARN: high-signal AI vocabulary and constructions, with counts and context ·
        rule-of-three density · "not X but Y" density

Warnings are triage input for qa-review, not auto-blockers. Exit 1 only on FAILs.

Usage:
  python3 scripts/validate-prose-tells.py <file> [<file> ...] [--client slug] [--allow-emdash]
"""
import argparse
import json
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# This script is mirrored into sibling repos (e.g. embertribe-decks). The banned-phrase
# lists live ONLY in the EmberTribe repo (single source, no drift) — when run from a
# mirror, fall back to a sibling EmberTribe checkout; degrade gracefully if absent.
_ROOTS = [ROOT] + ([ROOT.parent / "EmberTribe"] if ROOT.name != "EmberTribe" else [])
SKILL_BANNED = next((r / ".claude/skills/seo-growth-roadmap/banned-title-phrases.yaml"
                     for r in _ROOTS if (r / ".claude/skills/seo-growth-roadmap/banned-title-phrases.yaml").exists()),
                    ROOT / ".claude/skills/seo-growth-roadmap/banned-title-phrases.yaml")

CHATBOT = ["i hope this helps", "let me know if", "great question", "you're absolutely right",
           "certainly!", "happy to help"]

# High-signal tells only — every hit is worth a human look; noisy generics are left to qa-review judgment.
VOCAB = ["delve", "tapestry", "testament to", "ever-evolving", "fast-paced", "game-chang",
         "revolutioniz", "cutting-edge", "seamless", "holistic", "unleash", "supercharge",
         "elevate your", "in today's", "in the world of", "when it comes to", "look no further",
         "we've got you covered", "let's dive", "dive into", "deep dive", "it's important to note",
         "it's worth noting", "at its core", "at the end of the day", "the bottom line",
         "the future looks bright", "navigating the", "unlocking the", "a treasure trove",
         "whether you're", "look, ", "honestly?"]

NOT_X_BUT_Y = re.compile(r"\b(isn'?t just|not just|not only|it'?s not about|more than just)\b", re.I)
TRIPLET = re.compile(r"\b\w+, \w+, and \w+\b")

# "rather than X" used as decoration. The strawman form argues against a careless reader
# who never existed; the general form is fine in moderation but stacks up fast.
# "as an AI" is chatbot leakage ONLY when it is not the Adobe Illustrator file extension.
# "A logo saved as an AI, EPS, or vector PDF" is correct technical writing and used to FAIL.
AS_AN_AI = re.compile(r"as an ai\b(?!\s*[,.]?\s*(eps|pdf|svg|file|format|or\b))", re.I)

# "seamless" is banned marketing vocabulary, but a banner printed in one piece genuinely has
# no seam. Do not flag it next to seam/panel/piece/print.
SEAMLESS_REAL = re.compile(r"seamless\s+(panel|banner|piece|print|sheet)|no seam|at the seam", re.I)

# British spellings in copy for a US client. Cassie flagged "centre" in a Quick Answer on
# 2026-09-29; a sweep of the same corpus found five more she had not reached yet.
BRITISH = {"centre":"center","colour":"color","metre":"meter","grey":"gray","aluminium":"aluminum",
           "catalogue":"catalog","programme":"program","favourite":"favorite","neighbour":"neighbor",
           "behaviour":"behavior","organise":"organize","organisation":"organization",
           "customise":"customize","recognise":"recognize","travelling":"traveling",
           "labelled":"labeled","modelled":"modeled","practise":"practice","theatre":"theater",
           "fibre":"fiber","litre":"liter","defence":"defense","licence":"license"}
# US spelling also doubles the m in programmed/programming/programmer, so the "programme"
# stem matched them (xkglow car-interior draft, 2026-10-08: "pre-programmed" flagged as British).
BRITISH_RX = re.compile(r"\b(?!programm(?:ed|ing|ers?)\b)(" + "|".join(BRITISH) + r")\w*\b", re.I)

RATHER_STRAWMAN = re.compile(
    r"rather than (assum\w*|guess\w*|taking whatever|defaulting|borrowing|rushing|"
    r"just (?:picking|grabbing)|hoping)", re.I)
RATHER_READS_AS = re.compile(r"reads? as [^,.]{2,40} rather than", re.I)
RATHER_ANY = re.compile(r"\brather than\b", re.I)


class TextExtract(HTMLParser):
    SKIP = {"script", "style"}

    def __init__(self):
        super().__init__()
        self.parts, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        # data-kw marks a verbatim search keyword (the deck's keyword columns): it quotes what people
        # type into Google, so copy rules (US spelling, banned phrases) do not apply to it
        if tag in self.SKIP or any(k == "data-kw" for k, _ in attrs):
            self._skip += 1
            self._kwtags = getattr(self, "_kwtags", []) + [tag] if tag not in self.SKIP else getattr(self, "_kwtags", [])

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif getattr(self, "_kwtags", None) and tag == self._kwtags[-1] and self._skip:
            self._kwtags.pop()
            self._skip -= 1

    def handle_data(self, d):
        if not self._skip and d.strip():
            self.parts.append(d.strip())


def extract_text(path):
    raw = path.read_text(errors="replace")
    if path.suffix == ".html":
        p = TextExtract()
        p.feed(raw)
        return "\n".join(p.parts)
    if path.suffix == ".json":
        out = []

        def walk(v):
            if isinstance(v, str):
                out.append(v)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
            elif isinstance(v, dict):
                for x in v.values():
                    walk(x)
        try:
            walk(json.loads(raw))
        except json.JSONDecodeError:
            return raw
        return "\n".join(out)
    return raw


def load_banned(client):
    phrases = []
    client_lists = [r / "clients" / client / "banned-title-phrases.yaml" for r in _ROOTS] if client else []
    for p in [SKILL_BANNED] + client_lists:
        if not p.exists():
            continue
        text = p.read_text()
        try:
            import yaml
            phrases += [str(x).lower() for x in (yaml.safe_load(text) or {}).get("phrases", [])]
        except ImportError:
            in_list = False
            for line in text.splitlines():
                if re.match(r"^phrases:\s*$", line):
                    in_list = True
                    continue
                m = re.match(r"^\s*-\s*(.+?)\s*$", line)
                if in_list and m:
                    phrases.append(m.group(1).strip("'\"").lower())
                elif in_list and line and not line.startswith((" ", "#", "-")):
                    in_list = False
    return phrases


def title_overrides(path, text, client):
    """{phrase: override} for the banned phrases the user approved in THIS post's exact title, read from the client's
    content-plan.yaml row with the post's slug (`banned_phrase_override`, the same field validate-content-plan.py
    reads; fatco castor-oil-face, Alex 2026-11-21). "rest" is the file's lowercased text without the frontmatter
    title and seoTitle lines, so a phrase anywhere else still FAILs. A retitle voids the override (exact title match)."""
    if not client:
        return {}
    fm = re.match(r"^---\n(.*?)\n---", text, re.S)
    if not fm:
        return {}
    def field(k):
        m = re.search(rf'^{k}:\s*"?(.*?)"?\s*$', fm.group(1), re.M)
        return m.group(1) if m else ""
    slug, title = field("slug") or path.stem, field("title")
    plan = next((r / "clients" / client / "content-plan.yaml" for r in _ROOTS
                 if (r / "clients" / client / "content-plan.yaml").exists()), None)
    if not plan or not title:
        return {}
    try:
        import yaml
        rows = (yaml.safe_load(plan.read_text()) or {}).get("entries") or []
    except Exception:
        return {}
    row = next((r for r in rows if isinstance(r, dict) and r.get("slug") == slug), None)
    out = {}
    for o in (row or {}).get("banned_phrase_override") or []:
        if (isinstance(o, dict) and o.get("title") == title and o.get("approved_by") and o.get("date")):
            rest = "\n".join(l for l in text.splitlines()
                             if not re.match(r"^(title|seoTitle):", l)).lower()
            out[str(o.get("phrase", "")).lower()] = {**o, "rest": rest}
    return out


def context(text_low, text, needle, limit=2):
    outs = []
    for m in list(re.finditer(re.escape(needle), text_low))[:limit]:
        s, e = max(0, m.start() - 30), min(len(text), m.end() + 30)
        outs.append("…" + re.sub(r"\s+", " ", text[s:e]).strip() + "…")
    return outs


def client_language(client):
    """The client's `language` from config.yaml (any depth), e.g. "en-CA". None if unknown."""
    if not client:
        return None
    for r in _ROOTS:
        cfg = r / "clients" / client / "config.yaml"
        if cfg.exists():
            m = re.search(r'^\s*language:\s*["\']?([A-Za-z-]+)', cfg.read_text(), re.M)
            return m.group(1) if m else None
    return None


# The British-spelling check exists for US clients. On an en-CA or en-GB client "centre",
# "colour" and "licence" are the correct spellings, and the check failed a LendForAll article
# on 2026-10-02 for the proper noun "Canadian Anti-Fraud Centre". Skip it for those locales.
NON_US_ENGLISH = ("en-CA", "en-GB", "en-AU", "en-NZ", "en-IE")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--client", help="slug, to load the per-client banned list")
    ap.add_argument("--allow-emdash", action="store_true", help="downgrade em dashes to a warning")
    args = ap.parse_args()

    banned = load_banned(args.client)
    lang = client_language(args.client)
    check_british = not (lang and lang.startswith(NON_US_ENGLISH))
    any_fail = False

    for f in args.files:
        path = Path(f)
        if not path.exists():
            print(f"{f}: not found")
            any_fail = True
            continue
        text = extract_text(path)
        low = text.lower()
        words = max(len(low.split()), 1)
        fails, warns = [], []

        # House rule: no em dashes inside client-facing prose sentences. The
        # embertribe-design system DOES use an em dash as the bullet glyph, so a
        # dash that opens a line (only dashes/spaces before it) is allowed.
        prose_em, em_ctx = 0, []
        for line in text.splitlines():
            s = line.strip()
            for i, ch in enumerate(s):
                if ch == "—" and s[:i].strip("— ") != "":
                    prose_em += 1
                    if len(em_ctx) < 2:
                        em_ctx.append("…" + re.sub(r"\s+", " ", s[max(0, i - 30):i + 30]).strip() + "…")
            # WordPress (wptexturize) renders " -- " as an em dash, so it counts as one. A
            # LendForAll excerpt with " -- " scanned clean on 2026-10-19 and shipped an em dash.
            # Block comments ("<!-- wp:", " -->") never have a space on both sides.
            for m in re.finditer(r"(?<=\S)\s--\s(?=\S)", s):
                prose_em += 1
                if len(em_ctx) < 2:
                    em_ctx.append("…" + re.sub(r"\s+", " ", s[max(0, m.start() - 30):m.end() + 30]).strip() + "…")
        if prose_em:
            msg = (f"{prose_em} em dash(es) inside prose — house rule: none in client-facing "
                   f"copy (leading bullet glyphs are fine)  {' | '.join(em_ctx)}")
            (warns if args.allow_emdash else fails).append(msg)

        title_ok = title_overrides(path, text, args.client) if path.suffix == ".md" else {}
        for p in banned:
            if p in low:
                # A user-approved per-row title override (validate-content-plan's banned_phrase_override) clears the
                # phrase in the frontmatter title / seoTitle lines ONLY; any other hit in the file still FAILs.
                o = title_ok.get(p)
                if o and p not in o["rest"]:
                    warns.append(f'banned phrase "{p}" in title/seoTitle only: approved override '
                                 f'({o["approved_by"]} {o["date"]}: "{o["title"]}")')
                    continue
                fails.append(f'banned phrase "{p}"  {" | ".join(context(low, text, p))}')
        # Chatbot leakage is a property of OUR prose. A markdown blockquote carries a source's
        # own words (a school's essay prompt, quoted whole and verbatim), and BC's prompt 2 says
        # "the great questions of human existence" (exceptional-grad, 2026-10-12): flagging it
        # pushed the writer to alter a verbatim quote. So the chatbot list skips "> " lines in
        # .md files; every other check still reads them.
        if path.suffix == ".md":
            cb_text = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(">"))
        else:
            cb_text = text
        cb_low = cb_text.lower()
        for p in CHATBOT:
            if p in cb_low:
                fails.append(f'chatbot leakage "{p}"  {" | ".join(context(cb_low, cb_text, p))}')
        if AS_AN_AI.search(text):
            fails.append('chatbot leakage "as an AI"  '
                         + " | ".join(context(low, text, "as an ai")))

        vhits = Counter()
        for v in VOCAB:
            n = low.count(v)
            if v == "seamless":
                n -= len(SEAMLESS_REAL.findall(text))   # a real seam, not marketing vocabulary
            if n > 0:
                vhits[v] = n
        for v, n in vhits.most_common():
            warns.append(f'AI-vocab "{v}" ×{n}  {" | ".join(context(low, text, v, 1))}')

        nxy = len(NOT_X_BUT_Y.findall(text))
        if nxy > 2:
            warns.append(f'"not X but Y" construction ×{nxy} — more than ~2 per document reads as generated')
        trip = len(TRIPLET.findall(text))
        if trip / words * 1000 > 3 and trip > 3:
            warns.append(f"rule-of-three lists ×{trip} in {words} words — vary list lengths")

        # A spelling inside a verbatim quote or a blockquote is the source's, and a proper name
        # keeps its own spelling: Northwestern's "Music Theatre Certificate Program" (exceptional-grad,
        # 2026-10-14) failed here, and the only way to pass was to misspell the program. Same class
        # as the en-CA skip below ("Canadian Anti-Fraud Centre") and the blockquote skip above:
        # the check reads OUR prose, so double-quoted spans and "> " lines are left out of it.
        # Frontmatter values are YAML strings in double quotes (titles, alt text): those are OUR
        # words and stay checked; only the body's quoted spans are skipped.
        if path.suffix == ".md":
            fm = re.match(r"(?s)\A---\n.*?\n---\n", text)
            head, rest = (fm.group(0), text[fm.end():]) if fm else ("", text)
            rest = "\n".join(l for l in rest.splitlines() if not l.lstrip().startswith(">"))
            # A URL is an address, not our prose: port.ac.uk/research/research-groups-and-centres/
            # failed here (girlievault, 2026-10-16) and the writer dropped a good source to pass.
            # Link targets and bare URLs are left out; the anchor text stays checked.
            # A product or collection link's anchor is the store's own name for it, and a proper
            # name keeps its spelling: "Grey Flower", "Favourite Colours" (girlievault, 2026-10-20).
            rest = re.sub(r"\[[^\]\n]*\]\([^)\s]*/(?:products|collections)/[^)\s]*\)", " ", rest)
            rest = re.sub(r"\]\([^)\s]+\)", "]", rest)
            rest = re.sub(r"https?://\S+", " ", rest)
            # Only the frontmatter's prose fields are our words; slugs and handles (product_cards:
            # "grey-colored-leggings-with-pockets") are the store's identifiers (girlievault, 2026-10-20).
            head = "\n".join(l for l in head.splitlines()
                              if re.match(r"\s*(title|description|seoTitle|seoDescription|featuredImageAlt|excerpt|summary)\s*:", l))
            br_text = head + "\n" + re.sub(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d', " ", rest)
        else:
            br_text = text
        brit = BRITISH_RX.findall(br_text) if check_british else []
        if brit:
            seen = sorted({b.lower() for b in brit})
            fixes = ", ".join(f'{b} -> {BRITISH[b.lower()]}' for b in seen if b.lower() in BRITISH)
            fails.append(f"British spelling in US copy x{len(brit)}: {fixes or ', '.join(seen)}")

        straw = RATHER_STRAWMAN.findall(text)
        if straw:
            warns.append(f'"rather than assuming/guessing" ×{len(straw)} — arguing with a '
                         f"careless reader who never existed; delete the clause")
        readsas = RATHER_READS_AS.findall(text)
        if readsas:
            warns.append(f'"reads as X rather than Y" ×{len(readsas)} — say what it reads as and stop')
        rt = len(RATHER_ANY.findall(text))
        if rt / words * 1000 > 3 and rt > 4:
            warns.append(f'"rather than" ×{rt} in {words} words — delete the clause and reread; '
                         f"keep it only where X is something the reader could really buy or do")

        print(path.name)
        for w in warns:
            print(f"  ⚠ {w}")
        for x in fails:
            print(f"  ✗ {x}")
        if not fails and not warns:
            print("  clean")
        if fails:
            any_fail = True

    print("FAIL" if any_fail else "PASS")
    sys.exit(1 if any_fail else 0)


if __name__ == "__main__":
    main()
