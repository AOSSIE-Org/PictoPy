"""Find long comment blocks a pull request adds or edits, and render the PR comment.

Run with: GITHUB_TOKEN=... python .github/scripts/comment_length/comment_length.py OWNER/REPO PR HEAD_SHA out.md

Uses only the standard library and reads the pull request through the API, so the
contributor's code is never checked out or run.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import tokenize
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterator, TypedDict

# Lets the workflow find and update its own comment instead of posting another.
MARKER = "<!-- pictopy-comment-length -->"
# One or two lines is the norm and three is fine now and then (see AGENTS.md).
REVIEW_AT = 4
TRIM_AT = 5
# Keeps the comment readable on a PR that touches hundreds of files.
MAX_ROWS = 30

HASH_EXTENSIONS = (".py",)
SLASH_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".rs")
# Generated or vendored code that nobody writes by hand.
SKIPPED_PREFIXES = ("frontend/src/components/ui/",)
SKIPPED_PARTS = ("node_modules/", "dist/", "target/", "gen/")

# Separator rules such as `# ====` or `// ----` carry no words, so they are not counted.
RULE = re.compile(r"^[-=#*~_/+.\s]*$")
DIRECTIVE = re.compile(
    r"^(eslint-|@ts-|prettier-ignore|noqa|type:\s*ignore|pragma|pylint:|fmt:|isort:|mypy:|#region|#endregion)"
)


class Finding(TypedDict):
    path: str
    start: int
    end: int
    lines: int


def comment_style(path: str) -> str | None:
    if path.startswith(SKIPPED_PREFIXES) or any(
        f"/{p}" in f"/{path}" for p in SKIPPED_PARTS
    ):
        return None
    if path.endswith(HASH_EXTENSIONS):
        return "hash"
    if path.endswith(SLASH_EXTENSIONS):
        return "slash"
    return None


def added_lines(patch: str) -> set[int]:
    """New-file line numbers that a unified diff patch adds."""
    added: set[int] = set()
    line = 0
    for row in patch.split("\n"):
        hunk = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", row)
        if hunk:
            line = int(hunk.group(1))
        elif row.startswith("+"):
            added.add(line)
            line += 1
        elif row.startswith(" ") or row == "":
            line += 1
    return added


def _strip_markers(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^(\{/\*+|/\*+|//[/!]?|#+|\*+/?)", "", text)
    return re.sub(r"\*+/\}?$", "", text).strip()


def _is_content(text: str) -> bool:
    body = _strip_markers(text)
    return bool(body) and not RULE.match(body) and not DIRECTIVE.match(body)


def _python_comment_lines(source: list[str]) -> set[int] | None:
    """Lines that hold only a comment, or None when the source does not tokenize."""
    found: set[int] = set()
    try:
        for token in tokenize.generate_tokens(io.StringIO("\n".join(source)).readline):
            if (
                token.type == tokenize.COMMENT
                and not token.line[: token.start[1]].strip()
                and not token.string.startswith("#!")
            ):
                found.add(token.start[0])
    except (tokenize.TokenError, SyntaxError):
        return None
    return found


def _template_open_after(line: str, in_template: bool) -> bool:
    """Whether a JS/TS template literal is still open at the end of this line."""
    quote = ""
    i = 0
    while i < len(line):
        char = line[i]
        if char == "\\":
            # A backslash escapes the next character, so pairs of them escape nothing.
            i += 2
            continue
        if in_template:
            in_template = char != "`"
        elif quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "`":
            in_template = True
        elif line.startswith(("//", "/*"), i):
            break
        i += 1
    return in_template


def comment_blocks(source: list[str], style: str) -> Iterator[tuple[int, int, int]]:
    """Yield (first line, last line, content lines) for each run of full-line comments."""
    # The tokenizer tells strings from comments; quote counting is only a fallback.
    py_comments = _python_comment_lines(source) if style == "hash" else None
    in_string = False
    in_block = False
    in_template = False
    start = count = 0
    for number, raw in enumerate(source, start=1):
        text = raw.strip()
        if py_comments is not None:
            is_comment = number in py_comments
        elif style == "hash":
            is_comment = (
                not in_string and text.startswith("#") and not text.startswith("#!")
            )
            if not is_comment and (text.count('"""') + text.count("'''")) % 2:
                in_string = not in_string
        elif in_template:
            is_comment = False
        elif in_block:
            is_comment = True
            in_block = "*/" not in text
        elif text.startswith(("/*", "{/*")):
            is_comment = True
            in_block = "*/" not in text[2:]
        else:
            is_comment = text.startswith("//")
        if style == "slash" and not is_comment:
            in_template = _template_open_after(raw, in_template)

        if is_comment:
            if not start:
                start = number
            count += _is_content(text)
            continue
        if start and count:
            yield start, number - 1, count
        start = count = 0
    if start and count:
        yield start, len(source), count


