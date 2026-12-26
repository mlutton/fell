"""The answer guard's decisions on values."""

import unittest

from fell.core import answer
from fell.core.answer import (
    answer_argv, answer_result, answer_text, decide_and_spend, needs_new_browser, remember_token,
)

FACTS = dict(source="home", number=5012, origin=(), fetch_site=(), host="127.0.0.1:8420",
             port=8420, cookie="browser", token="issued", text="a\r\nb", scheme="http")
ISSUED = {"issued": ("browser", 5012), "other": ("browser", 5011)}
ARGUMENTS = ["answer", "5012", "<answer file>", "--via", "fell"]


class AnswerDecision(unittest.TestCase):
    def assert_refused(self, status, **changes):
        facts = FACTS | changes
        issued = ISSUED.copy()
        decision, remaining = decide_and_spend(facts, issued)
        self.assertEqual((decision["kind"], decision.get("status")), ("refused", status))
        self.assertEqual(remaining, ISSUED)
        self.assertEqual(issued, ISSUED)
        self.assertEqual(facts, FACTS | changes)

    def test_row_1_wrong_source_or_type(self):
        for changes in (
            {"source": "other"}, {"number": True}, {"cookie": []}, {"origin": []},
            {"token": 1}, {"host": None}, {"port": True}, {"fetch_site": (1,)},
        ):
            with self.subTest(changes=changes):
                self.assert_refused(400, **changes)

    def test_row_2_missing_or_unissued_token(self):
        for token in (None, "", "never issued"):
            with self.subTest(token=token):
                self.assert_refused(403, token=token)

    def test_row_3_token_bound_to_browser_and_number(self):
        for changes in ({"cookie": "another browser"}, {"number": 5011}):
            with self.subTest(changes=changes):
                self.assert_refused(403, **changes)

    def test_row_4_multiple_origins(self):
        self.assert_refused(403, origin=("http://127.0.0.1:8420", "https://evil.test"))

    def test_row_5_origin_matches_host_as_sent(self):
        for origin, host in (
            ("https://evil.test", "127.0.0.1:8420"),
            ("null", "127.0.0.1:8420"),
            ("", "127.0.0.1:8420"),
            ("http://127.0.0.1:9999", "127.0.0.1:8420"),
            ("http://127.0.0.1:8420/", "127.0.0.1:8420"),
            ("https://127.0.0.1:8420", "127.0.0.1:8420"),
            ("http://localhost:8420", "127.0.0.1:8420"),
            ("http://localhost:8420", "LOCALHOST:8420"),
        ):
            with self.subTest(origin=origin, host=host):
                self.assert_refused(403, origin=(origin,), host=host)

    def test_an_https_origin_matches_an_https_scheme(self):
        facts = FACTS | {"scheme": "https", "host": "fell.example", "origin": ("https://fell.example",)}
        decision, remaining = decide_and_spend(facts, ISSUED)
        self.assertEqual((decision["kind"], remaining), ("run", {"other": ("browser", 5011)}))

    def test_the_origin_scheme_is_the_requests_own(self):
        for scheme, origin in (("https", "http://fell.example"), ("http", "https://fell.example")):
            with self.subTest(scheme=scheme, origin=origin):
                self.assert_refused(403, scheme=scheme, host="fell.example", origin=(origin,))

    def test_a_scheme_that_is_absent_or_not_http_or_https_is_unreadable(self):
        for scheme in (None, "", "HTTPS", "ftp"):
            with self.subTest(scheme=scheme):
                self.assert_refused(400, scheme=scheme)
        facts = FACTS.copy()
        del facts["scheme"]
        decision, remaining = decide_and_spend(facts, ISSUED)
        self.assertEqual((decision["kind"], decision.get("status"), remaining), ("refused", 400, ISSUED))

    def test_row_6_multiple_fetch_sites(self):
        self.assert_refused(403, fetch_site=("same-origin", "cross-site"))

    def test_row_7_fetch_site_is_same_origin(self):
        for site in ("cross-site", "same-site", "none", ""):
            with self.subTest(site=site):
                self.assert_refused(403, fetch_site=(site,))

    def test_row_8_missing_non_string_or_unwritable_text(self):
        facts = FACTS.copy()
        del facts["text"]
        decision, remaining = decide_and_spend(facts, ISSUED)
        self.assertEqual((decision["kind"], decision.get("status"), remaining), ("refused", 400, ISSUED))
        for text in (None, 1, "a\ud800b"):
            with self.subTest(text=text):
                self.assert_refused(400, text=text)

    def test_row_9_run_spends_token_in_the_same_call(self):
        for changes in (
            {"origin": ("http://127.0.0.1:8420",), "fetch_site": ("same-origin",)},
            {"origin": ()}, {"origin": ("http://127.0.0.1:8420",)}, {"fetch_site": ("same-origin",)},
            {"origin": ("http://LOCALHOST:8420",), "host": "LOCALHOST:8420"},
            {"origin": ("http://[::1]:8420",), "host": "[::1]:8420"},
        ):
            with self.subTest(changes=changes):
                issued = ISSUED.copy()
                decision, remaining = decide_and_spend(FACTS | changes, issued)
                self.assertEqual(decision, {"kind": "run", "text": "a\nb", "argv": ARGUMENTS})
                self.assertEqual(remaining, {"other": ("browser", 5011)})
                self.assertEqual(issued, ISSUED)

    def test_row_10_show_spends_token_in_the_same_call(self):
        decision, remaining = decide_and_spend(FACTS | {"source": "sample"}, ISSUED)
        self.assertEqual(decision, {"kind": "show", "text": "a\nb", "argv": ARGUMENTS})
        self.assertEqual(remaining, {"other": ("browser", 5011)})
        self.assertEqual(ISSUED, {"issued": ("browser", 5012), "other": ("browser", 5011)})

    def test_first_matching_row_wins(self):
        for status, changes in (
            (403, {"origin": ("https://evil.test",), "text": None}),
            (403, {"token": "not issued", "text": None}),
            (400, {"text": None}),
            (400, {"cookie": [], "token": "not issued", "origin": ("null",), "text": None}),
        ):
            with self.subTest(changes=changes):
                self.assert_refused(status, **changes)

    def test_answer_text_normalizes_only_crlf(self):
        self.assertEqual(answer_text("a\r\nb\r\n"), "a\nb\n")
        self.assertEqual(answer_text("a\rb\né"), "a\rb\né")

    def test_answer_argv(self):
        self.assertEqual(answer_argv(5012, "/x/f"), ["answer", "5012", "/x/f", "--via", "fell"])

    def test_token_cap_drops_the_oldest_only_after_200_tokens(self):
        issued = remember_token({}, "T", "browser", 5012, 200)
        for number in range(199):
            issued = remember_token(issued, str(number), "browser", 5012, 200)
        self.assertEqual(len(issued), 200)
        self.assertIn("T", issued)
        remaining = remember_token(issued, "another token", "browser", 5012, 200)
        self.assertEqual(len(remaining), 200)
        self.assertNotIn("T", remaining)
        self.assertIn("T", issued)
        self.assertEqual(remaining["another token"], ("browser", 5012))

    def test_new_browser_when_cookie_is_absent_or_empty(self):
        for cookie, expected in ((None, True), ("", True), ("abc", False)):
            with self.subTest(cookie=cookie):
                self.assertIs(needs_new_browser(cookie), expected)


