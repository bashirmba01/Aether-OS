# Tests for core/skills.py (plugin loader)
import os
import unittest

from core.skills import load_skills, skills_as_tools

PROJECT_SKILLS = os.path.join(os.path.dirname(__file__), "..", "skills")


class TestSkills(unittest.TestCase):
    def test_project_skills_load(self):
        skills = load_skills(PROJECT_SKILLS)
        self.assertIn("hello", skills)
        self.assertIn("calculate", skills)

    def test_hello_run(self):
        skills = load_skills(PROJECT_SKILLS)
        out = skills["hello"]["run"]({"name": "Ali"})
        self.assertIn("Ali", out)
        out2 = skills["hello"]["run"]({})
        self.assertIn("Hello", out2)

    def test_calculate_run(self):
        skills = load_skills(PROJECT_SKILLS)
        out = skills["calculate"]["run"]({"expression": "(12+8)/4"})
        self.assertEqual(out.strip(), "5")

    def test_skills_as_tools(self):
        skills = load_skills(PROJECT_SKILLS)
        tools = skills_as_tools(skills)
        names = {t["name"] for t in tools}
        self.assertIn("hello", names)
        self.assertIn("calculate", names)
        for t in tools:
            self.assertIn("description", t)
            self.assertIn("args", t)

    def test_broken_skill_skipped(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "good.py"), "w") as fh:
                fh.write(
                    "def register():\n"
                    "    return {'name': 'good', 'description': 'ok',\n"
                    "            'args': {}, 'run': lambda a: 'fine'}\n"
                )
            with open(os.path.join(tmp, "broken.py"), "w") as fh:
                fh.write("raise RuntimeError('boom at import')\n")
            with open(os.path.join(tmp, "noregister.py"), "w") as fh:
                fh.write("X = 1\n")
            skills = load_skills(tmp)
        self.assertIn("good", skills)
        self.assertNotIn("broken", skills)
        self.assertNotIn("noregister", skills)
        self.assertEqual(skills["good"]["run"]({}), "fine")


if __name__ == "__main__":
    unittest.main()
