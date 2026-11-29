import copy
import io
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import wave

from meeting_notes import audio, discord, minutes, siwc


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class MinutesTests(unittest.TestCase):
    def setUp(self):
        self.transcript = minutes.read_json(EXAMPLES / "transcript.json")
        self.summary = minutes.read_json(EXAMPLES / "minutes.json")

    def test_renders_grounded_notes_and_unknown_deadline(self):
        text = minutes.render(self.transcript, self.summary, "ミートアップ")
        self.assertNotIn("**発表**", text)
        self.assertIn("担当 佐藤、期限 12月4日", text)
        self.assertIn("担当 未確認、期限 未確認", text)
        self.assertIn("［00:12.0–00:20.0］", text)

    def test_presentation_requires_the_named_presenter_in_the_quote(self):
        introduction = "袖山さんのミニ発表は、AIへの依頼の工夫です。"
        self.transcript["segments"].append({"id": 4, "start": 20, "end": 27, "text": introduction})
        presentation = {"text": "AIへの依頼の工夫", "presenter": "袖山さん", "evidence_id": 4,
                        "evidence_quote": introduction}
        self.summary["presentations"] = [presentation]
        rendered = minutes.render(self.transcript, self.summary, "ミートアップ")
        self.assertIn("**発表**\n- AIへの依頼の工夫（発表者 袖山さん） ［00:20.0–00:27.0］", rendered)
        presentation["presenter"] = "別の人"
        with self.assertRaisesRegex(ValueError, "発表者の名前が根拠引用にありません"):
            minutes.render(self.transcript, self.summary, "ミートアップ")

    def test_refuses_wrong_reference_or_invented_owner(self):
        for updated in ({"evidence_id": 2}, {"owner": "架空の担当者"}, {"due": "null"}):
            with self.subTest(updated=updated):
                changed = copy.deepcopy(self.summary)
                changed["todos"][0].update(updated)
                with self.assertRaisesRegex(ValueError, "根拠|有効な文字列"):
                    minutes.render(self.transcript, changed, "ミートアップ")


class AudioTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("ffmpeg"), "Mac と ffmpeg が必要")
    def test_background_recording_holds_lease_and_finalizes_wav(self):
        from meeting_notes import recording

        def capture(path, device, *, seconds, progress):
            limit = ["-t", str(seconds)] if seconds is not None else []
            return ["ffmpeg", "-hide_banner", "-nostats", "-stats_period", "0.1",
                    "-progress", str(progress), "-re", "-f", "lavfi", "-i", "sine",
                    *limit, *audio.PCM, str(path)]

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.object(audio, "record_command", side_effect=capture):
                started = recording.start(root, "0")
                try:
                    self.assertEqual(recording.status(root), started)
                    with self.assertRaisesRegex(ValueError, "すでに録音中"):
                        recording.start(root, "0")
                finally:
                    stopped = recording.stop(root)
            self.assertEqual(stopped["status"], "stopped")
            self.assertGreater(stopped["seconds"], 0)
            self.assertEqual(recording.stop(root), stopped)
            self.assertTrue(Path(stopped["wav"]).is_file())

    def test_speechcpp_receives_overlapping_clips_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            model, local = root / "model.gguf", root / "local.wav"
            model.touch()
            with wave.open(str(local), "wb") as stream:
                stream.setparams((1, 2, audio.SAMPLE_RATE, 0, "NONE", "not compressed"))
                stream.writeframes(b"\0\0" * (audio.SAMPLE_RATE * 14))

            def local_process(command, **_):
                if command[0] == "ffmpeg":
                    shutil.copyfile(local, command[-1])
                    return subprocess.CompletedProcess(command, 0)
                self.assertEqual(command[1:7], [
                    "asr", str(model.resolve()), "--format", "json", "--device", "cpu",
                ])
                result = [
                    json.dumps({"file": name, "text": f"発言{index}", "stop": "complete"})
                    for index, name in enumerate(command[7:], 1)
                ]
                return subprocess.CompletedProcess(command, 0, "\n".join(result))

            with patch.object(audio.subprocess, "run", side_effect=local_process) as process:
                transcript = audio.transcribe(local, "speechcpp", model, "cpu")
            self.assertEqual(process.call_count, 2)
            self.assertEqual(
                [(part["start"], part["end"]) for part in transcript["segments"]],
                [(0, 8), (6, 14)],
            )


