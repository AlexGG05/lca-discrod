import io
import json
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from urllib.error import HTTPError

from portal_sync import PortalHTTPError, apply_member_roles, fetch_roles, remove_account_roles, role_catalogue


class PortalSyncTest(unittest.IsolatedAsyncioTestCase):
    def test_posts_role_catalogue_and_reads_assignments(self):
        role = SimpleNamespace(id=123456789012345678, name='Asphalt Union Member', is_assignable=lambda: True)
        permissions = SimpleNamespace(manage_roles=True)
        guild = SimpleNamespace(roles=[role], me=SimpleNamespace(guild_permissions=permissions))
        roles = role_catalogue(guild)
        permissions.manage_roles = False
        self.assertFalse(role_catalogue(guild)[0]['assignable'])
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps({
            'members': {'234567890123456789': [str(role.id)]},
        }).encode()
        with patch('portal_sync.build_opener', return_value=opener):
            self.assertEqual(fetch_roles('https://portal.example', 'test' * 8, roles), ({
                234567890123456789: {role.id},
            }, {}))
        req = opener.open.call_args.args[0]
        self.assertEqual(req.get_method(), 'POST')
        self.assertEqual(json.loads(req.data), {
            'roles': [{'id': str(role.id), 'name': 'Asphalt Union Member', 'assignable': True}],
        })

    def test_docker_sync_uses_only_the_private_service_alias_without_proxy(self):
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = b'{"members":{}}'
        with patch('portal_sync.build_opener', return_value=opener) as build:
            self.assertEqual(fetch_roles('https://portal.example', 'test' * 8, [], 'http://asphalt-union-portal:3000'), ({}, {}))
            self.assertEqual(opener.open.call_args.args[0].full_url,
                             'http://asphalt-union-portal:3000/api/fleet?action=discord-roles')
            self.assertEqual(build.call_args.args[1].proxies, {})
            with self.assertRaises(ValueError):
                fetch_roles('https://portal.example', 'test' * 8, [], 'http://another-host:3000')

    def test_portal_rejection_reports_status_without_echoing_body(self):
        opener = MagicMock()
        opener.open.side_effect = HTTPError(
            'https://portal.example', 401, 'Unauthorized', {},
            io.BytesIO(b'{"error":"invalid-bot-token","detail":"sensitive test value"}'),
        )
        with patch('portal_sync.build_opener', return_value=opener):
            with self.assertRaisesRegex(PortalHTTPError, r'^HTTP 401: verify the same FLEET_BOT_SYNC_SECRET[^:]*$'):
                fetch_roles('https://portal.example', 'test' * 8, [])

    async def test_removal_preserves_roles_granted_outside_the_portal(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE portal_managed_roles(origin,guild_id,user_id,role_id,PRIMARY KEY(origin,guild_id,user_id,role_id))')
            roles = {i: SimpleNamespace(id=i, name=str(i), is_assignable=lambda: True) for i in (10, 20, 30)}
            guild = SimpleNamespace(id=1, get_role=roles.get)
            member = SimpleNamespace(id=2, guild=guild, pending=False, roles=[roles[10]], add_roles=AsyncMock(), remove_roles=AsyncMock())
            await apply_member_roles(db, 'https://portal.example', member, {10, 20})
            member.add_roles.assert_awaited_once_with(roles[20], reason='Asphalt Union Fahrerportal')
            member.roles.append(roles[20])
            await apply_member_roles(db, 'https://portal.example', member, {30})
            member.remove_roles.assert_awaited_once_with(roles[20], reason='Asphalt Union Fahrerportal')
            self.assertEqual(db.execute('SELECT role_id FROM portal_managed_roles').fetchall(), [(30,)])


    async def test_onboarding_replaces_guest_after_community_role_is_granted(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE portal_managed_roles(origin,guild_id,user_id,role_id,PRIMARY KEY(origin,guild_id,user_id,role_id))')
            guest = SimpleNamespace(id=10, name='Guest', is_assignable=lambda: True)
            community = SimpleNamespace(id=20, name='Community Member', is_assignable=lambda: True)
            guild = SimpleNamespace(id=1, get_role={10: guest, 20: community}.get)
            member = SimpleNamespace(id=2, guild=guild, pending=True, roles=[guest],
                                     add_roles=AsyncMock(), remove_roles=AsyncMock())
            await apply_member_roles(db, 'https://portal.example', member, {20})
            member.add_roles.assert_not_awaited()
            member.remove_roles.assert_not_awaited()
            member.pending = False
            await apply_member_roles(db, 'https://portal.example', member, {20})
            member.add_roles.assert_awaited_once_with(community, reason='Asphalt Union Fahrerportal')
            member.remove_roles.assert_awaited_once_with(guest, reason='Asphalt Union Fahrerportal: community onboarding')

    async def test_account_removal_clears_all_ordinary_assignable_roles(self):
        def role(default=False, managed=False, assignable=True):
            return SimpleNamespace(is_default=lambda: default, managed=managed,
                                   is_assignable=lambda: assignable)
        ordinary = role()
        above_bot = role(assignable=False)
        member = SimpleNamespace(roles=[role(default=True), role(managed=True), ordinary, above_bot],
                                 remove_roles=AsyncMock())
        self.assertFalse(await remove_account_roles(member))
        member.remove_roles.assert_awaited_once_with(ordinary, reason='Asphalt Union Fahrerportal: account deleted')
        member.roles = [role(default=True), role(managed=True)]
        self.assertTrue(await remove_account_roles(member))
