"""Tests of `fell.core.access`'s remote access decisions, `remote_of` and `admitted`, by value on
literals. The rows of `Admitted` are numbered as the decision's table of requests."""

import unittest

from fell.core.access import admitted, remote_of

PORT = 8420
HOST = "fell.example"
V4, V6 = "192.0.2.7", "2001:db8::7"
REMOTE = (HOST, (V4, V6))
LOOPBACK = (f"127.0.0.1:{PORT}", f"localhost:{PORT}", f"[::1]:{PORT}")


def forwarded(host=HOST, remote=REMOTE, forwarded_for=V4, forwarded_host=HOST, forwarded_proto="https", funnel=None):
    return admitted(host, PORT, remote, forwarded_for, forwarded_host, forwarded_proto, funnel)


def local(host, remote=REMOTE):
    return admitted(host, PORT, remote, None, None, None, None)


class Admitted(unittest.TestCase):
    def test_row_1_not_forwarded_loopback_is_http_with_remote_on_or_off(self):
        for remote in (None, REMOTE):
            for host in LOOPBACK:
                with self.subTest(remote=remote, host=host):
                    self.assertEqual(local(host, remote), "http")

    def test_row_2_not_forwarded_any_other_host_is_refused(self):
        for remote in (None, REMOTE):
            for host in (None, "", "evil.example", HOST, "localhost", f"localhost:{PORT + 1}"):
                with self.subTest(remote=remote, host=host):
                    self.assertIsNone(local(host, remote))

    def test_row_3_one_header_present_and_empty_on_a_loopback_host_is_refused(self):
        self.one_header("")

    def test_row_4_one_header_with_a_value_on_a_loopback_host_is_refused(self):
        self.one_header("https")

    def one_header(self, value):
        for index, name in enumerate(("for", "host", "proto", "funnel")):
            headers = [None, None, None, None]
            headers[index] = value
            for remote in (None, REMOTE):
                with self.subTest(header=name, remote=remote):
                    self.assertIsNone(admitted(LOOPBACK[1], PORT, remote, *headers))

    def test_row_5_remote_off_refuses_every_forwarded_request(self):
        for host in (HOST, LOOPBACK[0], LOOPBACK[1]):
            with self.subTest(host=host):
                self.assertIsNone(forwarded(host=host, remote=None))

    def test_row_6_a_listed_device_with_the_remote_host_in_any_case_is_https(self):
        for forwarded_for in (V4, V6):
            for host in (HOST, "FELL.EXAMPLE", "Fell.Example"):
                for forwarded_host in (HOST, "anything", "", None):
                    with self.subTest(forwarded_for=forwarded_for, host=host, forwarded_host=forwarded_host):
                        self.assertEqual(
                            forwarded(host=host, forwarded_for=forwarded_for, forwarded_host=forwarded_host), "https"
                        )

    def test_row_7_any_other_host_is_refused(self):
        for host in (None, "", *LOOPBACK, "evil.example", "fell.example.evil.example", f"{HOST}:443", f"{HOST}:{PORT}"):
            with self.subTest(host=host):
                self.assertIsNone(forwarded(host=host))

    def test_row_8_for_must_be_exactly_one_listed_address(self):
        for forwarded_for in (None, "", "192.0.2.9", "192.0.2.", "2001:db8::", f"{V4},{V6}", f"{V4},192.0.2.9",
                              f"192.0.2.9, {V4}", f" {V4}", f"{V4} "):
            with self.subTest(forwarded_for=forwarded_for):
                self.assertIsNone(forwarded(forwarded_for=forwarded_for))

    def test_row_9_proto_must_be_exactly_https(self):
        for proto in (None, "", "http", "HTTPS", "https,https"):
            with self.subTest(proto=proto):
                self.assertIsNone(forwarded(forwarded_proto=proto))

    def test_row_10_a_funnel_header_is_refused_empty_or_not(self):
        for funnel in ("", "?1"):
            with self.subTest(funnel=funnel):
                self.assertIsNone(forwarded(funnel=funnel))


class RemoteOf(unittest.TestCase):
    def assert_refused(self, env):
        remote, line = remote_of(env)
        self.assertIsNone(remote)
        self.assertIsInstance(line, str)
        self.assertNotIn("\n", line)

    def test_both_unset_is_off(self):
        self.assertEqual(remote_of({}), (None, None))
        self.assertEqual(remote_of({"FELL_PORT": "8430"}), (None, None))

    def test_a_good_pair_gives_the_lower_case_host_and_the_devices_as_a_tuple(self):
        env = {"FELL_REMOTE_HOST": "Fell.Example", "FELL_REMOTE_DEVICES": f"{V4},{V6}"}
        self.assertEqual(remote_of(env), (REMOTE, None))
        one = {"FELL_REMOTE_HOST": "a-1.b2.example", "FELL_REMOTE_DEVICES": V6}
        self.assertEqual(remote_of(one), (("a-1.b2.example", (V6,)), None))

    def test_one_set_without_the_other_names_both_settings(self):
        for env in ({"FELL_REMOTE_HOST": HOST}, {"FELL_REMOTE_DEVICES": V4}):
            with self.subTest(env=env):
                self.assert_refused(env)
                line = remote_of(env)[1]
                self.assertIn("FELL_REMOTE_HOST", line)
                self.assertIn("FELL_REMOTE_DEVICES", line)

    def test_either_one_set_but_empty_is_refused(self):
        for env in (
            {"FELL_REMOTE_HOST": ""}, {"FELL_REMOTE_DEVICES": ""},
            {"FELL_REMOTE_HOST": "", "FELL_REMOTE_DEVICES": V4},
            {"FELL_REMOTE_HOST": HOST, "FELL_REMOTE_DEVICES": ""},
            {"FELL_REMOTE_HOST": "", "FELL_REMOTE_DEVICES": ""},
        ):
            with self.subTest(env=env):
                self.assert_refused(env)

    def test_a_host_that_is_not_a_dns_name_is_refused(self):
        for host in (
            "https://fell.example", "fell.example:443", "fell.example/", "fell .example", " fell.example",
            "fell.example ", "fell", "fell.example.", ".fell.example", "fell..example", "fell_x.example",
            "féll.example", "127.0.0.1", "192.0.2.7", "fell.123", "[2001:db8::7]",
        ):
            with self.subTest(host=host):
                self.assert_refused({"FELL_REMOTE_HOST": host, "FELL_REMOTE_DEVICES": V4})

    def test_a_bad_device_list_is_refused(self):
        for devices in (
            f"{V4},", f",{V4}", f"{V4},,{V6}", f"{V4}, {V6}", f" {V4}", "192.0.2.0/24", "2001:DB8::7", "phone",
            "192.0.2.7;192.0.2.9", "beef", "7",
        ):
            with self.subTest(devices=devices):
                self.assert_refused({"FELL_REMOTE_HOST": HOST, "FELL_REMOTE_DEVICES": devices})


if __name__ == "__main__":
    unittest.main()
