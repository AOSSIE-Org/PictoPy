"""Run from .github/scripts/comment_length with: python -m tests.test_comment_length"""

import comment_length
from comment_length import (
    MARKER,
    MAX_ROWS,
    Finding,
    added_lines,
    comment_blocks,
    comment_style,
    long_blocks,
    render_comment,
)

REPO = "AOSSIE-Org/PictoPy"
SHA = "abc123"


def lines(text: str) -> list[str]:
    return text.strip("\n").split("\n")


def finding(path: str, start: int, end: int, count: int) -> Finding:
    return {"path": path, "start": start, "end": end, "lines": count}


def test_comment_style_by_extension_and_skips_generated_code() -> None:
    assert comment_style("backend/app/main.py") == "hash"
    assert comment_style("frontend/src/App.tsx") == "slash"
    assert comment_style("frontend/src-tauri/src/main.rs") == "slash"
    assert comment_style("docs/index.md") is None
    assert comment_style("frontend/src/components/ui/button.tsx") is None
    assert comment_style("frontend/dist/assets/index.js") is None


def test_added_lines_follows_hunk_positions() -> None:
    patch = "\n".join(
        [
            "@@ -1,3 +1,4 @@",
            " keep",
            "-old",
            "+new one",
            "+new two",
            " keep",
            "@@ -20,2 +21,3 @@",
            " keep",
            "+late",
            " keep",
        ]
    )
    assert added_lines(patch) == {2, 3, 22}


def test_python_block_counts_words_not_separator_rules() -> None:
    source = lines(
        """
# ##############################
# Request Models
# ##############################
x = 1
"""
    )
    assert list(comment_blocks(source, "hash")) == [(1, 3, 1)]


def test_python_ignores_hash_lines_inside_docstrings() -> None:
    source = lines(
        '''
def f():
    """
    # not a comment
    # still not one
    # nor this
    # nor this
    """
'''
    )
    assert list(comment_blocks(source, "hash")) == []


def test_python_string_holding_a_triple_quote_does_not_hide_comments() -> None:
    source = lines(
        """
delimiter = '\"\"\"'
# first reason
# second reason
# third reason
# fourth reason
x = 1
"""
    )
    assert list(comment_blocks(source, "hash")) == [(2, 5, 4)]


def test_python_that_does_not_tokenize_falls_back_to_quote_counting() -> None:
    source = lines('x = 1\n"""\n# inside an unterminated string')
    assert list(comment_blocks(source, "hash")) == []


def test_jsdoc_frame_and_lint_directives_do_not_count() -> None:
    source = lines(
        """
/**
 * One.
 * Two.
 */
// eslint-disable-next-line no-console
const a = 1;
"""
    )
    assert list(comment_blocks(source, "slash")) == [(1, 5, 2)]


def test_jsx_and_rust_doc_comments_are_blocks() -> None:
    jsx = lines("{/* Title */}\n<h1 />")
    rust = lines("/// One.\n/// Two.\n///\n/// Three.\nfn f() {}")
    assert list(comment_blocks(jsx, "slash")) == [(1, 1, 1)]
    assert list(comment_blocks(rust, "slash")) == [(1, 4, 3)]


def test_template_literal_lines_are_not_comments() -> None:
    source = lines(
        """
const example = `
// first example
// second example
// third example
// fourth example
`;
// a real comment
"""
    )
    assert list(comment_blocks(source, "slash")) == [(7, 7, 1)]


def test_a_template_ending_in_an_escaped_backslash_closes() -> None:
    source = lines(
        r"""
const path = `C:\\`;
// first reason
// second reason
// third reason
// fourth reason
"""
    )
    assert list(comment_blocks(source, "slash")) == [(2, 5, 4)]


def test_backticks_in_strings_and_comments_do_not_open_a_template() -> None:
    source = lines(
        """
const tick = "`";
const other = '`'; // a ` in a comment
// first reason
// second reason
// third reason
// fourth reason
"""
    )
    assert list(comment_blocks(source, "slash")) == [(3, 6, 4)]


