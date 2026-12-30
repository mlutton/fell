"""The local log reader and the Answers and Now pages in the same process."""

import io
import os
import re
import tempfile
import unittest
from pathlib import Path

from fell.core.shapes import parse_time
from fell.shell.app import Kept, _read_sample, create_app, main

PORT = 8420
HOST = {"Host": f"localhost:{PORT}"}
SAMPLE = Path(__file__).resolve().parents[2] / "sample"
CLOCK_TEXT = "2031-03-05T12:00:00Z"
URL = "https://github.com/sample-org/sample-home/issues/5012"
COMMENT = URL + "#issuecomment-5001"
FIRST = f"2031-03-04T16:20:00Z\t5012\t{COMMENT}\tvia: fell\n".encode()
LOG = FIRST + b"https://example.invalid/ <b>x</b>\n\nlast line\n"
COOKIE = "fell_answers_seen"


class LogRead(unittest.TestCase):
    def assert_failed(self, outcome, folder):
        state, reason = outcome
        self.assertEqual(state, "failed")
        self.assertTrue(reason)
        self.assertNotIn(str(folder), reason)

    def test_missing_and_refused_files_and_the_byte_limit(self):
        from fell.shell.answerlog import read_answer_log

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            log = folder / "answers.log"
            self.assertEqual(read_answer_log(folder / "absent"), ("missing", b""))
            self.assertEqual(read_answer_log(folder), ("missing", b""))
            self.assert_failed(read_answer_log(None), folder)
            target = folder / "target"
            target.write_bytes(FIRST)
            log.symlink_to(target)
            self.assert_failed(read_answer_log(folder), folder)
            log.unlink()
            log.mkdir()
            self.assert_failed(read_answer_log(folder), folder)
            log.rmdir()
            data = b"x" * 1000000
            log.write_bytes(data)
            self.assertEqual(read_answer_log(folder), ("read", data))
            log.write_bytes(data + b"x")
            self.assert_failed(read_answer_log(folder), folder)

    @unittest.skipIf(os.geteuid() == 0, "root can open mode 000 files")
    def test_unreadable_file(self):
        from fell.shell.answerlog import read_answer_log

        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "answers.log"
            log.write_bytes(FIRST)
            log.chmod(0)
            self.assert_failed(read_answer_log(temp), temp)


class AnswersPage(unittest.TestCase):
    def client(self, outcome=("read", LOG), kept=None):
        return create_app(PORT, kept or Kept(), lambda: parse_time(CLOCK_TEXT),
                          read_log=lambda: outcome).test_client()

    def test_rows_links_escaping_and_read_time(self):
        response = self.client().get("/answers", headers=HOST)
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        rows = re.findall(r"<li\b[^>]*>(.*?)</li>", page, re.S)
        self.assertEqual(len(rows), 4)
        self.assertIn("last line", rows[0])
        self.assertIn("Malformed", rows[1])
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", rows[2])
        self.assertNotIn("<b>x</b>", page)
        self.assertNotIn("href=", "".join(rows[:3]))
        self.assertIn('datetime="2031-03-04T16:20:00Z">4 Mar, 16:20</time>', rows[3])
        self.assertIn("via: fell", rows[3])
        self.assertIn(f'href="{URL}">Ticket 5012 ↗</a>', rows[3])
        self.assertIn(f'href="{COMMENT}">See the comment ↗</a>', rows[3])
        self.assertIn("<span>Answer log <b>read at 12:00, under 1 min ago.</b></span>", page)
        self.assertNotIn(CLOCK_TEXT, page)
        self.assertIn("4 new lines", page)

    def test_cookie_counts_this_request_and_records_the_total_for_next_time(self):
        client = self.client()
        client.set_cookie(COOKIE, "3")
        first = client.get("/answers", headers=HOST)
        self.assertIn("1 new line in", first.get_data(as_text=True))
        attributes = {part for part in first.headers["Set-Cookie"].split("; ") if not part.startswith("Expires=")}
        self.assertEqual(attributes, {f"{COOKIE}=4", "Path=/", "HttpOnly", "SameSite=Lax", "Max-Age=31536000"})
        self.assertIn("No new lines", client.get("/answers", headers=HOST).get_data(as_text=True))

    def test_empty_and_missing_both_record_zero(self):
        for status in ("read", "missing"):
            with self.subTest(status=status):
                response = self.client((status, b"")).get("/answers", headers=HOST)
                self.assertIn("The answer log holds no lines.", response.get_data(as_text=True))
                self.assertTrue(response.headers["Set-Cookie"].startswith(f"{COOKIE}=0;"))

    def test_failures_have_a_failed_band_and_leave_the_cookie_alone(self):
        cases = (("failed", "Log read failed <reason>", "Log read failed &lt;reason&gt;"),
                 ("read", b"\n" * 10001, "The answer log exceeds 10000 lines."))
        for state, payload, reason in cases:
            with self.subTest(state=state):
                client = self.client((state, payload))
                response = client.get("/answers", headers=HOST)
                page = response.get_data(as_text=True)
                self.assertIn('class="read failed"', page)
                self.assertIn(f'<span><b class="bad">Answer log: the read at 12:00 failed.</b> {reason}</span>', page)
                self.assertNotRegex(page, r"<li\b")
                self.assertNotIn("holds no lines", page)
                self.assertNotIn("Set-Cookie", response.headers)
                now = client.get("/now", headers=HOST).get_data(as_text=True)
                self.assertIn('href="/answers">The answer log could not be read', now)

    def test_only_answers_sets_the_seen_cookie_and_the_host_check_applies(self):
        client = self.client()
        for path in ("/now", "/work", "/ticket/5012"):
            with self.subTest(path=path):
                response = client.get(path, headers=HOST)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(any(item.startswith(COOKIE + "=") for item in response.headers.getlist("Set-Cookie")))
        self.assertEqual(client.get("/answers", headers={"Host": "evil.test"}).status_code, 403)

    def test_now_count_and_link_in_unread_empty_and_listing_modes(self):
        reads, _ = _read_sample({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE)})
        empty_reads = [(feed, at, code, dict(value, needs=[], not_listed=""))
                       if feed == "work-status-both" and value is not None else (feed, at, code, value)
                       for feed, at, code, value in reads]
        cases = ((Kept(), "No read to show yet", None, "4 new lines"),
                 (Kept(empty_reads), "Nothing is listed as needing you", "3", "1 new line"),
                 (Kept(reads), "4 things need you", "4", "No new lines"))
        for kept, mode, cookie, message in cases:
            with self.subTest(mode=mode):
                client = self.client(kept=kept)
                if cookie is not None:
                    client.set_cookie(COOKIE, cookie)
                page = client.get("/now", headers=HOST).get_data(as_text=True)
                self.assertIn(mode, page)
                self.assertIn(f'href="/answers">{message} in the answer log since you last looked</a>', page)

    def test_sample_page_ignores_the_home_log_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "answers.log").write_text("home-only line\n", encoding="utf-8")
            env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE), "FELL_STATE_DIR": temp}
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(main(["page", "answers"], env, out, err), 0)
        self.assertEqual(err.getvalue(), "")
        self.assertIn("4 new lines", out.getvalue())
        self.assertIn("cut-short", out.getvalue())
        self.assertIn(COMMENT, out.getvalue())
        self.assertNotIn("home-only line", out.getvalue())
