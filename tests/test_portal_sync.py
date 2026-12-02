import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from portal_sync import apply_member_roles


class PortalSyncTest(unittest.IsolatedAsyncioTestCase):
    async def test_removal_preserves_roles_granted_outside_the_portal(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE portal_managed_roles(origin,guild_id,user_id,role_id,PRIMARY KEY(origin,guild_id,user_id,role_id))')
            roles = {i: SimpleNamespace(id=i, is_assignable=lambda: True) for i in (10, 20, 30)}
            guild = SimpleNamespace(id=1, get_role=roles.get)
            member = SimpleNamespace(id=2, guild=guild, roles=[roles[10]], add_roles=AsyncMock(), remove_roles=AsyncMock())
            await apply_member_roles(db, 'https://portal.example', member, {10, 20})
            member.add_roles.assert_awaited_once_with(roles[20], reason='LCA Fahrerportal')
            member.roles.append(roles[20])
            await apply_member_roles(db, 'https://portal.example', member, {30})
            member.remove_roles.assert_awaited_once_with(roles[20], reason='LCA Fahrerportal')
            self.assertEqual(db.execute('SELECT role_id FROM portal_managed_roles').fetchall(), [(30,)])