def test_long_blocks_only_reports_blocks_the_pr_touches() -> None:
    source = lines(
        """
# one
# two
# three
# four
x = 1
# a
# b
# c
# d
# e
"""
    )
    assert long_blocks(source, "hash", added={2}) == [(1, 4, 4)]
    assert long_blocks(source, "hash", added={6}) == [(6, 10, 5)]
    assert long_blocks(source, "hash", added={5}) == []


def test_an_interior_edit_to_a_block_comment_is_found() -> None:
    # The edited line has no comment marker, so the whole file has to be scanned.
    source = "/*\none\ntwo\nthree\nfour\nfive\n*/\nconst a = 1;"
    patch = "@@ -1,8 +1,8 @@\n /*\n one\n-tow\n+two\n three\n four\n five\n */\n const a = 1;"
    files = [
        {
            "filename": "frontend/src/a.ts",
            "status": "modified",
            "patch": patch,
            "contents_url": "unused",
        }
    ]
    saved = comment_length.pr_files, comment_length._get
    comment_length.pr_files = lambda *_args: iter(files)  # type: ignore[assignment]
    comment_length._get = lambda *_args, **_kwargs: source.encode()  # type: ignore[assignment]
    try:
        found = comment_length.find_long_comments(REPO, 1, "token")
    finally:
        comment_length.pr_files, comment_length._get = saved
    assert found == [finding("frontend/src/a.ts", 1, 7, 5)]


def test_three_line_blocks_are_fine() -> None:
    source = lines("# one\n# two\n# three\nx = 1")
    assert long_blocks(source, "hash", added={1, 2, 3}) == []


def test_render_comment_returns_none_without_findings() -> None:
    assert render_comment([], REPO, SHA) is None


def test_render_comment_links_each_block_and_splits_by_length() -> None:
    body = render_comment(
        [
            finding("backend/app/a.py", 10, 15, 6),
            finding("frontend/src/b.tsx", 3, 6, 4),
        ],
        REPO,
        SHA,
    )
    assert body is not None
    assert body.startswith(MARKER)
    assert body.index("Please trim") < body.index("backend/app/a.py")
    assert body.index("Worth a second look") < body.index("frontend/src/b.tsx")
    assert f"https://github.com/{REPO}/blob/{SHA}/backend/app/a.py#L10-L15" in body
    assert "| 10-15 | 6 |" in body


def test_render_comment_keeps_file_names_from_breaking_the_table() -> None:
    body = render_comment([finding("a|b`[x](y).py", 1, 5, 5)], REPO, SHA)
    assert body is not None
    row = next(line for line in body.split("\n") if line.startswith("| ["))
    assert row.count("|") == 4
    assert "[x](y)" not in row


def test_render_comment_caps_the_number_of_rows() -> None:
    many = [finding(f"backend/app/f{i}.py", 1, 5, 5) for i in range(MAX_ROWS + 5)]
    body = render_comment(many, REPO, SHA)
    assert body is not None
    assert sum(line.startswith("| [") for line in body.split("\n")) == MAX_ROWS
    assert "...and 5 more." in body


if __name__ == "__main__":
    test_comment_style_by_extension_and_skips_generated_code()
    test_added_lines_follows_hunk_positions()
    test_python_block_counts_words_not_separator_rules()
    test_python_ignores_hash_lines_inside_docstrings()
    test_python_string_holding_a_triple_quote_does_not_hide_comments()
    test_python_that_does_not_tokenize_falls_back_to_quote_counting()
    test_jsdoc_frame_and_lint_directives_do_not_count()
    test_jsx_and_rust_doc_comments_are_blocks()
    test_template_literal_lines_are_not_comments()
    test_a_template_ending_in_an_escaped_backslash_closes()
    test_backticks_in_strings_and_comments_do_not_open_a_template()
    test_long_blocks_only_reports_blocks_the_pr_touches()
    test_an_interior_edit_to_a_block_comment_is_found()
    test_three_line_blocks_are_fine()
    test_render_comment_returns_none_without_findings()
    test_render_comment_links_each_block_and_splits_by_length()
    test_render_comment_keeps_file_names_from_breaking_the_table()
    test_render_comment_caps_the_number_of_rows()
    print("All tests passed.")
