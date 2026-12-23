import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from reader import DocumentReader


class ReaderTests(unittest.TestCase):
    def test_scan_is_unknown_without_explicit_local_ocr(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory).resolve()
            materials = folder / "documents"
            materials.mkdir()
            Image.new("RGB", (100, 100), "white").save(materials / "page.png")
            with DocumentReader(materials, cache_dir=folder / "cache") as reader:
                result = reader.read("D01", [1])
                self.assertEqual(result["needs_ocr"], [1])
                self.assertEqual(result["lines"], [])
                self.assertFalse(reader.validate("D01", ["D01:L1.1"], "invented")["accepted"])
                with self.assertRaises(ValueError):
                    reader.read("../page.png", [1])


if __name__ == "__main__":
    unittest.main()
