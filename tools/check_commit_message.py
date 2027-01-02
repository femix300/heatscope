"""Fail if a commit message or PR title breaks docs/GIT_WORKFLOW.md."""

import argparse
import re
import sys
from pathlib import Path

from check_no_emoji import find_emoji

COMMIT_TYPES = (
    "feat",
    "fix",
    "docs",
    "style",
    "refactor",
    "perf",
    "test",
    "build",
    "ci",
    "chore",
    "revert",
)
COMMIT_SCOPES = (
    "api",
    "auth",
    "areas",
    "analyses",
    "backend",
    "core",
    "monitoring",
    "api-keys",
    "alerts",
    "weather",
    "workers",
    "frontend",
    "ci",
    "docs",
    "db",
)
SUBJECT_PATTERN = re.compile(
    rf"^({'|'.join(COMMIT_TYPES)})(\(({'|'.join(COMMIT_SCOPES)})\))?: [a-z].*$"
)


def validate_commit_message(message: str) -> list[str]:
    lines = [line for line in message.splitlines() if not line.startswith("#")]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return ["commit message is empty"]

    problems: list[str] = []
    subject = lines[0]
    is_generated = subject.startswith(("Merge ", "Revert "))
    if not is_generated:
        if not SUBJECT_PATTERN.match(subject):
            problems.append(
                "subject must match type(scope): imperative lowercase summary, "
                f"with type one of {', '.join(COMMIT_TYPES)} and scope one of "
                f"{', '.join(COMMIT_SCOPES)}"
            )
        if len(subject) > 72:
            problems.append("subject must be 72 characters or less")
        if subject.endswith("."):
            problems.append("subject must not end with a period")
    if len(lines) > 1 and lines[1].strip():
        problems.append("leave a blank line between the subject and the body")
    problems.extend(
        f"body line {index} exceeds 72 characters"
        for index, line in enumerate(lines[2:], start=3)
        if len(line) > 72 and not line.startswith(("http://", "https://"))
    )
    problems.extend(
        f"line {line_number}: emoji character {character!r} is not allowed"
        for line_number, character in find_emoji(message)
    )
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("message_file", nargs="?", type=Path)
    parser.add_argument("--message", help="message text to validate, for PR titles")
    args = parser.parse_args()

    if args.message is not None:
        message = args.message
    elif args.message_file is not None:
        message = args.message_file.read_text(encoding="utf-8")
    else:
        parser.error("supply a message file or --message")

    problems = validate_commit_message(message)
    if problems:
        print("\n".join(problems))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
