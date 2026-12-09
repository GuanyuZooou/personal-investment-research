import json
import unittest
from hashlib import sha256
from uuid import uuid4
from zipfile import ZipFile

from stock_research.platform import release_preview


SCREENSHOT = "stock_research/docs/platform/media/plan-comparison.png"
VIDEO = "stock_research/docs/platform/media/plan-comparison-demo.mp4"
CHART = "stock_research/docs/platform/media/historical-walk-forward.png"


class ReleasePreviewTests(unittest.TestCase):
    def test_bilingual_readmes_lead_with_the_problem_and_offer_the_same_media(self):
        for readme, opening_question in (
            (release_preview.ROOT_README, "Can I test an investment idea before putting real money behind it?"),
            (release_preview.ROOT_README_ZH, "投入真金白银之前，我能先检验一下这个投资想法吗？"),
        ):
            intro, _, details = readme.partition("\n## ")
            self.assertLess(intro.index(opening_question), intro.index(f"]({VIDEO}?raw=true)"))
            self.assertIn(f"]({SCREENSHOT})", intro)
            self.assertIn(f"]({CHART})", details)

    def test_archive_contains_only_allowlisted_files_and_rebuilds_byte_for_byte(self):
        runtime = release_preview.PACKAGE / ".runtime"
        runtime.mkdir(exist_ok=True)
        first = runtime / f"release-preview-test-{uuid4().hex}.zip"
        second = runtime / f"release-preview-test-{uuid4().hex}.zip"
        self.addCleanup(first.unlink, missing_ok=True)
        self.addCleanup(second.unlink, missing_ok=True)

        manifest = release_preview.build_release_preview(first)
        with ZipFile(first) as archive:
            expected = {f"stock_research/{path}" for path in release_preview.PUBLIC_FILES}
            root_members = {"README.md", "README.zh-CN.md", "LICENSE", ".gitignore", "RELEASE_MANIFEST.json"}
            self.assertEqual(set(archive.namelist()), expected | root_members)
            self.assertEqual(len(manifest["files"]), manifest["file_count"])
            self.assertEqual(json.loads(archive.read("RELEASE_MANIFEST.json")), manifest)
            for entry in manifest["files"]:
                data = archive.read(entry["path"])
                self.assertEqual(sha256(data).hexdigest(), entry["sha256"])
                self.assertEqual(len(data), entry["bytes"])

            english = archive.read("README.md").decode("utf-8")
            chinese = archive.read("README.zh-CN.md").decode("utf-8")
            self.assertEqual(archive.read(SCREENSHOT)[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(archive.read(VIDEO)[4:8], b"ftyp")
            self.assertEqual(archive.read(CHART)[:8], b"\x89PNG\r\n\x1a\n")
            self.assertIn("[简体中文](README.zh-CN.md)", english)
            self.assertIn("[English](README.md)", chinese)
            self.assertIn("[MIT License](LICENSE)", english)
            self.assertIn("[MIT 许可证](LICENSE)", chinese)
            english_commands = [line for line in english.splitlines() if line.startswith("python -B ")]
            chinese_commands = [line for line in chinese.splitlines() if line.startswith("python -B ")]
            self.assertEqual(english_commands, chinese_commands)
            self.assertTrue(any(" compare-plan " in command for command in english_commands))
            self.assertTrue(archive.read("LICENSE").startswith(b"MIT License\n\nCopyright (c) 2026 GuanyuZooou\n"))

        release_preview.build_release_preview(second)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        with self.assertRaises(FileExistsError):
            release_preview.build_release_preview(first)


if __name__ == "__main__":
    unittest.main()
