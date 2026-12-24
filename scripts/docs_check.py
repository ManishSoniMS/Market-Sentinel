#!/usr/bin/env python3
"""
Docs drift detector — standard library only, no network, well under 2s.

Why this exists: docs drifted from the code in ways nothing noticed. `/help`
missed `/fx`, three guides hard-coded a test count that was wrong after every
task, config keys shipped without a line in the reference. None of it broke a
number, so nothing complained. This makes the drift loud.

  python3 scripts/docs_check.py          # print problems, exit 1 if any

Each problem is one line:   file:line — what is wrong — suggested fix

docs/prompts/ holds historic task prompts, not documentation: excluded.
"""
from __future__ import annotations

import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SKIP_DIRS = ("docs/prompts", "out", ".venv", ".git", ".serena", "data",
             "state", "node_modules")

# Config keys deliberately NOT documented in docs/reference.md, with the
# reason. Anything not listed here must be mentioned there.
CONFIG_ALLOWLIST = {
    "ticker": "field inside etf_watchlist entries, not a tunable",
    "name": "field inside list entries, not a tunable",
    "symbol": "field inside list entries, not a tunable",
    "segment": "field inside list entries, not a tunable",
}

# Subcommands that exist only as dispatch plumbing / aliases.
SUBCOMMAND_ALLOWLIST = {
    ("send_telegram.py", "us_daily"): "alias of `us`",
}

# Docs where a count is history, not a claim about now.
COUNT_EXEMPT = ("CHANGELOG-", "HARDENING.md")

COUNT_RE = re.compile(r"\b\d+\s+(?:self-)?tests?\b|\b\d+/\d+\s+passed\b",
                      re.IGNORECASE)


# ------------------------------------------------------------- helpers
def rel(p: str) -> str:
    return os.path.relpath(p, ROOT)


def read(p: str) -> str:
    try:
        with open(p, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def md_files(root: str = ROOT) -> list[str]:
    out = []
    for p in glob.glob(os.path.join(root, "**", "*.md"), recursive=True):
        r = os.path.relpath(p, root).replace(os.sep, "/")
        if any(r == d or r.startswith(d + "/") for d in SKIP_DIRS):
            continue
        if "node_modules" in r.split("/"):   # installed packages, any depth
            continue
        if "/." in "/" + r:          # dot-directories (.claude, .venv, ...)
            continue
        out.append(p)
    return sorted(out)


def github_anchor(heading: str) -> str:
    """GitHub's slug rule. Lowercase, drop punctuation, and turn EACH space
    into a hyphen with NO collapsing: `Part 1 — Prepare` -> `part-1--prepare`
    because the em dash vanishes and leaves two spaces. A checker that
    collapses hyphens reports false failures on every such heading."""
    t = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)   # links -> text
    t = re.sub(r"[`*~]", "", t)                               # emphasis/code
    t = t.strip().lower()
    t = re.sub(r"[^\w\- ]", "", t)       # \w keeps unicode letters and _
    return t.replace(" ", "-")


def anchors_of(text: str) -> set[str]:
    seen: dict[str, int] = {}
    out = set()
    fence = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence:
            continue
        m = re.match(r"^ {0,3}#{1,6}\s+(.*?)\s*#*\s*$", line)
        if not m:
            continue
        a = github_anchor(m.group(1))
        n = seen.get(a, 0)
        seen[a] = n + 1
        out.add(a if n == 0 else f"{a}-{n}")
    return out


