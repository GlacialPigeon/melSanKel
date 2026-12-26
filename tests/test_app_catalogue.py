"""Guard against catalogue registry-sync being accidentally commented out."""
import ast
import unittest
from pathlib import Path


class TestAppCatalogueLink(unittest.TestCase):
    def test_render_calls_persistent_registry_sync(self):
        path = Path(__file__).resolve().parents[1] / "src" / "catalogue.py"
        module = ast.parse(path.read_text(encoding="utf-8"))
        render = next(node for node in module.body
                      if isinstance(node, ast.FunctionDef) and node.name == "render")
        actual_calls = [
            node for node in ast.walk(render)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "sync_app_registry"
        ]
        self.assertEqual(len(actual_calls), 1)


if __name__ == "__main__":
    unittest.main()