def long_blocks(
    source: list[str], style: str, added: set[int]
) -> list[tuple[int, int, int]]:
    """Blocks of REVIEW_AT or more content lines that include a line the PR adds."""
    return [
        (first, last, count)
        for first, last, count in comment_blocks(source, style)
        if count >= REVIEW_AT and any(first <= n <= last for n in added)
    ]


def _cell_path(path: str) -> str:
    # File names come from the contributor, so nothing in them may break the table.
    return re.sub(r"[`|\[\]<>\r\n]", "", path)


def _row(finding: Finding, repo: str, head_sha: str) -> str:
    quoted = urllib.parse.quote(finding["path"])
    start, end = finding["start"], finding["end"]
    url = f"https://github.com/{repo}/blob/{head_sha}/{quoted}#L{start}-L{end}"
    return f"| [`{_cell_path(finding['path'])}`]({url}) | {start}-{end} | {finding['lines']} |"


def render_comment(findings: list[Finding], repo: str, head_sha: str) -> str | None:
    if not findings:
        return None
    lines = [
        MARKER,
        "**Long comments in this PR**",
        "",
        "PictoPy keeps most comments to one or two lines that say *why*. Three or four "
        "are fine for a section separator or the rare reason that needs the room. "
        "Longer blocks should be trimmed. See *Comments explain why* in `AGENTS.md`.",
    ]
    sections = (
        (
            "Please trim (5 or more lines)",
            [f for f in findings if f["lines"] >= TRIM_AT],
        ),
        (
            "Worth a second look (4 lines)",
            [f for f in findings if f["lines"] < TRIM_AT],
        ),
    )
    shown = 0
    for heading, group in sections:
        if not group:
            continue
        rows = group[: max(MAX_ROWS - shown, 0)]
        shown += len(rows)
        lines += ["", f"**{heading}**"]
        if rows:
            lines += ["", "| File | Lines | Comment lines |", "| --- | --- | --- |"]
            lines += [_row(f, repo, head_sha) for f in rows]
        if len(rows) < len(group):
            lines += ["", f"...and {len(group) - len(rows)} more."]
    lines += [
        "",
        "Separator rules like `# ====` and blank comment lines are not counted. "
        "This check updates on every push and never blocks the merge.",
    ]
    return "\n".join(lines) + "\n"


def _get(url: str, token: str, raw: bool = False) -> bytes:
    accept = "application/vnd.github.raw+json" if raw else "application/vnd.github+json"
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {token}", "Accept": accept}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body: bytes = response.read()
    return body


def pr_files(repo: str, number: int, token: str) -> Iterator[dict[str, Any]]:
    # The endpoint stops at 3000 files, which no real PR here comes near.
    for page in range(1, 31):
        url = f"https://api.github.com/repos/{repo}/pulls/{number}/files?per_page=100&page={page}"
        batch = json.loads(_get(url, token))
        yield from batch
        if len(batch) < 100:
            return


def find_long_comments(repo: str, number: int, token: str) -> list[Finding]:
    findings: list[Finding] = []
    for file in pr_files(repo, number, token):
        style = comment_style(file["filename"])
        # GitHub leaves out the patch of a very large diff, so those files are skipped.
        if style is None or file["status"] == "removed" or not file.get("patch"):
            continue
        added = added_lines(file["patch"])
        source = (
            _get(file["contents_url"], token, raw=True)
            .decode("utf-8", "replace")
            .split("\n")
        )
        for first, last, count in long_blocks(source, style, added):
            findings.append(
                {"path": file["filename"], "start": first, "end": last, "lines": count}
            )
    return findings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo")
    parser.add_argument("number", type=int)
    parser.add_argument("head_sha")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()

    findings = find_long_comments(args.repo, args.number, os.environ["GITHUB_TOKEN"])
    args.out.write_text(render_comment(findings, args.repo, args.head_sha) or "")
    print(f"{len(findings)} long comment block(s).")


if __name__ == "__main__":
    main()
