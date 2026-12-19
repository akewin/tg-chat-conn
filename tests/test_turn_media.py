"""Mídia fictícia. Sem captura de janelas do usuário ou envio externo."""
import io
import base64
import tempfile
import unittest
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from PIL import Image
from bot.turn_feed import INTERVAL, show, visible
from core.desktop_rpc import DesktopError
from core.turn_media import public_photos, jpeg, photo_inputs


class Visuals(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = self.home / "project"
        self.project.mkdir()
        image = Image.new("RGBA", (32, 32), (45, 19, 224, 140))
        self.out = self.project / "sample.png"
        image.save(self.out)
        self.photo = jpeg(self.out.read_bytes())

    def test_read_only_explicit_public_references(self):
        outside = self.home / "unrelated.png"
        outside.write_bytes(self.out.read_bytes())
        generated = self.home / "generated_images" / "test" / "1.png"
        generated.parent.mkdir(parents=True)
        generated.write_bytes(self.out.read_bytes())
        turn = dict(items=[dict(type="agentMessage", text="![preview](sample.png) ![x](../unrelated.png)"),
            dict(type="imageGeneration", savedPath=str(generated), status="completed"),
            dict(type="imageGeneration", savedPath=str(outside), status="completed"),
            dict(type="imageView", path=str(outside)),
            dict(type="mcpToolCall", result=dict(content=[dict(type="image",data="secret")])),
            dict(type="userMessage", content=photo_inputs((self.photo,)))])
        def read(**kw):
            return [name for name, _ in public_photos(turn, self.project, self.home, "test", **kw)]
        self.assertEqual(read(), ["Codex", "Codex", "Você"])
        self.assertEqual(read(include_user=False), ["Codex","Codex"])

    def test_batch_limits_and_unsupported_data(self):
        with self.assertRaises(DesktopError):
            photo_inputs((self.photo,)*11)
        with self.assertRaises(DesktopError):
            photo_inputs((b"fake",))
        self.assertEqual(Image.open(io.BytesIO(self.photo)).format, "JPEG")


class Feed(unittest.IsolatedAsyncioTestCase):
    async def test_interleaved_artifacts_and_original_interactive_page(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        folder = root / ".codex-artifacts"
        folder.mkdir()
        html = b"<html><button onclick='this.remove()'>click</button></html>"
        (folder / "app.html").write_bytes(html)
        photo = io.BytesIO()
        Image.new("RGB", (12,12), "blue").save(photo, "PNG")
        with zipfile.ZipFile(folder / "images.zip", "w") as archive:
            archive.writestr("screen.png", photo.getvalue())
        other = Path.home()/".codex"/"visualizations"/"2026"/"12"/"18"/"other"/"screen.png"
        text = ("Antes\n\ue200visualize\ue202" + json.dumps(dict(path=".codex-artifacts/app.html",mode="wide"))
                + "\ue201\n[Pacote](.codex-artifacts/images.zip)\nMeio\n![Tela](" + other.as_posix() + ")\nDepois")
        log = []
        async def post(text, **kw):
            log.append(text.splitlines()[-1])
        async def document(**kw):
            self.assertTrue(kw["protect_content"])
            self.assertEqual(kw["message_thread_id"], 55)
            if kw["filename"] == "app.html":
                self.assertEqual(kw["document"], html)
            log.append(kw["filename"])
            return NS(chat_id=-1, message_thread_id=55)
        async def publish(room, frames, label):
            log.append(frames[0][0])
        room = NS(row=dict(folder=str(root)), tid="test", number=55, validate=lambda:None, post=post,
                  forum=NS(chat=-1,guard=AsyncMock(),bot=NS(send_document=document)))
        sent = set()
        with patch("bot.turn_feed.preview", AsyncMock(return_value=[b"preview"])), patch("bot.turn_feed.publish",publish):
            for _ in range(2):
                await show(room, [dict(type="agentMessage",text=text)], sent)
        self.assertEqual(log, ["Antes","Prévia","app.html","images.zip","Meio","Tela","Depois"])

    async def test_user_paths_and_unrelated_files_are_not_attached(self):
        from bot.turn_feed import parts
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        root = home / "project"
        root.mkdir()
        (root / "report.html").write_text("example")
        (home / "secret.html").write_text("secret")
        items = [dict(type="userMessage", content=[dict(type="text",text="[doc](report.html)")]),
                 dict(type="agentMessage", text="[outside](../secret.html)\n[remote](https://example.com/test.html)")]
        self.assertTrue(all(k.startswith("t") for k,v in parts(items, root, home, "test")))

    async def test_automatic_grouping_in_order_and_no_replay(self):
        self.assertEqual(INTERVAL, 5)
        room = NS(row=dict(folder=str(Path.cwd()),desktop=True), tid="fixture", post=AsyncMock())
        def frame(color):
            image = io.BytesIO()
            Image.new("RGB",(64,64),color).save(image,"PNG")
            return dict(type="image",mimeType="image/png",data=base64.b64encode(image.getvalue()).decode())
        visual = dict(type="mcpToolCall",status="completed",server="cua_repl",tool="js",
                      arguments=dict(code="private"),result=dict(content=[
                          dict(type="text",text="private"),frame("red"),frame("blue")]))
        self.assertIsNone(visible(dict(visual,server="other")))
        self.assertIsNone(visible(dict(visual,status="failed")))
        self.assertIsNone(visible(dict(type="reasoning",text="private")))
        self.assertNotIn("private", str(visible(visual)))
        first = visible(dict(type="agentMessage",text="Antes"))
        last = visible(dict(type="agentMessage",text="Depois"))
        sent = set()
        with patch("bot.turn_feed.publish", new_callable=AsyncMock) as media:
            await show(room, [first,visible(visual)], sent)
            self.assertEqual(room.post.await_count,1)
            media.assert_awaited_once()
            self.assertEqual(len(media.await_args.args[1]),2)
            await show(room, [first,visible(visual),last], set(sent))
            self.assertEqual(room.post.await_count,2)
            self.assertIn("Depois",room.post.await_args.args[0])
            media.assert_awaited_once()
