# SPDX-License-Identifier: GPL-2.0-or-later
"""QMP stream ordering independent of the host's link timing."""
from io import BytesIO
import json
import unittest
from unittest.mock import patch

from board_lab import monitor


class Monitor(unittest.TestCase):
    def test_events_never_replace_greeting_or_command_replies(self):
        incoming = BytesIO(
            b'{"event":"NIC_RX_FILTER_CHANGED"}\n'
            b'{"QMP":{}}\n'
            b'{"return":{},"id":1}\n'
            b'{"event":"RESET"}\n'
            b'{"return":{"status":"paused"},"id":2}\n'
        )
        with patch("tools.qmp.socket.socket") as factory:
            client = factory.return_value.__enter__.return_value
            client.makefile.return_value = incoming
            with monitor("unused") as send:
                self.assertEqual(send("query-status"), {"status": "paused"})
            sent = [json.loads(call.args[0])["execute"] for call in client.sendall.call_args_list]
            self.assertEqual(sent, ["qmp_capabilities", "query-status"])

    def test_mismatched_reply_is_rejected(self):
        with patch("tools.qmp.socket.socket") as factory:
            client = factory.return_value.__enter__.return_value
            client.makefile.return_value = BytesIO(b'{"QMP":{}}\n{"return":{},"id":2}\n')
            with self.assertRaisesRegex(RuntimeError, "Unexpected QMP reply"):
                with monitor("unused"):
                    self.fail("Unexpected response was accepted")

    def test_fragments_share_a_single_reply_deadline(self):
        class Fragmented(BytesIO):
            elapsed = 0

            def read1(self, size):
                self.elapsed += 0.04
                return super().read1(min(size, 12))

        incoming = Fragmented(
            b'{"QMP":{}}\n'
            b'{"return":{},"id":1}\n'
            b'{"return":{"status":"paused"},"id":2}\n'
        )
        with (
            patch("tools.qmp.socket.socket") as factory,
            patch("tools.qmp.monotonic", lambda: incoming.elapsed),
        ):
            client = factory.return_value.__enter__.return_value
            client.makefile.return_value = incoming
            with monitor("unused", timeout=0.1) as send:
                with self.assertRaisesRegex(TimeoutError, "QMP timed out"):
                    send("query-status")
