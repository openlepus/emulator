# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Inventory(unittest.TestCase):
    def test_immutable_archives_have_source_notices(self):
        notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text()
        lines = (ROOT / "sources/qemu.sha256").read_text().splitlines()
        self.assertTrue(lines)
        for line in lines:
            match = re.fullmatch(
                r"[a-f0-9]{64}  https://codeload\.github\.com/([\w.-]+/[\w.-]+)/tar\.gz/([a-f0-9]{40})",
                line,
            )
            self.assertIsNotNone(match, line)
            project, revision = match.groups()
            self.assertRegex(notices, rf"github\.com/{re.escape(project)}/(?:tree|blob)/{revision}")

    def test_device_patch_scope_and_provenance(self):
        patches = list((ROOT / "patches/mediatek").glob("*.patch"))
        self.assertTrue(patches)
        for path in patches:
            text = path.read_text()
            header = text.partition("diff --git ")[0]
            self.assertIn("SPDX-License-Identifier: GPL-2.0-or-later", header.splitlines())
            self.assertRegex(header, r"OpenLepus contributors on \d{4}-\d{2}-\d{2}")
            files = [line for line in text.splitlines() if line.startswith("diff --git ")]
            self.assertTrue(files)
            for line in files:
                self.assertRegex(line, r"^diff --git a/(hw/arm/filogic/[\w.]+) b/\1$")


if __name__ == "__main__":
    unittest.main()