# --------------------------------------------------------------- checks
def check_links(files: list[str]) -> list[str]:
    problems = []
    cache: dict[str, set[str]] = {}
    link_re = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
    for f in files:
        fence = False
        for no, line in enumerate(read(f).splitlines(), 1):
            if line.lstrip().startswith(("```", "~~~")):
                fence = not fence
                continue
            if fence:
                continue
            scrubbed = re.sub(r"`[^`]*`", "", line)
            for target in link_re.findall(scrubbed):
                if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I):
                    continue                      # http:, mailto:, ...
                path, _, frag = target.partition("#")
                dest = f if not path else os.path.normpath(
                    os.path.join(os.path.dirname(f), path))
                if path and not os.path.exists(dest):
                    problems.append(
                        f"{rel(f)}:{no} — link to missing file `{path}` — "
                        f"fix the path or restore the file")
                    continue
                if frag and dest.endswith(".md") and os.path.isfile(dest):
                    if dest not in cache:
                        cache[dest] = anchors_of(read(dest))
                    if frag.lower() not in cache[dest]:
                        problems.append(
                            f"{rel(f)}:{no} — anchor `#{frag}` not found in "
                            f"{rel(dest)} — match the heading's GitHub slug "
                            f"(each space is one hyphen, punctuation dropped)")
    return problems


def config_key_paths(text: str) -> list[tuple[str, int]]:
    """(dotted.path, line) for every mapping key in config.yaml.

    Hand-rolled on indentation because this script must stay stdlib-only;
    PyYAML is not guaranteed on a bare checkout. config.yaml uses plain block
    mappings, flow-style list items and comments, which is all this handles.
    """
    out, stack = [], []          # stack of (indent, key)
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.split("  #")[0] if "  #" in raw else raw
        if not line.strip() or line.lstrip().startswith(("#", "-")):
            continue
        m = re.match(r"^(\s*)([A-Za-z_][\w.-]*):(?:\s|$)", line)
        if not m:
            continue
        indent, key = len(m.group(1)), m.group(2)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        out.append((".".join(k for _, k in stack), no))
    return out


def check_config_keys(ref_text: str) -> list[str]:
    problems = []
    cfg = os.path.join(ROOT, "config.yaml")
    for path, no in config_key_paths(read(cfg)):
        leaf = path.rsplit(".", 1)[-1]
        if leaf in CONFIG_ALLOWLIST:
            continue
        if not re.search(rf"(?<![\w]){re.escape(leaf)}(?![\w])", ref_text):
            problems.append(
                f"config.yaml:{no} — key `{path}` not mentioned in "
                f"docs/reference.md — add `{leaf}` to the matching config "
                f"section (or allowlist it in docs_check.py with a reason)")
    return problems


def script_subcommands(src: str) -> list[str]:
    """Subcommands a script's __main__ block dispatches on."""
    m = re.search(r"^if __name__ == [\"']__main__[\"']:\n(.*)", src,
                  re.S | re.M)
    if not m:
        return []
    block = m.group(1)
    subs: list[str] = []
    subs += re.findall(r"\b(?:cmd|mode)\s*==\s*[\"']([\w-]+)[\"']", block)
    for grp in re.findall(r"\b(?:cmd|mode)\s+in\s*\(([^)]*)\)", block):
        subs += re.findall(r"[\"']([\w-]+)[\"']", grp)
    # dispatch dicts:  {"enrich": enrich, "table": table}[cmd]
    for d in re.findall(r"\{([^{}]*)\}\s*\[", block):
        subs += re.findall(r"[\"']([\w-]+)[\"']\s*:", d)
    return list(dict.fromkeys(subs))


