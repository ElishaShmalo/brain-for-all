"""Exercise hook updates in temporary settings files, without starting a host."""
import copy
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import runpy
import tempfile
import unittest

merge = runpy.run_path(str(Path(__file__).with_name("install.py")))["merge_hooks"]


def handler(name, python="python"):
    return {"type": "command", "command": python + " example/" + name + ".py"}


def config(handlers):
    return {"hooks": {"PreToolUse": [{"matcher": "Read", "hooks": handlers}]}}


class HookUpgrade(unittest.TestCase):
    def test_partial_group(self):
        original = config([handler("local"), handler("one")])
        original["personal"] = {"keep": True}
        incoming = config([handler("one", "python3"), handler("two")])
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            target = Path(tmp) / "settings.json"
            target.write_text(json.dumps(original), encoding="utf-8")
            merge(str(target), copy.deepcopy(incoming), False)
            self.assertEqual(json.loads(target.read_bytes()), original)
            merge(str(target), copy.deepcopy(incoming), True)
            first = target.read_bytes()
            merge(str(target), copy.deepcopy(incoming), True)
            self.assertEqual(target.read_bytes(), first)
            installed = json.loads(first)
            self.assertEqual(installed["personal"], original["personal"])
            groups = installed["hooks"]["PreToolUse"]
            self.assertTrue(all(group["matcher"] == "Read" for group in groups))
            self.assertEqual([h for g in groups for h in g["hooks"]],
                             [handler("local"), handler("one", "python3"), handler("two")])
            self.assertEqual(json.loads(next(Path(tmp).glob("settings.json.bak-*")).read_bytes()), original)

    def test_new_group_has_one_copy_per_command(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            target = Path(tmp) / "hooks.json"
            merge(str(target), config([handler("a"), handler("a"), handler("b")]), True)
            self.assertEqual(json.loads(target.read_bytes()), config([handler("a"), handler("b")]))

    def test_same_script_under_different_matchers(self):
        original = config([handler("shared")])
        incoming = config([handler("shared", "python3")])
        incoming["hooks"]["PreToolUse"][0]["matcher"] = "Write"
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            target = Path(tmp) / "hooks.json"
            target.write_text(json.dumps(original), encoding="utf-8")
            merge(str(target), copy.deepcopy(incoming), True)
            first = target.read_bytes()
            groups = json.loads(first)["hooks"]["PreToolUse"]
            self.assertEqual(groups, original["hooks"]["PreToolUse"] + incoming["hooks"]["PreToolUse"])
            merge(str(target), copy.deepcopy(incoming), True)
            self.assertEqual(first, target.read_bytes())

    def test_windows_command_and_wildcard_update(self):
        original = config([dict(handler("local"), commandWindows="py old.py")])
        incoming = config([dict(handler("local"), commandWindows="py new.py")])
        del original["hooks"]["PreToolUse"][0]["matcher"]
        incoming["hooks"]["PreToolUse"][0]["matcher"] = "*"
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            target = Path(tmp) / "hooks.json"
            target.write_text(json.dumps(original), encoding="utf-8")
            merge(str(target), incoming, True)
            groups = json.loads(target.read_bytes())["hooks"]["PreToolUse"]
            self.assertEqual(len(groups), 1)
            self.assertEqual(groups[0]["hooks"], [dict(handler("local"), commandWindows="py new.py")])


    def test_invalid_settings_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "settings.json"
            target.write_bytes(b"{")
            with self.assertRaises(json.JSONDecodeError):
                merge(str(target), config([handler("new")]), True)
            self.assertEqual(target.read_bytes(), b"{")


if __name__ == "__main__":
    unittest.main()
