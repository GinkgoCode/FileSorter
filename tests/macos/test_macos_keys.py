"""Simulate Apple's framework boundary. No native library or Keychain calls."""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[2] / "src"), *sys.path]):
    from platforms import macos_keys as keys


TEAM = "TEST123456"
GROUP = TEAM + ".tests.FileSorter"
FIXTURE = bytes(range(32))


class FakeData(bytes):
    @classmethod
    def dataWithBytes_length_(cls, data, size):
        return cls(data[:size])


class KeychainTests(unittest.TestCase):
    def setUp(self):
        self.generate = self.enterContext(patch.object(keys.secrets, "token_bytes", return_value=FIXTURE))
        bridge = object.__new__(keys._Security)
        bridge.data = FakeData
        bridge.context = Mock()
        self.context = bridge.context.alloc.return_value.init.return_value
        s = self.s = bridge.s = Mock()
        s.errSecItemNotFound = -25300
        s.errSecDuplicateItem = -25299
        self.info = {s.kSecCodeInfoTeamIdentifier: TEAM,
                     s.kSecCodeInfoEntitlementsDict: {"keychain-access-groups": [GROUP]}}
        s.SecCodeCopySelf.return_value = (0, "code")
        s.SecCodeCheckValidity.return_value = 0
        s.SecCodeCopyStaticCode.return_value = (0, "static")
        s.SecCodeCopySigningInformation.return_value = (0, self.info)
        self.item = {
            s.kSecAttrService: "GinkgoCode.FileSorter.History", s.kSecAttrAccount: "v4",
            s.kSecAttrAccessible: s.kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
            s.kSecAttrAccessGroup: GROUP, s.kSecAttrSynchronizable: False,
            s.kSecValueData: FakeData(FIXTURE),
        }
        self.missing = (s.errSecItemNotFound, None)
        s.SecItemCopyMatching.return_value = (0, self.item)
        s.SecItemAdd.return_value = (0, None)
        self.store = keys.MacOSKeyStore(team_id=TEAM, access_group=GROUP, backend=bridge)

    def tearDown(self):
        self.s.SecItemUpdate.assert_not_called()
        self.s.SecItemDelete.assert_not_called()

    def create(self):
        return self.store.for_new_batch(allow_create=True)

    def test_missing_bridge_has_no_fallback(self):
        with patch.object(sys, "platform", "darwin"), patch.dict(sys.modules, {"Security": None}):
            with self.assertRaises(keys.KeyStoreError):
                keys.MacOSKeyStore(team_id=TEAM, access_group=GROUP)
        self.generate.assert_not_called()

    def test_authorization_rechecked_before_add(self):
        self.s.SecCodeCheckValidity.side_effect = [0, -67062]
        self.s.SecItemCopyMatching.return_value = self.missing
        with self.assertRaises(keys.KeyStoreError):
            self.create()
        self.s.SecItemCopyMatching.assert_called_once()
        self.s.SecItemAdd.assert_not_called()

    def test_unsigned_or_invalid_signatures_block_queries(self):
        self.s.SecCodeCheckValidity.return_value = -67062
        with self.assertRaises(keys.KeyStoreError):
            self.create()
        self.s.SecItemCopyMatching.assert_not_called()
        self.s.SecItemAdd.assert_not_called()

    def test_wrong_team_or_access_group(self):
        for team, groups in (("OTHER", [GROUP]), (TEAM, []), (TEAM, ["other"]), (TEAM, GROUP)):
            self.info[self.s.kSecCodeInfoTeamIdentifier] = team
            self.info[self.s.kSecCodeInfoEntitlementsDict]["keychain-access-groups"] = groups
            with self.assertRaises(keys.KeyStoreError):
                self.create()
        self.s.SecItemCopyMatching.assert_not_called()
        self.generate.assert_not_called()

    def test_no_implicit_group(self):
        for group in ("", "*", TEAM + ".*", "OTHER12345.tests"):
            with self.assertRaises(keys.KeyStoreError):
                keys.MacOSKeyStore(team_id=TEAM, access_group=group, backend=Mock())

    def test_missing_never_creates_by_default(self):
        self.s.SecItemCopyMatching.return_value = self.missing
        for method in (self.store.read, self.store.for_new_batch):
            with self.assertRaises(keys.KeyMissing):
                method()
        self.generate.assert_not_called()
        self.s.SecItemAdd.assert_not_called()

    def test_reuse_exact_noninteractive_query(self):
        self.assertEqual(self.create(), FIXTURE)
        s = self.s
        query, out = s.SecItemCopyMatching.call_args.args
        self.assertIsNone(out)
        self.assertEqual(query[s.kSecMatchLimit], s.kSecMatchLimitOne)
        self.assertTrue(query[s.kSecReturnData] and query[s.kSecReturnAttributes])
        self.assertNotIn(s.kSecValueData, query)
        self.context.setInteractionNotAllowed_.assert_called_once_with(True)
        self.generate.assert_not_called()
        s.SecItemAdd.assert_not_called()

    def test_init_local_only_and_readback(self):
        s = self.s
        s.SecItemCopyMatching.side_effect = [self.missing, (0, self.item)]
        self.assertEqual(self.create(), FIXTURE)
        self.generate.assert_called_once_with(32)
        s.SecItemAdd.assert_called_once()
        write = s.SecItemAdd.call_args.args[0]
        for query in (write, *(call.args[0] for call in s.SecItemCopyMatching.call_args_list)):
            self.assertEqual(query[s.kSecClass], s.kSecClassGenericPassword)
            self.assertEqual(query[s.kSecAttrService], "GinkgoCode.FileSorter.History")
            self.assertEqual(query[s.kSecAttrAccount], "v4")
            self.assertEqual(query[s.kSecAttrAccessGroup], GROUP)
            self.assertIs(query[s.kSecUseDataProtectionKeychain], True)
            self.assertIs(query[s.kSecAttrSynchronizable], False)
            self.assertIs(query[s.kSecUseAuthenticationContext], self.context)
        self.assertEqual(write[s.kSecAttrAccessible], s.kSecAttrAccessibleWhenUnlockedThisDeviceOnly)
        self.assertEqual(write[s.kSecValueData], FIXTURE)
        self.assertNotIn(s.kSecMatchLimit, write)

    def test_duplicate_reuses_winner(self):
        winner = b"x" * 32
        self.item[self.s.kSecValueData] = winner
        self.s.SecItemCopyMatching.side_effect = [self.missing, (0, self.item)]
        self.s.SecItemAdd.return_value = (self.s.errSecDuplicateItem, None)
        self.assertEqual(self.create(), winner)
        self.s.SecItemAdd.assert_called_once()

    def test_readback_missing_or_changed(self):
        self.item[self.s.kSecValueData] = b"x" * 32
        for result in (self.missing, (0, self.item)):
            self.s.SecItemCopyMatching.side_effect = [self.missing, result]
            self.s.SecItemAdd.reset_mock()
            with self.assertRaises(keys.KeyStoreError) as caught:
                self.create()
            self.assertNotIsInstance(caught.exception, keys.KeyMissing)
            self.s.SecItemAdd.assert_called_once()

    def test_lock_cancel_denied_and_unknown_are_not_absence(self):
        for status in (-25308, -128, -25293, -34018, -9999):
            self.s.SecItemCopyMatching.return_value = (status, None)
            with self.subTest(status=status), self.assertRaises(keys.KeyStoreError) as caught:
                self.create()
            self.assertNotIsInstance(caught.exception, keys.KeyMissing)
        self.s.SecItemAdd.assert_not_called()
        self.generate.assert_not_called()

    def test_reject_wrong_attributes_or_payload(self):
        s = self.s
        for field, bad in ((s.kSecAttrAccessGroup, "other"), (s.kSecAttrAccount, "v3"),
                           (s.kSecAttrService, "other"), (s.kSecAttrAccessible, "other"),
                           (s.kSecAttrSynchronizable, True), (s.kSecAttrSynchronizable, None),
                           (s.kSecValueData, b"short"), (s.kSecValueData, "x" * 32)):
            with patch.dict(self.item, {field: bad}), self.assertRaises(keys.KeyStoreError):
                self.create()
        s.SecItemAdd.assert_not_called()

    def test_failed_add_not_retried(self):
        self.s.SecItemCopyMatching.return_value = self.missing
        self.s.SecItemAdd.return_value = (-25308, None)
        with self.assertRaises(keys.KeyStoreError):
            self.create()
        self.s.SecItemAdd.assert_called_once()

    def test_bridge_error_redacted(self):
        self.s.SecItemCopyMatching.return_value = self.missing
        self.s.SecItemAdd.side_effect = RuntimeError(repr(FIXTURE))
        with self.assertRaises(keys.KeyStoreError) as caught:
            self.create()
        self.assertNotIn(repr(FIXTURE), str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)
