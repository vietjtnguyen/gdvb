"""Focused model-lint and CLI tests; no third-party packages or browser."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RENDER = ROOT / "gdvb-render"
loader = importlib.machinery.SourceFileLoader("gdvb_render", str(RENDER))
spec = importlib.util.spec_from_loader(loader.name, loader)
module = importlib.util.module_from_spec(spec)
loader.exec_module(module)
Viewer = module.Viewer


def graph():
    return {"nodes": [{"id": "a"}, {"id": "b"}],
            "edges": [{"source": "a", "target": "b"}]}


def fixture(kind):
    model = graph()
    if kind == "warning":
        model["nodes"][0]["classes"] = ["unknown"]
    elif kind == "error":
        model["edges"][0]["target"] = "missing"
    return model


class ValidatorTests(unittest.TestCase):
    def test_minimal_and_empty(self):
        for model in (graph(), {"nodes": [], "edges": []}):
            errors, warnings, _ = Viewer.lint(model)
            self.assertEqual((errors, warnings), ([], []))

    def test_structural_errors(self):
        model = {"nodes": [{"id": "a"}, {"id": "a"}, {}, {"id": []}, None],
                 "edges": [{"source": "x", "target": "y"}, {}, None]}
        errors, warnings, _ = Viewer.lint(model)
        report = "\n".join(errors)
        for message in ("duplicate node id: a", "nodes[2]", "nodes[3]", "nodes[4]",
                        "edges[0] (e0) source references unknown node id: x",
                        "edges[0] (e0) target references unknown node id: y",
                        "edges[1] (e1) missing or invalid source",
                        "edges[1] (e1) missing or invalid target", "edges[2]"):
            self.assertIn(message, report)
        self.assertFalse(warnings)
        for value in (None, [], {}, {"nodes": {}, "edges": []}):
            self.assertTrue(Viewer.lint(value)[0])

    def test_catalogs_and_selectors(self):
        model = graph()
        model["nodes"][0]["classes"] = ["unknown", "unknown"]
        model["edges"][0]["classes"] = ["unknown"]
        model["node_classes"] = [{"id": "node-kind"}, {"id": "node-kind", "hidden": 1}]
        model["edge_classes"] = [{"id": "edge-kind"}]
        model["traversals"] = [{"id": "walk", "rules": [
            {"edge": "edge.edge-kind.bad", "source": "node.wrong",
             "target": "node.node-kind, .missing"}
        ]}]
        model["force_structures"] = [{"id": "force", "emphasize": "edge.typo"}]
        before = json.dumps(model)
        errors, warnings, _ = Viewer.lint(model)
        self.assertFalse(errors)
        self.assertEqual(json.dumps(model), before)
        report = "\n".join(warnings)
        for message in ("undeclared node classes: unknown", "undeclared edge classes: unknown",
                        "duplicate node class id: node-kind", "hidden must be boolean",
                        "undeclared edge class: bad", "undeclared node class: wrong",
                        "undeclared node class: missing", "undeclared edge class: typo"):
            self.assertIn(message, report)
        self.assertEqual(report.count("undeclared node classes: unknown"), 1)

    def test_valid_colorless_and_complex_selectors(self):
        model = graph()
        model["node_classes"] = [{"id": "modifier"}, {"id": "unused"}]
        model["edge_classes"] = [{"id": "some-edge"}]
        model["nodes"][0]["classes"] = ["modifier"]
        model["traversals"] = [{"rules": [
            {"edge": "edge.some-edge", "source": "node.modifier",
             "target": 'node[label = "x, node.not-a-class"]'}
        ]}]
        model["force_structures"] = [{"emphasize": None}]
        self.assertEqual(Viewer.lint(model)[:2], ([], []))

    def test_info(self):
        model = graph()
        model["nodes"].append({"id": "orphan"})
        model["edges"].append({"source": "a", "target": "a", "classes": ["loop", "loop"]})
        model["edge_classes"] = [{"id": "loop"}]
        errors, warnings, info = Viewer.lint(model)
        self.assertEqual((errors, warnings), ([], []))
        for message in ("3 nodes, 2 edges", "1 self-loop edges", "1 orphan nodes",
                        "orphan node: orphan", "edge class loop: 1"):
            self.assertIn(message, info)


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.bundle = Path(cls.tmp.name) / "bundle"
        # Same concatenation as just bundle, without requiring just/black.
        generator = """import argparse
