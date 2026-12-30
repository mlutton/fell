"""Tests of `fell.core.access`'s remote access decisions, `remote_of` and `admitted`, by value on
literals. The rows of `Admitted` are numbered as the table of requests.

A refusal is asserted as `False` itself, so each of these tests also fails where the answer is
`None`, though a caller would have refused it there too."""

import unittest

from fell.core.access import admitted, remote_of

PORT = 8430
HOST = f"fell.example:{PORT}"
FOR = "192.0.2.7"
LOOPBACK = (f"127.0.0.1:{PORT}", f"localhost:{PORT}", f"[::1]:{PORT}")


def forwarded(host=HOST, remote=HOST, forwarded_for=FOR, forwarded_host=HOST, forwarded_proto=None, funnel=None):
    return admitted(host, PORT, remote, forwarded_for, forwarded_host, forwarded_proto, funnel)


def local(host, remote=HOST):
    return admitted(host, PORT, remote, None, None, None, None)


class Admitted(unittest.TestCase):
    def test_row_1_not_forwarded_loopback_is_admitted_with_remote_on_or_off(self):
        for remote in (None, HOST):
            for host in LOOPBACK:
                with self.subTest(remote=remote, host=host):
                    self.assertIs(local(host, remote), True)

    def test_row_2_not_forwarded_any_other_host_is_refused(self):
        """Pins a refusal the old code gave too."""
        for remote in (None, HOST):
            for host in (None, "", "evil.example", HOST, "fell.example", "localhost", f"localhost:{PORT + 1}"):
                with self.subTest(remote=remote, host=host):
                    self.assertIs(local(host, remote), False)

    def test_row_3_one_header_present_and_empty_on_a_loopback_host_is_refused(self):
        """Pins a refusal the old code gave too."""
        self.one_header("")

    def test_row_4_one_header_with_a_value_on_a_loopback_host_is_refused(self):
        """Pins a refusal the old code gave too."""
        self.one_header(FOR)

    def one_header(self, value):
        for index, name in enumerate(("for", "host", "proto", "funnel")):
            headers = [None, None, None, None]
            headers[index] = value
            for remote in (None, HOST):
                with self.subTest(header=name, remote=remote):
                    self.assertIs(admitted(LOOPBACK[1], PORT, remote, *headers), False)

    def test_row_5_remote_off_refuses_every_forwarded_request(self):
        """Pins a refusal the old code gave too."""
        for host in (HOST, LOOPBACK[0], LOOPBACK[1]):
            with self.subTest(host=host):
                self.assertIs(forwarded(host=host, remote=None), False)

    def test_row_6_any_address_with_the_remote_host_in_any_case_is_admitted(self):
        for forwarded_for in (FOR, "198.51.100.200", "2001:db8::7"):
            for host in (HOST, HOST.upper(), f"Fell.Example:{PORT}"):
                for forwarded_host in (HOST, "anything", "", None):
                    with self.subTest(forwarded_for=forwarded_for, host=host, forwarded_host=forwarded_host):
                        self.assertIs(
                            forwarded(host=host, forwarded_for=forwarded_for, forwarded_host=forwarded_host), True
                        )

    def test_row_7_any_other_host_is_refused(self):
        """Pins a refusal the old code gave too."""
        for host in (
            None, "", *LOOPBACK, f"evil.example:{PORT}", f"fell.example.evil.example:{PORT}", "fell.example",
            f"fell.example:{PORT + 1}", f"fell.example.:{PORT}", f"{HOST}.", f"fell:{PORT}", "fell",
        ):
            with self.subTest(host=host):
                self.assertIs(forwarded(host=host), False)

    def test_row_8_for_must_be_present_not_empty_and_hold_no_comma(self):
        """Pins a refusal the old code gave too."""
        for forwarded_for in (None, "", ",", f"{FOR},{FOR}", f"{FOR}, 192.0.2.9", f"{FOR},"):
            with self.subTest(forwarded_for=forwarded_for):
                self.assertIs(forwarded(forwarded_for=forwarded_for), False)

    def test_row_9_any_proto_header_is_refused(self):
        """For `https` the old code admitted a listed device; for the other two it refused."""
        for proto in ("", "http", "https"):
            with self.subTest(proto=proto):
                self.assertIs(forwarded(forwarded_proto=proto), False)

    def test_row_10_a_funnel_header_is_refused_empty_or_not(self):
        """Pins a refusal the old code gave too."""
        for funnel in ("", "?1"):
            with self.subTest(funnel=funnel):
                self.assertIs(forwarded(funnel=funnel), False)

    def test_a_remote_host_with_no_port_takes_no_port_in_the_request(self):
        for host, answer in (("fell.example", True), ("fell.example:80", False), (HOST, False)):
            with self.subTest(host=host):
                self.assertIs(forwarded(host=host, remote="fell.example"), answer)


