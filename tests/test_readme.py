import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")


class TestReadme(unittest.TestCase):
    def test_sections_are_in_order(self):
        headings = re.findall(r"^## (\d\. .+)$", README, re.M)
        self.assertEqual(
            [h.split(". ", 1)[0] for h in headings], ["1", "2", "3", "4", "5", "6"], headings
        )

    def test_file_guide_covers_code_rules_dashboards_and_scripts(self):
        patterns = (
            "src/proxmox_mon/*.py", "deploy/**/*.*", "scripts/**/*.*", "config/*",
            "prometheus/rules/*.yml", "grafana/dashboards/*.json", "tests/fixtures/**/*.prom",
        )
        guide = README[README.index("## 3."):README.index("## 4.")]
        for pattern in patterns:
            for path in REPO_ROOT.glob(pattern):
                if "__pycache__" not in path.parts:
                    self.assertTrue(
                        re.search(rf"[`/]{re.escape(path.name)}`", guide), f"README file guide misses {path.name}"
                    )


if __name__ == "__main__":
    unittest.main()
