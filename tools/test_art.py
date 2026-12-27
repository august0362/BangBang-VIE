"""tools/art.py: đóng gói ảnh tự làm, chặn ảnh để sai chỗ, và đưa đúng ảnh vào danh mục CDN."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import art  # noqa: E402

try:
    from PIL import Image
except ImportError:
    Image = None


class ProjectArtTest(unittest.TestCase):
    def test_everything_is_packed_and_in_place(self):
        self.assertEqual(art.check(), [])

    def test_client_uses_only_the_shared_module(self):
        for path in (art.CLIENT / "bundles").glob("*.js"):
            self.assertNotIn("bb_icons", path.read_text("utf-8"), path.name)


@unittest.skipIf(Image is None, "No module named 'PIL'")
class PackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        values = dict(ROOT=root, SRC=root / "art_src", OUT=root / "assets/html5/assets/custom",
                      CATALOG=root / "assets/html5/custom_art_catalog.json",
                      CLIENT=root / "client/dist", DATA=root / "client/dist/bundles/art_data.js")
        for name, value in values.items():
            patch = mock.patch.object(art, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.pack = root / "art_src/thu"
        self.pack.mkdir(parents=True)
        art.DATA.parent.mkdir(parents=True)
        self.spec({"tanks": {"1": {"10": ["wave*"]}}})
        self.picture("wave", (255, 0, 0, 255))

    def spec(self, value):
        (self.pack / "pack.json").write_text(json.dumps(value), "utf-8")

    def picture(self, name, color, size=(600, 600)):
        Image.new("RGBA", size, color).save(self.pack / f"{name}.png")

    def run_tool(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(sys, "argv", ["art.py"]):
            return art.main(), out.getvalue()

    def record(self):
        return art.read_catalog()["assets"]["thu/wave.png"]

    def test_changed_picture_gets_a_new_file_name(self):
        self.assertTrue(art.check())
        self.assertEqual(self.run_tool()[0], 0)
        first = self.record()
        self.assertEqual((first["width"], first["height"]), (600, 600))
        self.assertTrue(first["url"].endswith((".webp", ".png")))
        self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(self.record(), first)
        self.picture("wave", (0, 0, 255, 255))
        self.assertIn("ảnh gốc đã đổi", art.check()[0])
        self.assertEqual(self.run_tool()[0], 0)
        self.assertNotEqual(self.record()["url"], first["url"])
        self.assertFalse(art.disk(first).exists())
        self.assertTrue(art.disk(self.record()).is_file())

    def test_file_put_in_the_output_folder_by_hand_is_reported_not_deleted(self):
        self.run_tool()
        foreign = art.OUT / "thu/tay.png"
        foreign.write_bytes(b"x")
        code, text = self.run_tool()
        self.assertEqual(code, 1)
        self.assertIn("thu/tay.png: file thừa", text)
        self.assertTrue(foreign.is_file())

    def test_mistakes_are_named(self):
        self.run_tool()
        (art.CLIENT / "bundles/wrong.png").write_bytes(b"x")
        self.assertIn("client/dist/bundles/wrong.png", art.check()[0])
        (art.CLIENT / "bundles/wrong.png").unlink()
        self.picture("extra", (0, 0, 0, 255), (8, 8))
        self.assertIn("thu/extra.png", art.check()[0])
        self.spec({"tanks": {"1": {"10": ["wave*"]}}, "later": ["extra*"]})
        self.assertEqual(self.run_tool()[0], 0)
        with mock.patch.object(art, "SKIN_BUDGET", 0.00001):
            self.assertIn("tank 1 skin 10 nặng", art.check()[0])
        (self.pack / "Ảnh.png").write_bytes(b"x")
        self.assertIn("tên file", art.check()[0])


class CdnIndexTest(unittest.TestCase):
    def test_every_skin_asks_the_cdn_for_its_own_art(self):
        import build_asset_manifest as manifest
        with mock.patch.object(manifest, "_sha256_file", lambda path: art.sha256(str(path).encode())):  # nhanh, chỉ xét danh sách
            index = manifest.AssetIndexBuilder(art.ROOT).build()["index"]
        catalog = art.read_catalog()
        for tank, skins in catalog["tanks"].items():
            for skin, names in skins.items():
                entry = index["tanks"][tank]
                ids = entry["base"].get(skin) or entry["skins"][skin]
                custom = {index["assets"][i]["url"] for i in ids if art.URL in index["assets"][i]["url"]}
                self.assertEqual(custom, {catalog["assets"][n]["url"] for n in names}, f"{tank}/{skin}")


if __name__ == "__main__":
    unittest.main()
