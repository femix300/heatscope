"""Fail if emoji characters appear in tracked text files or a commit message."""

import argparse
import re
import subprocess
import sys
from pathlib import Path

EMOJI_PATTERN = re.compile(
    "["
    "\U0001f300-\U0001faff"
    "\u2600-\u27bf"
    "\ufe0f"
    "]"
)
TEXT_SUFFIXES = {
    ".css",
    ".html",
    ".ini",
    ".js",
    ".json",
    ".mako",
    ".md",
    ".py",
    ".toml",
    ".ts",
    ".txt",
    ".yaml",
    ".yml",
}
TEXT_FILENAMES = {".gitignore", ".gitmessage", "Dockerfile"}


def find_emoji(text: str) -> list[tuple[int, str]]:
    return [
        (line_number, match.group())
        for line_number, line in enumerate(text.splitlines(), start=1)
        for match in EMOJI_PATTERN.finditer(line)
    ]


def tracked_text_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return []
    return [
        Path(line)
        for line in result.stdout.splitlines()
        if Path(line).suffix in TEXT_SUFFIXES or Path(line).name in TEXT_FILENAMES
    ]


def check_paths(paths: list[Path]) -> list[str]:
    problems: list[str] = []
    for path in paths:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        problems.extend(
            f"{path}:{line_number}: emoji character {character!r} is not allowed"
            for line_number, character in find_emoji(text)
        )
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, help="files to check")
    parser.add_argument("--commit-msg", type=Path, help="commit message file to check")
    args = parser.parse_args()

    paths = args.paths or tracked_text_files()
    problems = check_paths(paths)
    if args.commit_msg is not None:
        problems.extend(check_paths([args.commit_msg]))

    if problems:
        print("\n".join(problems))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
