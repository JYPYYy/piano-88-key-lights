"""待下发 Wi-Fi 配置暂存的回归。重点是口令不外泄、幂等、过期和落盘后自动清除。"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import config, wifi_provision

DEVICE = 'pf0f5bd7685dc'
SSID = 'lab-backup'
PASSWORD = 'correct horse 9'


class WifiProvisionTests(unittest.TestCase):
    def setUp(self):
        wifi_provision.clear(DEVICE)

    def tearDown(self):
        wifi_provision.clear(DEVICE)

    def test_status_never_returns_the_password(self):
        staged = wifi_provision.stage(DEVICE, 2, SSID, PASSWORD)
        for payload in (staged, wifi_provision.status(DEVICE)):
            self.assertNotIn('password', payload)
            self.assertNotIn(PASSWORD, repr(payload))
        self.assertEqual(staged['slot'], 2)
        self.assertEqual(staged['ssid'], SSID)

    def test_device_take_returns_credentials_once_staged(self):
        self.assertIsNone(wifi_provision.take(DEVICE))
        wifi_provision.stage(DEVICE, 2, SSID, PASSWORD)
        item = wifi_provision.take(DEVICE)
        self.assertEqual(item, {'slot': 2, 'ssid': SSID, 'password': PASSWORD})
        # 保存失败要能再取一次重试，所以取走不立即作废。
        self.assertIsNotNone(wifi_provision.take(DEVICE))
        self.assertEqual(wifi_provision.status(DEVICE)['delivered'], 2)

    def test_slot_report_matching_the_staged_ssid_clears_the_password(self):
        wifi_provision.stage(DEVICE, 2, SSID, PASSWORD)
        wifi_provision.note_slot_report(DEVICE, {1: 'home', 2: 'something-else'})
        self.assertTrue(wifi_provision.status(DEVICE)['staged'])
        wifi_provision.note_slot_report(DEVICE, {1: 'home', 2: SSID})
        self.assertFalse(wifi_provision.status(DEVICE)['staged'])
        self.assertIsNone(wifi_provision.take(DEVICE))

    def test_expiry_drops_the_credential(self):
        wifi_provision.stage(DEVICE, 1, SSID, PASSWORD, ttl_s=-1)
        self.assertFalse(wifi_provision.status(DEVICE)['staged'])
        self.assertIsNone(wifi_provision.take(DEVICE))

    def test_restaging_replaces_rather_than_accumulates(self):
        wifi_provision.stage(DEVICE, 1, 'first', PASSWORD)
        wifi_provision.stage(DEVICE, 2, SSID, PASSWORD)
        self.assertEqual(wifi_provision.status(DEVICE)['ssid'], SSID)
        self.assertEqual(wifi_provision.take(DEVICE)['slot'], 2)

    def test_rejects_bad_slot_ssid_and_password_lengths(self):
        for slot, ssid, password in (
            (0, SSID, PASSWORD), (3, SSID, PASSWORD),
            (1, '', PASSWORD), (1, 'x' * 33, PASSWORD),
            (1, SSID, 'short'), (1, SSID, 'y' * 64),
        ):
            with self.assertRaises(wifi_provision.WifiProvisionError):
                wifi_provision.stage(DEVICE, slot, ssid, password)
        # 多字节 SSID 按字节算，不按字符算。
        with self.assertRaises(wifi_provision.WifiProvisionError):
            wifi_provision.stage(DEVICE, 1, '中' * 11, PASSWORD)

    def test_command_action_whitelist_covers_both_slots(self):
        self.assertIn('wifi_slot', config.ALLOWED_COMMANDS)
        self.assertEqual(set(config.ALLOWED_WIFI_SLOT_ACTIONS),
                         {'save1', 'save2', 'try1', 'try2'})


if __name__ == '__main__':
    unittest.main()