import json
import sys

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", choices=["clean", "warning", "error"], default="clean")
    parser.add_argument("--fail", action="store_true")
    args = parser.parse_args()
    if args.fail:
        sys.exit(7)
    model = {"nodes": [{"id": "a"}, {"id": "b"}], "edges": [{"source": "a", "target": "b"}]}
    if args.kind == "warning":
        model["nodes"][0]["classes"] = ["unknown"]
    if args.kind == "error":
        model["edges"][0]["target"] = "missing"
    print(json.dumps(model))
"""
        cls.bundle.write_text(
            RENDER.read_text(encoding="utf-8").split('\nif __name__ == "__main__":')[0]
            + "\n" + generator + "\n" + (ROOT / "bundle_main.py").read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def invoke(self, bundled, kind, *flags):
        if bundled:
            args = [str(self.bundle), "--kind", kind] + list(flags)
            data = ""
        else:
            args = [str(RENDER)] + list(flags)
            data = json.dumps(fixture(kind))
        return subprocess.run([sys.executable] + args, input=data, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, encoding="utf-8")

    def test_mode_matrix(self):
        modes = [((), (0, 0, 0)), (("--lint",), (0, 0, 1)),
                 (("--strict",), (0, 1, 1)), (("--lint", "--strict"), (0, 1, 1))]
        for bundled in (False, True):
            for flags, codes in modes:
                for kind, code in zip(("clean", "warning", "error"), codes):
                    with self.subTest(bundled=bundled, flags=flags, kind=kind):
                        result = self.invoke(bundled, kind, *flags)
                        self.assertEqual(result.returncode, code, result.stderr)
                        if "--lint" in flags or code:
                            self.assertEqual(result.stdout, "")
                        else:
                            self.assertTrue(result.stdout.startswith("<!doctype html>"))
                        if kind != "clean":
                            self.assertIn("WARN" if kind == "warning" else "ERROR", result.stderr)
                        elif "--lint" not in flags:
                            self.assertNotIn("gdvb-lint:", result.stderr)

    def test_output_and_info(self):
        for bundled in (False, True):
            with self.subTest(bundled=bundled), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "output.html"
                result = self.invoke(bundled, "clean", "--lint", "-o", str(path))
                self.assertEqual(result.returncode, 0)
                self.assertFalse(path.exists())
                path.write_text("existing", encoding="utf-8")
                result = self.invoke(bundled, "warning", "--strict", "-o", str(path))
                self.assertEqual(result.returncode, 1)
                self.assertEqual(path.read_text(encoding="utf-8"), "existing")
                result = self.invoke(bundled, "clean", "--lint", "--verbose")
                self.assertIn("INFO", result.stderr)
                result = self.invoke(bundled, "clean", "--lint")
                self.assertNotIn("INFO", result.stderr)
                result = self.invoke(bundled, "clean", "--verbose")
                self.assertNotIn("INFO", result.stderr)

    def test_file_input_and_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "model.json"
            path.write_text(json.dumps(graph()), encoding="utf-8")
            command = [sys.executable, str(RENDER), str(path), "--lint"]
            self.assertEqual(subprocess.run(command, stdout=subprocess.PIPE,
                                           stderr=subprocess.PIPE).returncode, 0)
            path.write_text("{", encoding="utf-8")
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            path.write_text("{}", encoding="utf-8")
            self.assertEqual(subprocess.run(command, stdout=subprocess.PIPE,
                                           stderr=subprocess.PIPE).returncode, 1)

    def test_bundle_help_and_generator_failure(self):
        result = subprocess.run([sys.executable, str(self.bundle), "--help"],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        self.assertEqual(result.returncode, 0)
        for flag in ("--kind", "--lint", "--strict", "--verbose"):
            self.assertIn(flag, result.stdout)
        result = subprocess.run([sys.executable, str(self.bundle), "--fail", "--lint"],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()
