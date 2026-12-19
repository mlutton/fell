"""Tests of `fell.core.access`: the two pure checks that decide what becomes a link and who may read
the page, by value on literals."""

import unittest

from fell.core.access import host_allowed, safe_url


class SafeUrl(unittest.TestCase):
    def test_an_https_text_is_returned_unchanged(self):
        self.assertEqual(safe_url("https://x.example/a"), "https://x.example/a")
        self.assertEqual(safe_url("https://x"), "https://x")

    def test_a_quote_passes_because_escaping_is_the_templates(self):
        text = 'https://x.example/a"onmouseover="y'
        self.assertEqual(safe_url(text), text)

    def test_every_other_scheme_or_form_is_refused(self):
        for text in ("http://x", "javascript:alert(1)", "data:text/html,x", "HTTPS://x", "https://", ""):
            with self.subTest(text=text):
                self.assertIsNone(safe_url(text))

    def test_a_space_a_control_character_or_a_non_ascii_character_is_refused(self):
        for text in ("https://x y", "https://x\ny", "https://x\ty", "https://x\x7fy", "https://é", "https://x y"):
            with self.subTest(text=text):
                self.assertIsNone(safe_url(text))

    def test_a_value_that_is_not_text_is_refused(self):
        for value in (None, 7, 7.5, True, ["https://x"], b"https://x"):
            with self.subTest(value=value):
                self.assertIsNone(safe_url(value))


class HostAllowed(unittest.TestCase):
    def test_the_three_loopback_names_with_the_port_are_allowed_in_any_case(self):
        for host in ("127.0.0.1:8420", "localhost:8420", "[::1]:8420", "LOCALHOST:8420", "LocalHost:8420"):
            with self.subTest(host=host):
                self.assertIs(host_allowed(host, 8420), True)

    def test_every_other_host_is_refused(self):
        for host in (
            "evil.example", "localhost", "localhost:8421", "localhost:8420.evil.example", "localhost.:8420",
            "localhost:8420 ", " localhost:8420", "localhost:8420,evil.example", "", "[::1]", "127.0.0.1",
            "127.0.0.2:8420", "xlocalhost:8420", "localhost:84200", "::1:8420",
        ):
            with self.subTest(host=host):
                self.assertIs(host_allowed(host, 8420), False)

    def test_a_host_that_is_not_text_is_refused(self):
        for host in (None, 7, b"localhost:8420", ["localhost:8420"]):
            with self.subTest(host=host):
                self.assertIs(host_allowed(host, 8420), False)

    def test_a_port_that_is_not_an_int_refuses_everything(self):
        for port in (True, False, "8420", 8420.0, None):
            for host in ("localhost:1", "localhost:8420", "localhost:True", "localhost:8420.0"):
                with self.subTest(port=port, host=host):
                    self.assertIs(host_allowed(host, port), False)

    def test_the_port_is_part_of_the_match(self):
        self.assertIs(host_allowed("localhost:1024", 1024), True)
        self.assertIs(host_allowed("localhost:1024", 1025), False)


if __name__ == "__main__":
    unittest.main()
