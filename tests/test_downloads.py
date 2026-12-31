"""
Download tests: retries, fallbacks, resuming and cancelling.

    python -m unittest discover tests

yt-dlp and FFmpeg are the real ones. YouTube is replaced by a local server that fails on purpose.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["XDG_DATA_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import morph  # noqa: E402
import yt_dlp  # noqa: E402

RealYDL = yt_dlp.YoutubeDL
AUDIO = b""
FAILS: dict[str, list] = {}      # id → HTTP codes to answer before the file works
HITS: list[str] = []
SEARCH: dict[str, list] = {}     # query → list of answers, one per search (list of entries or Exception)


class Handler(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        vid = self.path.strip("/").split(".")[0]
        queue = FAILS.get(vid, [])
        if self.command == "GET":
            HITS.append(vid)
        if queue:
            code = queue[0]
            if code != "always403" and self.command == "GET":
                queue.pop(0)
            self.send_error(403 if code == "always403" else code)
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(AUDIO)))
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(AUDIO)

    def log_message(self, *a):
        pass


class FakeYouTube(RealYDL):
    port = 0

    def extract_info(self, url, download=True, **kw):
        if url.startswith("ytsearch"):
            q = url.split(":", 1)[1]
            answers = SEARCH.get(q)
            if answers:
                a = answers.pop(0) if len(answers) > 1 else answers[0]
                if isinstance(a, Exception):
                    raise a
                return {"entries": a}
            return {"entries": [entry(q.split(" - ")[-1].replace(" ", ""), q)]}
        return super().extract_info(url, download, **kw)

    def download(self, urls):
        fixed = []
        for u in urls:
            vid = u.split("v=")[-1]
            if vid == "GONE":
                raise yt_dlp.utils.DownloadError("ERROR: [youtube] GONE: Video unavailable")
            if vid.startswith("BOT"):
                raise yt_dlp.utils.DownloadError("ERROR: [youtube] x: Sign in to confirm you’re not a bot")
            fixed.append(f"http://127.0.0.1:{self.port}/{vid}.wav" if "youtube.com" in u else u)
        return super().download(fixed)


def entry(vid, title, duration=2, channel="Band - Topic"):
    return {"id": vid, "title": title, "duration": duration, "channel": channel}


def track(title, artist="Band"):
    return {"uri": "", "title": title, "artists": [artist], "duration": 2, "album": "", "cover": ""}


class Downloads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global AUDIO
        wav = Path(tempfile.mkdtemp()) / "a.wav"
        subprocess.run([morph.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=d=2", str(wav)], check=True)
        AUDIO = wav.read_bytes()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        FakeYouTube.port = cls.server.server_port
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        FAILS.clear()
        SEARCH.clear()
        HITS.clear()
        self.dir = Path(tempfile.mkdtemp())
        self.waits = []
        self.results = []
        self.bus = morph.Bus()
        self.bus.finished.connect(lambda *a: self.results.append(a))
        self.cancel = morph.Cancel()
        for target, name, new in ((yt_dlp, "YoutubeDL", FakeYouTube), (morph, "enrich_cover", lambda t: None),
                                  (morph, "has_cover", lambda p: True)):
            m = mock.patch.object(target, name, new)
            m.start()
            self.addCleanup(m.stop)

    def job(self, titles, name="List"):
        job = morph.Job("https://open.spotify.com/playlist/" + "x" * 22, "mp3", False, self.dir)
        job.name, job.tracks = name, [track(t) for t in titles]
        return job

    def run_job(self, job):
        task = morph.DownloadTask(1, job, self.bus, self.cancel)

        def pause(seconds):
            self.waits.append(seconds)
            task._check()
        task._pause = pause
        task.run()
        return self.results[-1][1:]

    def files(self):
        return sorted(p.name for p in self.dir.rglob("*") if p.is_file())

    def test_one_off_403_is_retried(self):
        FAILS["Two"] = [403]
        ok, msg, out = self.run_job(self.job(["One", "Two", "Three"]))
        self.assertTrue(ok)
        self.assertEqual(msg, "3/3 tracks")
        self.assertEqual(self.files(), ["Band - One.mp3", "Band - Three.mp3", "Band - Two.mp3"])
        self.assertEqual(self.waits, [2])

    def test_persistent_failure_is_reported_and_only_that_is_retried(self):
        FAILS["Two"] = ["always403"]
        job = self.job(["One", "Two", "Three"])
        ok, msg, _ = self.run_job(job)
        self.assertTrue(ok)
        self.assertEqual(msg, "2/3 tracks · failed: Band - Two")
        self.assertEqual((job.failed[1].kind, job.can_retry, job.partial), ("refused", True, True))
        self.assertIn("HTTP Error 403", job.log.text())
        self.assertTrue(job.log.path.read_text(encoding="utf-8"))
        FAILS.clear()
        HITS.clear()
        ok, msg, _ = self.run_job(job)
        self.assertEqual((ok, msg, job.failed), (True, "3/3 tracks", {}))
        self.assertEqual(set(HITS), {"Two"})

    def test_dead_video_falls_back_to_next_result(self):
        SEARCH["Band - One"] = [[entry("GONE", "Band - One"), entry("Alt", "Band - One", channel="Band")]]
        ok, msg, _ = self.run_job(self.job(["One"]))
        self.assertEqual((ok, msg, self.waits), (True, "Done", []))
        self.assertIn("Alt", HITS)

    def test_bad_alternatives_are_never_used(self):
        SEARCH["Band - One"] = [[entry("GONE", "Band - One"), entry("Live", "Band - One (Live)", duration=90)]]
        job = self.job(["One"])
        ok, _, _ = self.run_job(job)
        self.assertFalse(ok)
        self.assertEqual(job.failed[0].kind, "unavailable")
        self.assertNotIn("Live", HITS)

    def test_search_without_results_tries_the_plain_title(self):
        SEARCH["Band - One (Remasterizado 2026)"] = [[]]
        ok, msg, _ = self.run_job(self.job(["One (Remasterizado 2026)"]))
        self.assertEqual((ok, msg), (True, "Done"))
        SEARCH["Band - Nope"] = [[]]
        job = self.job(["Nope"])
        ok, msg, _ = self.run_job(job)
        self.assertEqual((ok, msg, job.failed[0].kind), (False, "No results on YouTube", "notfound"))

    def test_rate_limit_stops_early(self):
        titles = [f"BOT{i}" for i in range(8)]
        job = self.job(titles)
        ok, _, _ = self.run_job(job)
        self.assertFalse(ok)
        self.assertEqual({f.kind for f in job.failed.values()}, {"blocked"})
        self.assertEqual(len(job.failed), 8)
        self.assertNotIn("[4/8]", job.log.text())

    def test_doubtful_match_is_flagged(self):
        SEARCH["Band - One"] = [[entry("Long", "Band - One", duration=300)]]
        job = self.job(["One", "Two"])
        ok, msg, _ = self.run_job(job)
        self.assertEqual((ok, msg), (True, "2/2 tracks · 1 to check"))

    def test_cancel_and_resume(self):
        job = self.job(["One", "Two", "Three"])
        FAILS["Two"] = [403]
        real = morph.DownloadTask._wait_for

        def cancel_on_wait(task, *a):
            self.cancel.flag.set()
            return real(task, *a)
        with mock.patch.object(morph.DownloadTask, "_wait_for", cancel_on_wait):
            ok, msg, _ = self.run_job(job)
        self.assertEqual((ok, msg, job.canceled), (False, "Canceled · 1/3 downloaded", True))
        self.assertEqual(self.files(), ["Band - One.mp3"])
        self.cancel = morph.Cancel()
        HITS.clear()
        ok, msg, _ = self.run_job(job)
        self.assertEqual((ok, msg), (True, "3/3 tracks"))
        self.assertNotIn("One", HITS)

    def test_percent_signs_in_names(self):
        ok, msg, _ = self.run_job(self.job(["100% Pure", "50%(x)s"], name="100% hits"))
        self.assertEqual((ok, msg), (True, "2/2 tracks"))
        self.assertEqual(self.files(), ["Band - 100% Pure.mp3", "Band - 50%(x)s.mp3"])

    def test_plain_links(self):
        folder = self.dir / "50% off"
        folder.mkdir()
        FAILS["song"] = [403, 403]
        job = morph.Job(f"http://127.0.0.1:{FakeYouTube.port}/song.wav", "m4a", False, folder)
        ok, msg, out = self.run_job(job)
        self.assertEqual((ok, msg, Path(out).name), (True, "Done", "song.m4a"), job.log.text())
        self.assertTrue(Path(out).exists())
        FAILS["bad"] = ["always403"]
        job = morph.Job(f"http://127.0.0.1:{FakeYouTube.port}/bad.wav", "m4a", False, folder)
        ok, msg, _ = self.run_job(job)
        self.assertEqual((ok, msg, job.can_retry), (False, "YouTube refused the download", True))

    def test_public_page_is_retried(self):
        page = ('<script>{"uri":"spotify:playlist:%s","name":"L","trackList":[{"uri":"spotify:track:1",'
                '"title":"One","subtitle":"Band","duration":2000}]}</script>' % ("x" * 22))
        answers = [TimeoutError("timed out"), ("<html></html>", ""), (page, "")]
        with mock.patch.object(morph, "http_get", side_effect=answers):
            name, tracks = morph.spotify_tracks("https://open.spotify.com/playlist/" + "x" * 22, 3, lambda s: None)
        self.assertEqual((name, tracks[0]["title"], tracks[0]["artists"]), ("L", "One", ["Band"]))
        with mock.patch.object(morph, "http_get", side_effect=TimeoutError("timed out")), \
                self.assertRaisesRegex(RuntimeError, "timed out"):
            morph.spotify_tracks("https://open.spotify.com/playlist/" + "x" * 22, 2, lambda s: None)

    def test_error_kinds(self):
        for text, kind in {
            "ERROR: [youtube] a: Video unavailable. This content isn't available, try again later. The current "
            "session has been rate-limited by YouTube for up to an hour.": "blocked",
            "unable to download video data: HTTP Error 403: Forbidden": "refused",
            "[youtube] a: Sign in to confirm your age. This video may be inappropriate": "restricted",
            "[youtube] a: Requested format is not available.": "refused",
            "<urlopen error [Errno 11001] getaddrinfo failed>": "network",
            "Unsupported URL: https://example.com": "invalid",
        }.items():
            self.assertEqual(morph.classify(text), kind, text)


if __name__ == "__main__":
    unittest.main()