class AnswerResult(unittest.TestCase):
    def test_only_not_started_rules_out_a_post(self):
        for end, expected in (("not_started", False), ("exited", True), ("timeout", True), ("other", True)):
            with self.subTest(end=end):
                self.assertEqual(answer.answer_may_have_posted(end), expected)

    def test_posted_requires_one_safe_github_url(self):
        url = "https://github.com/sample-org/sample-home/issues/5012#comment"
        for output in (url, url + "\n", url + "\r\n"):
            with self.subTest(output=output):
                self.assertEqual(answer_result("exited", 0, output, ""), ("posted", "", url))
        for output, link in (
            ("", None), (url + "\nsecond line\n", None), (url + "\n\n", None),
            ("javascript:x", None), ("http://github.com/sample-org/sample-home", None),
            ("https://example.test/comment", "https://example.test/comment"),
            (url + " ", None), (url + "\u0085", None),
        ):
            with self.subTest(output=output):
                self.assertEqual(answer_result("exited", 0, output, ""), ("unknown", "", link))

    def test_script_refusals_keep_the_first_300_characters(self):
        for code, err, line in (
            (1, "Start the answer with a heading.\nMore", "Start the answer with a heading."),
            (2, "The answer is blank.\nMore", "The answer is blank."),
            (1, "The answer exceeds 20000 bytes.\nMore", "The answer exceeds 20000 bytes."),
            (2, "é" * 301 + "\nMore", "é" * 300),
        ):
            with self.subTest(code=code, err=err):
                self.assertEqual(answer_result("exited", code, "", err), ("refused", line, None))

    def test_indeterminate_and_not_started_results(self):
        url = "https://github.com/sample-org/sample-home/issues/5012#comment"
        for end, code, out, expected in (
            ("exited", 4, url + "\n", ("unknown", "detail", url)),
            ("exited", 4, "", ("unknown", "detail", None)),
            ("timeout", None, "", ("unknown", "detail", None)),
            ("not_started", None, "", ("not_posted", "detail", None)),
            ("exited", 7, "", ("unknown", "detail", None)),
        ):
            with self.subTest(end=end, code=code, out=out):
                self.assertEqual(answer_result(end, code, out, "detail\nextra"), expected)