class DiscordTests(unittest.TestCase):
    channel = "100000000000000001"
    guild = "100000000000000002"
    message = "100000000000000003"
    url = "https://discord.com/api/webhooks/100000000000000004/example-placeholder"

    @unittest.skipUnless(sys.platform == "darwin", "Mac のバックグラウンド処理を検証")
    def test_automation_posts_verified_summary_and_stops_on_invalid_evidence(self):
        from meeting_notes import automation

        transcript = minutes.read_json(EXAMPLES / "transcript.json")
        summary = minutes.read_json(EXAMPLES / "minutes.json")
        invalid = copy.deepcopy(summary)
        invalid["todos"][0]["owner"] = "発言にない担当"
        details = {"provider": "claude", "title": "架空の会議", "channel_id": self.channel, "seconds": None}
        draft = minutes.render(transcript, summary, details["title"]).strip()
        message = {"channel_id": self.channel, "id": self.message, "content": draft}
        metadata = {"type": 1, "guild_id": self.guild, "channel_id": self.channel}

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            job = {"source": str(directory / "recording.wav"), "webhook": self.url, "details": details}
            with patch.object(automation.audio, "transcribe", return_value=transcript), \
                 patch.object(automation.agents, "summarize", return_value=summary), \
                 patch.object(discord.http, "read_json", side_effect=[metadata, message, message]) as network:
                result = automation.run_job(directory, job)
            self.assertEqual(result["status"], "posted")
            self.assertEqual(network.call_count, 3)
            self.assertEqual(minutes.read_json(directory / "post.receipt.json")["status"], "verified")
            self.assertNotIn(self.url, (directory / automation.STATE).read_text(encoding="utf-8"))

            failed = directory / "invalid"
            failed.mkdir()
            with patch.object(automation.audio, "transcribe", return_value=transcript), \
                 patch.object(automation.agents, "summarize", return_value=invalid), \
                 patch.object(discord.http, "read_json") as network:
                result = automation.run_job(failed, job)
            self.assertEqual(result["status"], "failed")
            network.assert_not_called()

    def test_verifies_post_and_does_not_send_twice(self):
        text = "検証用議事録"

        def request(url, **kwargs):
            if kwargs.get("data") is not None:
                self.assertTrue(url.endswith("?wait=true"))
                self.assertEqual(json.loads(kwargs["data"]), {"content": text, "allowed_mentions": {"parse": []}})
                return {"channel_id": self.channel, "id": self.message}
            if url.endswith(self.message):
                return {"channel_id": self.channel, "id": self.message, "content": text}
            return {"channel_id": self.channel, "guild_id": self.guild, "type": 1}

        with tempfile.TemporaryDirectory() as directory:
            draft, receipt = Path(directory) / "draft.md", Path(directory) / "post.json"
            draft.write_text(text, encoding="utf-8")
            with patch.dict("os.environ", {"DISCORD_WEBHOOK_URL": self.url}), \
                 patch.object(discord.http, "read_json", side_effect=request) as network:
                first = discord.post(draft, self.channel, receipt)
                self.assertEqual(discord.post(draft, self.channel, receipt), first)
                self.assertEqual(sum("data" in call.kwargs for call in network.call_args_list), 1)
            self.assertEqual(json.loads(receipt.read_text())["status"], "verified")

    def test_refuses_other_channel_before_sending(self):
        with tempfile.TemporaryDirectory() as directory:
            draft, receipt = Path(directory) / "draft.md", Path(directory) / "post.json"
            draft.write_text("検証用議事録", encoding="utf-8")
            with patch.dict("os.environ", {"DISCORD_WEBHOOK_URL": self.url}), \
                 patch.object(discord.http, "read_json",
                              return_value={"channel_id": self.guild, "guild_id": self.guild, "type": 1}) as network:
                with self.assertRaisesRegex(ValueError, "宛先"):
                    discord.post(draft, self.channel, receipt)
                self.assertEqual(network.call_count, 1)
            self.assertFalse(receipt.exists())

    def test_unknown_delivery_cannot_send_again(self):
        with tempfile.TemporaryDirectory() as directory:
            draft, receipt = Path(directory) / "draft.md", Path(directory) / "post.json"
            draft.write_text("検証用議事録", encoding="utf-8")
            before = {"channel_id": self.channel, "guild_id": self.guild, "type": 1}
            with patch.dict("os.environ", {"DISCORD_WEBHOOK_URL": self.url}), \
                 patch.object(discord.http, "read_json", side_effect=[before, RuntimeError("通信断"), before]) as net:
                with self.assertRaisesRegex(RuntimeError, "通信断"):
                    discord.post(draft, self.channel, receipt)
                with self.assertRaisesRegex(ValueError, "送信結果が不明"):
                    discord.post(draft, self.channel, receipt)
                self.assertEqual(sum("data" in call.kwargs for call in net.call_args_list), 1)


