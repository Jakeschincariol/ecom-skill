import ast
import json
import os
import re
import unittest

from _load import ROOT

SKILLS = ["ecom-scout", "ecom-spy", "ecom-source", "ecom-build", "ecom-growth", "ecom-price",
          "ecom-copy", "ecom-ads", "ecom-support", "ecom-ship", "ecom-books"]
ABOUT = ("11 Claude skills that find a viral store, reverse engineer it and launch your own version.")
# skills that can lead to money moving carry the safety rule
MONEY_PATH = ["ecom-source", "ecom-build", "ecom-ads", "ecom-growth", "ecom-support", "ecom-books"]
REPO = "https://github.com/Jakeschincariol/ecom-skill"


def frontmatter(path):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    return (m.group(1) if m else ""), text


def flat(text):
    return " ".join(text.lower().split())


def every_text_file(skip_self=False):
    me = os.path.abspath(__file__)
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for f in files:
            path = os.path.join(base, f)
            if skip_self and os.path.abspath(path) == me:
                continue
            if f.endswith((".md", ".py", ".json", ".csv", ".txt", ".html", ".svg")) or f == "LICENSE":
                yield path


def tools():
    for s in SKILLS:
        for f in sorted(os.listdir(os.path.join(ROOT, s))):
            if f.endswith(".py"):
                yield s, os.path.join(ROOT, s, f)


class Repo(unittest.TestCase):
    def test_eleven_skill_folders_at_the_root(self):
        found = sorted(d for d in os.listdir(ROOT)
                       if os.path.isfile(os.path.join(ROOT, d, "SKILL.md")))
        self.assertEqual(found, sorted(SKILLS))

    def test_nothing_else_at_the_root(self):
        root = sorted(d for d in os.listdir(ROOT)
                      if not d.startswith(".git") and d not in (".DS_Store",))
        self.assertEqual(root, sorted([".claude-plugin", "LICENSE", "README.md", "tests"] + SKILLS))

    def test_frontmatter_name_and_description(self):
        for s in SKILLS:
            fm, text = frontmatter(os.path.join(ROOT, s, "SKILL.md"))
            self.assertIn("name: %s\n" % s, fm + "\n", s)
            self.assertRegex(fm, r"description: ", s)
            self.assertGreater(len(fm), 200, "%s description is too thin" % s)
            self.assertGreater(len(text.splitlines()), 60, s)

    def test_every_skill_has_one_tool_it_names(self):
        for s in SKILLS:
            py = [f for f in os.listdir(os.path.join(ROOT, s)) if f.endswith(".py")]
            self.assertEqual(len(py), 1, s)
            _, text = frontmatter(os.path.join(ROOT, s, "SKILL.md"))
            self.assertIn('${CLAUDE_SKILL_DIR}/%s' % py[0], text, s)

    def test_action_skills_wait_for_a_yes(self):
        for s in MONEY_PATH:
            _, text = frontmatter(os.path.join(ROOT, s, "SKILL.md"))
            self.assertIn("yes", flat(text), s)
        for s in ("ecom-source", "ecom-books"):
            _, text = frontmatter(os.path.join(ROOT, s, "SKILL.md"))
            self.assertIn("not financial advice", flat(text), s)

    def test_the_site_builder_is_clean_room(self):
        _, text = frontmatter(os.path.join(ROOT, "ecom-build", "SKILL.md"))
        low = flat(text)
        for word in ("sweep", "logo", "photos", "reviews"):
            self.assertIn(word, low, word)

    def test_posthog_is_never_called_completely_free(self):
        for path in every_text_file(skip_self=True):
            with open(path, encoding="utf-8", errors="replace") as fh:
                low = flat(fh.read())
            for m in re.finditer(r"posthog[^.]{0,60}completely free|completely free[^.]{0,60}posthog", low):
                self.fail("%s: %s" % (path, m.group(0)))

    def test_tools_are_standard_library_only(self):
        stdlib = {"__future__", "argparse", "csv", "datetime", "hashlib", "html", "importlib", "io", "json",
                  "math", "os", "re", "shutil", "statistics", "string", "sys", "tempfile", "textwrap", "time",
                  "unicodedata", "urllib", "zoneinfo", "collections", "functools", "itertools", "typing",
                  "pathlib", "random", "decimal", "fractions", "copy", "html.parser", "email", "gzip", "zlib",
                  "calendar", "dataclasses", "enum", "glob", "uuid", "socket", "ssl", "http", "locale",
                  "operator", "bisect", "contextlib", "traceback", "warnings", "xml", "base64", "struct",
                  "difflib", "fnmatch", "numbers"}
        for s, path in tools():
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), path)
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module]
                for n in names:
                    self.assertIn(n.split(".")[0], stdlib, "%s imports %s" % (path, n))

    def test_tools_parse_as_python_3_8(self):
        for s, path in tools():
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            ast.parse(src, path, feature_version=(3, 8))
            self.assertNotIn(".removeprefix(", src, path)
            self.assertNotIn(".removesuffix(", src, path)

    def test_network_goes_through_one_door(self):
        for s, path in tools():
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            if "urlopen" in src:
                self.assertIn("def http_get(", src, path)
                self.assertEqual(src.count("urlopen("), 1, "%s: one urlopen, inside http_get" % path)
                self.assertIn("ecom-skill/1.0", src, path)

    def test_plugin_manifest_points_at_the_root_skills(self):
        with open(os.path.join(ROOT, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
            plugin = json.load(fh)
        self.assertEqual(plugin["name"], "ecom-skill")
        self.assertEqual(plugin["skills"], "./")
        self.assertEqual(plugin["description"], ABOUT)
        self.assertEqual(plugin["repository"], REPO)
        with open(os.path.join(ROOT, ".claude-plugin", "marketplace.json"), encoding="utf-8") as fh:
            market = json.load(fh)
        self.assertEqual(market["name"], "ecom-skill")
        self.assertEqual(market["plugins"][0]["name"], "ecom-skill")
        self.assertEqual(market["plugins"][0]["source"], "./")

    def test_example_json_files_parse(self):
        for path in every_text_file():
            if path.endswith(".json"):
                with open(path, encoding="utf-8") as fh:
                    json.load(fh)

    def test_readme_carries_the_reel_copy(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = " ".join(fh.read().split())
        self.assertTrue(readme.startswith("# The Ecom skill"))
        for line in (ABOUT,
                     REPO + " install skill",
                     "/plugin marketplace add Jakeschincariol/ecom-skill",
                     "/plugin install ecom-skill@ecom-skill",
                     "## Fine print",
                     "Not financial advice",
                     "not affiliated"):
            self.assertIn(line, readme)
        for s in SKILLS:
            self.assertIn("/" + s, readme, s)
            self.assertIn(s + "/", readme, s)

    def test_no_secrets_or_local_paths(self):
        bad = [re.compile(r"/Users/[a-z]"), re.compile(r"sk-ant-"), re.compile(r"gh[po]_[A-Za-z0-9]{20,}"),
               re.compile(r"jakeschincariol@"), re.compile(r"claude-501")]
        for path in every_text_file(skip_self=True):
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            for rx in bad:
                self.assertIsNone(rx.search(text), "%s matches %s" % (path, rx.pattern))

    def test_the_reel_story_is_labelled_example_data(self):
        # the reel's stores (Lumora, Goldhour, Brightway) are invented; anywhere they appear, say so
        for path in every_text_file(skip_self=True):
            if "/tests/" in path:
                continue
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            if any(w in text for w in ("Lumora", "Goldhour", "Brightway")):
                self.assertIn("example", text.lower(), path)


if __name__ == "__main__":
    unittest.main()
