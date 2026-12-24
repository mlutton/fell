"""The stop decisions, by value."""

import unittest

from fell.core import stopping
from fell.core.answer import answer_result


class Stopping(unittest.TestCase):
    def test_stops_after_each_signal(self):
        cases = (
            (0, "SIGINT", 1), (0, "SIGTERM", 1), (0, "SIGHUP", 1),
            (1, "SIGINT", 2), (1, "SIGTERM", 2), (1, "SIGHUP", 1),
            (2, "SIGINT", 3), (2, "SIGTERM", 3), (2, "SIGHUP", 2),
        )
        for stops, name, expected in cases:
            with self.subTest(stops=stops, name=name):
                self.assertEqual(stopping.stops_after(stops, name), expected)

    def test_command_action(self):
        cases = (
            (stopping.TICKET_READ, 0, "leave"), (stopping.TICKET_READ, 1, "kill"), (stopping.TICKET_READ, 2, "kill"),
            (stopping.ANSWER, 0, "leave"), (stopping.ANSWER, 1, "wait"), (stopping.ANSWER, 2, "kill"),
            (stopping.ANSWER, 3, "kill"), ("other", 1, "kill"),
        )
        for kind, stops, expected in cases:
            with self.subTest(kind=kind, stops=stops):
                self.assertEqual(stopping.command_action(kind, stops), expected)

    def test_may_start(self):
        for stops, expected in ((0, True), (1, False), (2, False)):
            with self.subTest(stops=stops):
                self.assertIs(stopping.may_start(stops), expected)

    def test_ended_line_for_each_result(self):
        link = "https://github.com/sample-org/sample-home/issues/5012#issuecomment-1"
        start = "fell: the answer on ticket 5012 ended: "
        cases = (
            (("exited", 0, link + "\n", ""), f"posted {link}"),
            (("exited", 1, "", "no scope\nmore\n"), "refused: no scope"),
            (("exited", 2, "", "bad use\n"), "refused: bad use"),
            (("not_started", None, "", ""), "not posted"),
            (("timeout", None, "", ""), "unknown; check ticket 5012 on GitHub"),
            (("exited", 4, "", "lost"), "unknown; check ticket 5012 on GitHub"),
        )
        for result, expected in cases:
            with self.subTest(result=result):
                self.assertEqual(stopping.ended_line(5012, *answer_result(*result)), start + expected)

    def test_end_report(self):
        link = "https://github.com/sample-org/sample-home/issues/5012#issuecomment-1"
        posted = ("exited", 0, link + "\n", "")
        start = "fell: the answer on ticket 5012 ended: "
        cases = (
            ((True, posted, True), stopping.killed_line(5012)),
            ((True, None, False), stopping.killed_line(5012)),
            ((False, posted, True), f"{start}posted {link}"),
            ((False, None, True), f"{start}unknown; check ticket 5012 on GitHub"),
            ((False, None, False), f"{start}not posted"),
        )
        for facts, expected in cases:
            with self.subTest(facts=facts):
                self.assertEqual(stopping.end_report(5012, *facts), expected)

    def test_waiting_and_killed_lines(self):
        self.assertEqual(
            stopping.waiting_line(300),
            "fell: waiting for an answer that is still posting, at most 300 s; stop again to end it now",
        )
        self.assertEqual(
            stopping.killed_line(5012),
            "fell: ended the answer command on ticket 5012; it may have posted: check the ticket on GitHub",
        )


if __name__ == "__main__":
    unittest.main()