class RemoteOf(unittest.TestCase):
    def assert_refused(self, env):
        remote, line = remote_of(env)
        self.assertIsNone(remote)
        self.assertIsInstance(line, str)
        self.assertNotIn("\n", line)
        self.assertIn("did not run", line)
        return line

    def test_nothing_set_is_off(self):
        """Pins unchanged behaviour."""
        self.assertEqual(remote_of({}), (None, None))
        self.assertEqual(remote_of({"FELL_PORT": "8430"}), (None, None))

    def test_a_good_host_is_given_in_lower_case_with_its_port(self):
        for host, kept in (
            ("Fell.Example:8430", HOST), ("fell.example", "fell.example"), ("a-1.b2.example:1", "a-1.b2.example:1"),
            ("fell.example:65535", "fell.example:65535"), ("fell.example:8080", "fell.example:8080"),
        ):
            with self.subTest(host=host):
                self.assertEqual(remote_of({"FELL_REMOTE_HOST": host}), (kept, None))

    def test_the_old_device_setting_is_refused_whatever_the_host_is(self):
        for env in (
            {"FELL_REMOTE_DEVICES": FOR},
            {"FELL_REMOTE_DEVICES": ""},
            {"FELL_REMOTE_DEVICES": FOR, "FELL_REMOTE_HOST": HOST},
            {"FELL_REMOTE_DEVICES": FOR, "FELL_REMOTE_HOST": "127.0.0.1"},
            {"FELL_REMOTE_DEVICES": "", "FELL_REMOTE_HOST": HOST},
        ):
            with self.subTest(env=env):
                line = self.assert_refused(env)
                self.assertIn("FELL_REMOTE_DEVICES", line)
                self.assertIn("Tailscale access rule", line)

    def test_a_host_that_is_not_a_dns_name_with_an_optional_port_is_refused(self):
        for host in (
            "", "https://fell.example", "http://fell.example", "fell.example/", "fell .example", " fell.example",
            "fell.example ", "fell", f"fell:{PORT}", "fell.example.", f"fell.example.:{PORT}", ".fell.example",
            "fell..example", "fell_x.example", "féll.example", "fell.123", "127.0.0.1", "192.0.2.7",
            f"192.0.2.7:{PORT}", "2001:db8::7", "[2001:db8::7]", f"[2001:db8::7]:{PORT}", "fell.example:",
            "fell.example:0", "fell.example:80", "fell.example:65536", "fell.example:08430", "fell.example:http",
            "fell.example:+8430", "fell.example: 8430", "fell.example:8430 ", "fell.example:８４３０",
            "fell.example:²", "fell.example:8430:8430", "fell.example::8430", "fell.example:" + "1" * 5000,
        ):
            with self.subTest(host=host[:40]):
                self.assertIn("FELL_REMOTE_HOST", self.assert_refused({"FELL_REMOTE_HOST": host}))


if __name__ == "__main__":
    unittest.main()