class ChatGPTTests(unittest.TestCase):
    def test_requires_terminal_completion_event(self):
        delta = b'data: {"type":"response.output_text.delta","delta":"summary"}\n\n'
        stop = b'data: {"type":"response.completed"}\n\n'
        self.assertEqual(siwc.completed_text(io.BytesIO(delta + stop)), "summary")
        with self.assertRaisesRegex(RuntimeError, "完了済み"):
            siwc.completed_text(io.BytesIO(delta))

    @unittest.skipUnless(importlib.util.find_spec("jwt") and importlib.util.find_spec("cryptography"), "ChatGPTの依存が未導入")
    def test_oauth_uses_pkce_and_checks_the_granted_scope(self):
        from urllib.parse import parse_qs
        from cryptography.hazmat.primitives.asymmetric import rsa
        import jwt

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        client = "oaiapp_test_fixture"
        wire = {}

        def callback(parameters, state):
            self.assertEqual(parameters["client_id"], siwc.NEW_CLIENT)
            self.assertEqual(parameters["state"], state)
            self.assertEqual(parameters["code_challenge_method"], "S256")
            self.assertTrue(parameters["ext_agent_host_id"].startswith("urn:uuid:"))
            wire.update(parameters)
            return {"client_id": [client], "code": ["test-code"]}, "http://127.0.0.1:12345/auth/callback"

        def exchange(url, **kwargs):
            form = parse_qs(kwargs["data"].decode())
            self.assertEqual(url, siwc.AUTH + "/api/accounts/oauth/token")
            self.assertEqual(form["client_id"], [client])
            verifier = form["code_verifier"][0]
            derived = siwc.base64.urlsafe_b64encode(siwc.hashlib.sha256(verifier.encode()).digest())
            self.assertEqual(derived.rstrip(b"=").decode(), wire["code_challenge"])
            identity = jwt.encode({
                "iss": siwc.AUTH, "aud": client, "sub": "test-subject",
                "nonce": wire["nonce"], "exp": int(time.time()) + 30,
            }, key, algorithm="RS256")
            return {"id_token": identity, "access_token": "test-access-token", "scope": "openid"}

        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory) / "profile.json"
            with patch.object(siwc, "PROFILE", profile), \
                 patch.object(siwc, "browser_callback", side_effect=callback), \
                 patch.object(siwc.http, "read_json", side_effect=exchange), \
                 patch.object(jwt.PyJWKClient, "get_signing_key_from_jwt") as signing:
                signing.return_value.key = key.public_key()
                with self.assertRaisesRegex(RuntimeError, "利用枠の使用が許可"):
                    siwc.authenticate()
            self.assertEqual(set(json.loads(profile.read_text())), {"host_id", "client_id", "subject_hash"})
            self.assertNotIn("test-access-token", profile.read_text())


if __name__ == "__main__":
    unittest.main()
