# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise tag validation and release order without touching Git refs."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.version import check_tag, precedence, release_tag


class VersionTests(unittest.TestCase):
    def test_tag_prefix_and_prereleases(self):
        for value in ("0.3.0", "1.2.3-rc.1", "2.0.0-alpha-beta.0", "2.4.7-00x"):
            self.assertEqual(release_tag(value + "\n"), "v" + value)
        for value in ("v0.3.0", "0.3", "00.3.0", "1.02.0", "1.0.03", "1.2.3-",
                      "1.0.0-rc.01", "1.2.3-a..b", "1.2.3-rc_1", "1.2.3+build.1",
                      "1.0.0\n2.0.0", "0.3.0 ", "1.2.3-β"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                release_tag(value)

    def test_semver_order(self):
        versions = ["0.2.9", "0.2.10", "0.3.0", "1.0.0-alpha", "1.0.0-alpha.1",
                    "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11",
                    "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0", "2.0.0"]
        for lower, higher in zip(versions, versions[1:]):
            self.assertLess(precedence(lower), precedence(higher))

    def test_release_push_checks_the_declared_version_and_other_tags(self):
        check_tag("v0.3.0", "v0.3.0", ["v0.3.0", "v0.3.0-rc.1", "vendor"])
        with self.assertRaisesRegex(ValueError, "Expected"):
            check_tag("v0.4.0", "v0.3.0", [])
        with self.assertRaisesRegex(ValueError, "must follow"):
            check_tag("v0.3.0-rc.1", "v0.3.0-rc.1", ["v0.3.0"])
