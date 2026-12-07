import unittest
from config import FLEETS, ROLES, CATS, SELF, TICKETS, ACCESS, DRIVERS, EXEC, PORTAL_ARCHIVE_CHANNELS, PORTAL_TICKETS

class TestLcaConfig(unittest.TestCase):
    def test_exact_counts(self):
        self.assertEqual(len(ROLES), 32)
        self.assertEqual(len(set(ROLES)), 32)
        self.assertEqual(len(CATS), 14)
        self.assertEqual(sum(map(len, CATS.values())), 70)
        self.assertEqual(sum(n.startswith('v:') for group in CATS.values() for n in group), 22)
    def test_portal_channels_are_retired(self):
        for category, retired in PORTAL_ARCHIVE_CHANNELS.items():
            self.assertTrue(retired.isdisjoint(CATS[category]))
        self.assertIn('🎫・apply-now', CATS['RECRUITMENT'])
        self.assertIn('🎫・create-ticket', CATS['SUPPORT'])
        self.assertTrue(set(PORTAL_TICKETS).issubset(TICKETS))

    def test_three_active_fleets(self):
        self.assertEqual(FLEETS, ['Truck', 'Escort', 'Bus'])
        for fleet in FLEETS:
            self.assertIn(fleet + ' Driver', ROLES)
            self.assertIn(fleet.upper() + ' DIVISION', CATS)
            self.assertIn(fleet + ' Fleet Manager', ROLES)
    def test_fleet_galleries(self):
        for fleet in FLEETS:
            self.assertIn('📸・' + fleet.lower() + '-gallery', CATS[fleet.upper() + ' DIVISION'])
    def test_only_selected_roles(self):
        for name in ['Founder','Technical Administrator','Primary Truck','Primary Escort','Primary Bus']:
            self.assertNotIn(name, ROLES)
        self.assertEqual(len(SELF), 8)
    def test_permissions_integrity(self):
        self.assertEqual(len(ACCESS), len(CATS))
        for group in ACCESS:
            if group is not None:
                self.assertTrue(set(group).issubset(set(ROLES)))
        for kind, allowed in TICKETS.items():
            self.assertTrue(allowed)
            self.assertTrue(set(allowed).issubset(set(ROLES)))
        self.assertTrue(set(EXEC).issubset(set(ROLES)))

if __name__ == '__main__':
    unittest.main()
