"""Tests for scripts/validate_skill.py (stdlib unittest, no dependencies)."""

import importlib.util
import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "validate_skill", ROOT / "scripts" / "validate_skill.py"
)
validate_skill = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validate_skill)


def _run_in(root: Path) -> tuple[int, str]:
    err = io.StringIO()
    with mock.patch.object(validate_skill, "_repo_root", return_value=root):
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            code = validate_skill.main()
    return code, err.getvalue()


class DescriptionLengthTest(unittest.TestCase):
    def test_repo_skill_passes(self):
        self.assertEqual(_run_in(ROOT)[0], 0)

    def test_short_description_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "examples", root / "examples")
            (root / "skill.md").write_text(
                "---\nname: sql-optimizer\ndescription: too short\n---\n",
                encoding="utf-8",
            )
            code, err = _run_in(root)
        self.assertEqual(code, 1)
        self.assertIn("description:' must be >= 40 chars (got 9)", err)


if __name__ == "__main__":
    unittest.main()
