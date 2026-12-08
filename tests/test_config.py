import unittest
from config import FLEETS, ROLES, CATS, SELF, TICKETS, ACCESS, DRIVERS, EXEC, PORTAL_ARCHIVE_CHANNELS, PORTAL_TICKETS, RETIRED_FLEET_CATEGORIES, is_retired_fleet_category

class TestLcaConfig(unittest.TestCase):
    def test_exact_counts(self):
        self.assertEqual(len(ROLES), 32)
        self.assertEqual(len(set(ROLES)), 32)
        self.assertEqual(len(CATS), 11)
        self.assertEqual(sum(map(len, CATS.values())), 55)
        self.assertEqual(sum(n.startswith('v:') for group in CATS.values() for n in group), 15)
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
            self.assertIn(fleet.upper() + ' DIVISION', RETIRED_FLEET_CATEGORIES)
            self.assertNotIn(fleet.upper() + ' DIVISION', CATS)
            self.assertIn(fleet + ' Fleet Manager', ROLES)
    def test_retired_fleet_category_name_variants(self):
        for name in ('Truck Division', 'Escort Divison', 'Bus Divison', '🚛・Truck-Division'):
            self.assertTrue(is_retired_fleet_category(name), name)
        for name in ('ASPHALT UNION MEMBERS', 'Truck Division Archive', 'Partner Truck Division'):
            self.assertFalse(is_retired_fleet_category(name), name)

    def test_shared_member_channels(self):
        channels = CATS['ASPHALT UNION MEMBERS']
        self.assertIn('📸・member-gallery', channels)
        self.assertEqual([name for name in channels if name.startswith('v:Drivers Lounge')],
                         ['v:Drivers Lounge 01', 'v:Drivers Lounge 02', 'v:Drivers Lounge 03'])
    def test_only_selected_roles(self):
        for name in ['Founder','Technical Administrator','Primary Truck','Primary Escort','Primary Bus']:
            self.assertNotIn(name, ROLES)
        self.assertEqual(len(SELF), 8)
    def test_permissions_integrity(self):
        self.assertEqual(ACCESS.keys(), CATS.keys())
        for group in ACCESS.values():
            if group is not None:
                self.assertTrue(set(group).issubset(set(ROLES)))
        for kind, allowed in TICKETS.items():
            self.assertTrue(allowed)
            self.assertTrue(set(allowed).issubset(set(ROLES)))
        self.assertTrue(set(EXEC).issubset(set(ROLES)))

if __name__ == '__main__':
    unittest.main()
