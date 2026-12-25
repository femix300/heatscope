import importlib.util
import sys
from pathlib import Path
from types import ModuleType

TOOLS_DIR = Path(__file__).resolve().parents[3] / "tools"


def load_tool(name: str) -> ModuleType:
    sys.path.insert(0, str(TOOLS_DIR))
    try:
        spec = importlib.util.spec_from_file_location(name, TOOLS_DIR / f"{name}.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(TOOLS_DIR))


def test_branch_names_follow_the_workflow_convention() -> None:
    check_branch_name = load_tool("check_branch_name")
    assert check_branch_name.branch_name_is_valid("feature/backend-foundation")
    assert check_branch_name.branch_name_is_valid("fix/42-retry-duplicate-results")
    assert check_branch_name.branch_name_is_valid("main")
    assert not check_branch_name.branch_name_is_valid("peter-branch")
    assert not check_branch_name.branch_name_is_valid("feature/HeatScope_Auth")


def test_commit_messages_follow_the_workflow_convention() -> None:
    check_commit_message = load_tool("check_commit_message")
    valid = "feat(core): add settings and error catalogue\n\nBody explains why.\n"
    assert check_commit_message.validate_commit_message(valid) == []
    assert check_commit_message.validate_commit_message("update stuff")
    assert check_commit_message.validate_commit_message("feat(core): Add settings.")


def test_emoji_detection_finds_emoji_characters() -> None:
    check_no_emoji = load_tool("check_no_emoji")
    assert check_no_emoji.find_emoji("plain text") == []
    assert check_no_emoji.find_emoji("status \U0001f525") == [(1, "\U0001f525")]
