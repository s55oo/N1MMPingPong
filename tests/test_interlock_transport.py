"""Exercise discovery's actual decoding and transport recovery callbacks."""
import threading
import time
import unittest
from unittest.mock import Mock, patch

from helpers import make_lamp
from pingpong_interlock import Turn
from pingpong_interlock_net import Frame
import pingpong_net as net


class DiscoveryInterlockTest(unittest.TestCase):
    def test_foreign_signatures_are_diagnostic_only_and_receiver_recovers(self):
        app = make_lamp()
        app.started = time.time()
        app.n1mm_master = False
        stop = threading.Event()
        key = b"another network"
        frame = Frame("fence", "OTHER", "*", "*", Turn("test", 0)).encode()
        sends = [
            net.seal(net.make_hello("OTHER", "other-master", [], True, n1mm_master="1"), key=key),
            net.seal(frame, key=key),
            net.make_hello("LOCAL", "local-run", [], True, n1mm_master="0"),
            frame,
        ]
        address = ("192.0.2.23", 46070)
        received = []
        def receive(_):
            data = sends.pop(0)
            if not sends:
                stop.set()
            return data, address

        broken, recovered = Mock(), Mock()
        broken.recvfrom.side_effect = OSError("interface removed")
        recovered.recvfrom.side_effect = receive
        with (patch.object(net, "open_socket", side_effect=[OSError("port busy"), broken, recovered]) as bind,
              patch.object(net, "local_networks", return_value=[]),
              patch.object(stop, "wait", return_value=False),
              patch.dict(net.AUTH, key=b""), patch.dict(net.AUTH_SEEN), patch.dict(net.AUTH_NAMES),
              patch.object(net, "AUTH_SAMPLES", [])):
            net.discovery_loop(46070, app.node_id, lambda: {"local_n1mm": False}, lambda _: None,
                               app.on_hello, stop, on_interlock=lambda ip, msg: received.append((ip, msg)))
        self.assertEqual(bind.call_count, 3)
        broken.close.assert_called_once()
        recovered.close.assert_called_once()
        self.assertEqual(app.peers["OTHER"].host, "other-master")
        self.assertFalse(app.peers["OTHER"].interlock_domain)
        self.assertTrue(app.peers["LOCAL"].interlock_domain)
        self.assertIsNot(app._pick_master(time.time()), app.peers["OTHER"])
        self.assertEqual(received, [(address[0], Frame.decode(frame))])
