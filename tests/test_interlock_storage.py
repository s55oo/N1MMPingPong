import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from helpers import make_lamp
from pingpong_common import read_n1mm_master
from pingpong_enrollment import Enrollment, Membership
from pingpong_lamp_interlock import LampInterlock


class StorageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_windows_network_master_ini_encodings(self):
        path = self.root / "N1MM Logger.ini"
        text = "[NetworkStatus]\r\nIsNetworkMaster=True\r\n"
        for encoding in ("utf-8", "utf-8-sig", "utf-16"):
            path.write_bytes(text.encode(encoding))
            self.assertTrue(read_n1mm_master(path), encoding)

    def test_crash_between_membership_and_first_vote_keeps_legacy_floor(self):
        app = make_lamp(settings=SimpleNamespace(path=self.root / "pingpong.ini"))
        state = self.root / "state"
        Enrollment(state / "membership.json", "a", ()).accept(Membership("a", 2, frozenset("ab")))
        old = self.root / "interlock-ballot.json"
        for _ in range(2):
            old.write_text("broken")
            lock = LampInterlock(app, host="a", automatic=True, state_dir=state)
            self.assertIsNone(lock.session)
        old.write_text('[14, "old"]')
        lock = LampInterlock(app, host="a", automatic=True, state_dir=state)
        self.assertEqual(lock.session.voter.promised.term, 14)
        self.assertEqual(lock.session.roster, frozenset("ab"))

    def test_failed_replace_preserves_committed_roster(self):
        path = self.root / "membership.json"
        store = Enrollment(path, "a", ())
        first = Membership("a", 1, frozenset("ab"))
        store.accept(first)
        with patch("pingpong_enrollment.os.replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                store.retire({"b"}, {"a"})
        self.assertEqual(store.record, first)
        self.assertEqual(Enrollment(path, "a", ()).record, first)

    def test_deleted_used_roster_does_not_rebootstrap(self):
        app = make_lamp(settings=SimpleNamespace(path=self.root / "pingpong.ini"))
        (self.root / "ballot.json").write_text('[2, "old"]')
        lock = LampInterlock(app, host="a", automatic=True, state_dir=self.root)
        self.assertIsNone(lock.session)
        self.assertIn("locked", lock.notice())

    def test_older_roster_next_to_newer_ballot_holds_keys_after_restart(self):
        from pingpong_interlock import Ballot
        from pingpong_interlock_session import PromiseFile

        store = Enrollment(self.root / "membership.json", "a", ())
        store.accept(Membership("a", 2, frozenset("abc")))
        PromiseFile(self.root / "ballot.json", store).save(Ballot(4, "A"))
        store.accept(Membership("a", 1, frozenset("ab")))  # Restore only an older roster.
        app = make_lamp(settings=SimpleNamespace(path=self.root / "pingpong.ini"))
        lock = LampInterlock(app, host="a", automatic=True, state_dir=self.root)
        self.assertIsNone(lock.session)

    def test_restored_publisher_reconciles_surviving_newer_revision(self):
        store = Enrollment(self.root / "membership.json", "a", ())
        store.accept(Membership("a", 2, frozenset("abd")))
        survivor = Membership("a", 5, frozenset("abc"))
        self.assertEqual(store.update({"a", "b"}, {"a"}, {"b": survivor.encode()}), "")
        self.assertEqual(store.record, Membership("a", 6, frozenset("abcd")))
