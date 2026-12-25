"""Fail if a branch name does not follow docs/GIT_WORKFLOW.md."""

import argparse
import os
import re
import sys

BRANCH_TYPES = ("feature", "fix", "refactor", "test", "docs", "chore", "ci", "perf")
BRANCH_PATTERN = re.compile(
    rf"^({'|'.join(BRANCH_TYPES)})/([0-9]+-)?[a-z0-9]+(-[a-z0-9]+)*$"
)


def branch_name_is_valid(branch_name: str) -> bool:
    if branch_name == "main":
        return True
    return len(branch_name) <= 50 and BRANCH_PATTERN.match(branch_name) is not None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("branch", nargs="?", help="branch name to check")
    args = parser.parse_args()

    branch_name = args.branch or os.environ.get("GITHUB_HEAD_REF", "")
    if not branch_name:
        print("No branch name supplied and GITHUB_HEAD_REF is not set.")
        return 1
    if not branch_name_is_valid(branch_name):
        print(
            f"Branch name {branch_name!r} is invalid. Expected "
            "<type>/<short-kebab-description> with type one of: "
            + ", ".join(BRANCH_TYPES)
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
