import unittest

from tools.build_door_first_model import bundle_id


class ParallelBundleIdentityTests(unittest.TestCase):
    def test_same_second_different_components_cannot_alias_a_hot_reload(self):
        now='2026-11-03T04:00:00.000000Z'
        first=bundle_id(b'door-a',b'clearance-a',now)
        self.assertNotEqual(first,bundle_id(b'door-a',b'clearance-b',now))
        self.assertNotEqual(first,bundle_id(b'door-b',b'clearance-a',now))
        self.assertEqual(first,bundle_id(b'door-a',b'clearance-a',now))


if __name__=='__main__':unittest.main()
