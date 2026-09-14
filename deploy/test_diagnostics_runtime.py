"""Focused non-network request framing tests; no credentials or production calls."""
import json
import socket
import unittest
from diagnostics_runtime import parse_request,receive

class Contract(unittest.TestCase):
    def test_allowed(self):
        for operation in ('overview','logs'):
            self.assertEqual(parse_request(json.dumps({'operation':operation})),operation)
    def test_reject(self):
        for raw in ('{}','[]','{"operation":"sql"}','{"operation":"logs","url":"x"}','{"operation":"logs","operation":"overview"}'):
            with self.assertRaises((ValueError,TypeError)):
                parse_request(raw)
    def test_frames(self):
        for raw,valid in ((b'{}\n',True),(b'{}\n{}\n',False),(b'x'*257+b'\n',False)):
            left,right=socket.socketpair()
            try:
                left.sendall(raw);left.shutdown(socket.SHUT_WR)
                if valid:self.assertEqual(receive(right,256),b'{}')
                else:
                    with self.assertRaises(ValueError):receive(right,256)
            finally:left.close();right.close()

if __name__=='__main__':unittest.main()