def check_scripts(ref_text: str) -> list[str]:
    problems = []
    ref_lines = ref_text.splitlines()
    for p in sorted(glob.glob(os.path.join(ROOT, "scripts", "*"))):
        name = os.path.basename(p)
        if os.path.isdir(p) or name.endswith(".pyc"):
            continue
        # the file map is a tree; hooks/ children are covered by the folder
        if name not in ref_text:
            problems.append(
                f"scripts/{name} — not in the docs/reference.md file map — "
                f"add a line under `scripts/`")
    for d in sorted(glob.glob(os.path.join(ROOT, "scripts", "*", ""))):
        dname = os.path.basename(os.path.normpath(d))
        if dname == "__pycache__":
            continue
        for p in sorted(glob.glob(os.path.join(d, "*"))):
            n = os.path.basename(p)
            if n not in ref_text:
                problems.append(
                    f"scripts/{dname}/{n} — not in the docs/reference.md "
                    f"file map — add it under `scripts/{dname}/`")
    for p in sorted(glob.glob(os.path.join(ROOT, "scripts", "*.py"))):
        name = os.path.basename(p)
        for sub in script_subcommands(read(p)):
            if (name, sub) in SUBCOMMAND_ALLOWLIST:
                continue
            hit = any(name in ln and re.search(
                rf"(?<![\w-]){re.escape(sub)}(?![\w-])", ln)
                for ln in ref_lines)
            if not hit:
                problems.append(
                    f"scripts/{name} — subcommand `{sub}` not in the "
                    f"docs/reference.md command index — add "
                    f"`python3 scripts/{name} {sub}` with a one-line comment")
    return problems


def check_telegram_commands() -> list[str]:
    src = read(os.path.join(ROOT, "scripts", "portfolio.py"))
    cmds = re.findall(r"dict\(command=\"(\w+)\"", src)
    if not cmds:
        return []                    # registry not present: nothing to check
    problems = []
    for doc in ("docs/portfolio-and-tax.md", "docs/reference.md",
                "docs/commands.md"):
        text = read(os.path.join(ROOT, doc))
        for c in cmds:
            if not re.search(rf"/{re.escape(c)}(?![\w])", text):
                problems.append(
                    f"{doc} — Telegram command `/{c}` is in the registry "
                    f"(portfolio.py COMMANDS) but not documented — add it")
    return problems


def check_counts(files: list[str]) -> list[str]:
    problems = []
    for f in files:
        base = os.path.basename(f)
        if base.startswith(COUNT_EXEMPT[0]) or base == COUNT_EXEMPT[1]:
            continue
        fence = False
        for no, line in enumerate(read(f).splitlines(), 1):
            if line.lstrip().startswith(("```", "~~~")):
                fence = not fence
            for m in COUNT_RE.finditer(line):
                problems.append(
                    f"{rel(f)}:{no} — hard-coded count `{m.group(0)}` goes "
                    f"stale on the next test — say \"the self-test suite\"")
    return problems


def check_changelog() -> list[str]:
    cfg = read(os.path.join(ROOT, "config.yaml"))
    m = re.search(r"^ruleset_version:\s*[\"']?([\w.]+)[\"']?", cfg, re.M)
    if not m:
        return []
    ver = m.group(1)
    logs = glob.glob(os.path.join(ROOT, "CHANGELOG-*.md"))
    bare = ver.lstrip("v")
    pat = re.compile(rf"(?<![\w.]){re.escape(ver)}(?![\w])|"
                     rf"ruleset[^\n]*{re.escape(bare)}", re.I)
    if any(pat.search(read(p)) for p in logs):
        return []
    return [f"config.yaml — ruleset_version `{ver}` is not mentioned in any "
            f"CHANGELOG-*.md — record the ruleset change in the changelog "
            f"that introduced it"]


# ----------------------------------------------------------------- main
def run(root: str | None = None) -> list[str]:
    global ROOT
    if root:
        ROOT = root
    files = md_files(ROOT)
    ref = read(os.path.join(ROOT, "docs", "reference.md"))
    problems: list[str] = []
    problems += check_links(files)
    problems += check_config_keys(ref)
    problems += check_scripts(ref)
    problems += check_telegram_commands()
    problems += check_counts(files)
    problems += check_changelog()
    return problems


def main() -> int:
    problems = run()
    if not problems:
        print("docs_check: clean")
        return 0
    print(f"docs_check: {len(problems)} problem(s)\n")
    print("\n".join(problems))
    return 1


if __name__ == "__main__":
    sys.exit(main())
