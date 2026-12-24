# Tests for core/config.py
import os
import tempfile
import unittest

from core.config import load_config, get, DEFAULTS


class TestConfig(unittest.TestCase):
    def test_defaults_when_file_missing(self):
        cfg = load_config("/nonexistent/definitely/not/here.yaml")
        self.assertEqual(cfg, DEFAULTS)
        self.assertIsNot(cfg, DEFAULTS)  # must be a fresh deep copy

    def test_deep_merge_override(self):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml",
                                         delete=False) as fh:
            fh.write("llm:\n  model: qwen2.5:3b\nassistant:\n  name: Test\n")
            path = fh.name
        try:
            cfg = load_config(path)
            self.assertEqual(cfg["llm"]["model"], "qwen2.5:3b")
            # sibling keys untouched by the merge
            self.assertEqual(cfg["llm"]["host"], DEFAULTS["llm"]["host"])
            self.assertEqual(cfg["llm"]["timeout"], DEFAULTS["llm"]["timeout"])
            self.assertEqual(cfg["assistant"]["name"], "Test")
            self.assertEqual(cfg["assistant"]["language"],
                             DEFAULTS["assistant"]["language"])
        finally:
            os.unlink(path)

    def test_get_dotted(self):
        cfg = {"a": {"b": {"c": 42}}}
        self.assertEqual(get(cfg, "a.b.c"), 42)
        self.assertIsNone(get(cfg, "a.b.x"))
        self.assertEqual(get(cfg, "a.b.x", "dflt"), "dflt")
        self.assertEqual(get(cfg, "missing", 7), 7)
        self.assertIsNone(get({"a": 1}, "a.b"))  # not a dict mid-path


if __name__ == "__main__":
    unittest.main()
