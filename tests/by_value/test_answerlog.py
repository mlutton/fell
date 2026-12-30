"""The answer log's folder, rows and count, from values supplied by the caller."""

import unittest

from fell.core.answerlog import answer_log_view, answer_rows, log_folder, new_lines
from fell.core.shapes import parse_time


class AnswerRows(unittest.TestCase):
    def test_each_rule_of_a_good_line(self):
        cases = (
            ("fell", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: fell\n", "fell"),
            ("command line", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: command line\n", "command line"),
            ("three fields", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\n", None),
            ("five fields", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: fell\textra\n", None),
            ("bad time", b"2031-02-30T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: fell\n", None),
            ("zero", b"2031-03-04T16:20:00Z\t0\thttps://github.com/sample-org/sample-home/issues/0#issuecomment-5001\tvia: fell\n", None),
            ("leading zero", b"2031-03-04T16:20:00Z\t05012\thttps://github.com/sample-org/sample-home/issues/05012#issuecomment-5001\tvia: fell\n", None),
            ("ten digits", b"2031-03-04T16:20:00Z\t5012501250\thttps://github.com/sample-org/sample-home/issues/5012501250#issuecomment-5001\tvia: fell\n", None),
            ("non-ASCII number", "2031-03-04T16:20:00Z\t١\thttps://github.com/sample-org/sample-home/issues/١#issuecomment-5001\tvia: fell\n", None),
            ("different number", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5017#issuecomment-5001\tvia: fell\n", None),
            ("pull URL", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/pull/5012#issuecomment-5001\tvia: fell\n", None),
            ("HTTP URL", b"2031-03-04T16:20:00Z\t5012\thttp://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: fell\n", None),
            ("wrong host", b"2031-03-04T16:20:00Z\t5012\thttps://example.invalid/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: fell\n", None),
            ("no fragment", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012\tvia: fell\n", None),
            ("empty comment number", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-\tvia: fell\n", None),
            ("non-ASCII comment number", "2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-١\tvia: fell\n", None),
            ("invalid owner character", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample?org/sample-home/issues/5012#issuecomment-5001\tvia: fell\n", None),
            ("owner of dots", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/../sample-home/issues/5012#issuecomment-5001\tvia: fell\n", None),
            ("repo of dots", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/./issues/5012#issuecomment-5001\tvia: fell\n", None),
            ("capitalized via", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: Fell\n", None),
            ("unknown via", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: other\n", None),
            ("no via prefix", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tfell\n", None),
            ("no space after via", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia:fell\n", None),
            ("CRLF", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: fell\r\n", None),
            ("non-UTF-8", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: fell\xff\n", None),
            ("empty line", b"\n", None),
            ("no final newline", b"2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: fell", None),
        )
        for case, line, via in cases:
            with self.subTest(case=case):
                rows, problem = answer_rows(line.encode() if isinstance(line, str) else line)
                self.assertIsNone(problem)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0].get("via"), via)

    def test_one_row_per_line_newest_by_file_order_and_safe_text(self):
        data = (b"2031-03-05T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: fell\n"
                b"\n"
                b"2031-03-04T16:20:00Z\t5017\thttps://github.com/sample-org/sample-home/issues/5017#issuecomment-5002\tvia: command line\n"
                b"left\tright\x1b\r\xe2\x80\xae\xff\n" + "é".encode() * 301)
        rows, problem = answer_rows(data)
        self.assertIsNone(problem)
        self.assertEqual(rows, [
            {"text": "é" * 300}, {"text": "left right����"},
            {"time": "2031-03-04T16:20:00Z", "number": "5017", "via": "command line",
             "ticket_url": "https://github.com/sample-org/sample-home/issues/5017",
             "comment_url": "https://github.com/sample-org/sample-home/issues/5017#issuecomment-5002"},
            {"text": ""},
            {"time": "2031-03-05T16:20:00Z", "number": "5012", "via": "fell",
             "ticket_url": "https://github.com/sample-org/sample-home/issues/5012",
             "comment_url": "https://github.com/sample-org/sample-home/issues/5012#issuecomment-5001"},
        ])

    def test_line_limit_counts_the_unterminated_last_line(self):
        for data, count in ((b"", 0), (b"\n" * 10000, 10000), (b"\n" * 9999 + b"x", 10000),
                            (b"\n" * 10001, 0), (b"\n" * 10000 + b"x", 0)):
            with self.subTest(size=len(data), end=data[-1:]):
                rows, problem = answer_rows(data)
                self.assertEqual(len(rows), count)
                self.assertEqual(problem, "The answer log exceeds 10000 lines." if len(data) > 10000 else None)


class AnswerTimes(unittest.TestCase):
    def test_a_row_shows_a_short_time_with_the_year_only_when_the_read_is_in_another(self):
        read_in_2031 = parse_time("2031-03-05T12:00:00Z")
        cases = (
            ("2031-03-05T11:05:00Z", "5 Mar, 11:05"),
            ("2031-12-31T23:59:59Z", "31 Dec, 23:59"),
            ("2031-01-01T00:00:00Z", "1 Jan, 00:00"),
            ("2030-12-31T23:59:59Z", "31 Dec 2030, 23:59"),
            ("2032-01-01T00:00:00Z", "1 Jan 2032, 00:00"),
        )
        for at, shown in cases:
            with self.subTest(at=at):
                line = f"{at}\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: fell\n"
                row, = answer_log_view(("read", line.encode()), None, read_in_2031)["rows"]
                self.assertEqual((row["time"], row["shown_time"]), (at, shown))


class AnswerSettings(unittest.TestCase):
    def test_folder_precedence_and_unusable_values(self):
        cases = (
            ("home", {"FELL_STATE_DIR": "/state", "XDG_STATE_HOME": "/xdg", "HOME": "/owner"}, "/state"),
            ("home", {"FELL_STATE_DIR": "", "XDG_STATE_HOME": "/xdg/", "HOME": "/owner"}, "/xdg/fell"),
            ("home", {"FELL_STATE_DIR": "state", "XDG_STATE_HOME": "xdg", "HOME": "/owner"}, "/owner/.local/state/fell"),
            ("home", {"FELL_STATE_DIR": "/\x00", "XDG_STATE_HOME": "", "HOME": "/"}, "/.local/state/fell"),
            ("home", {"FELL_STATE_DIR": "state", "XDG_STATE_HOME": "", "HOME": "owner"}, None),
            ("home", {"HOME": ""}, None),
            ("home", {}, None),
            ("sample", {"FELL_SAMPLE_DIR": "example", "FELL_STATE_DIR": "/state"}, "example"),
            ("sample", {"FELL_SAMPLE_DIR": "", "XDG_STATE_HOME": "/xdg", "HOME": "/owner"}, "sample"),
        )
        for source, env, expected in cases:
            with self.subTest(source=source, env=env):
                self.assertEqual(log_folder(env, source), expected)

    def test_new_line_count_from_the_request_cookie(self):
        cases = ((None, 4), ("", 4), ("abc", 4), ("-1", 4), ("1234567890", 4), ("5", 4),
                 ("١", 4), ("4", 0), ("3", 1), ("0003", 1), ("0", 4))
        for cookie, count in cases:
            with self.subTest(cookie=cookie):
                self.assertEqual(new_lines(4, cookie), count)
