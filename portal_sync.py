"""Read the portal's role assignments and manage only roles added by this integration."""
import json
import re
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def role_catalogue(guild):
    can_manage_roles = guild.me is not None and guild.me.guild_permissions.manage_roles
    return [
        {'id': str(role.id), 'name': role.name, 'assignable': can_manage_roles and role.is_assignable()}
        for role in guild.roles
    ]


def fetch_roles(origin, secret, roles):
    url = urlsplit(origin)
    if (url.scheme != 'https' or not url.hostname or url.username or url.password
            or url.path.rstrip('/') or url.query or url.fragment or len(secret) < 32):
        raise ValueError('Portal role sync requires an HTTPS origin and a shared secret')
    req = Request(
        origin.rstrip('/') + '/api/fleet?action=discord-roles',
        data=json.dumps({'roles': roles}).encode(),
        headers={
            'Authorization': f'Bearer {secret}',
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        },
        method='POST',
    )
    with build_opener(NoRedirect()).open(req, timeout=15) as response:
        payload = response.read(8 * 1024 * 1024 + 1)
    if len(payload) > 8 * 1024 * 1024:
        raise ValueError('Portal role snapshot too large')
    members = json.loads(payload)['members']
    snowflake = re.compile(r'[0-9]{17,20}')
    if not isinstance(members, dict) or any(
        not snowflake.fullmatch(user) or not isinstance(roles, list)
        or any(not isinstance(role, str) or not snowflake.fullmatch(role) for role in roles)
        for user, roles in members.items()
    ):
        raise ValueError('Invalid portal role snapshot')
    return {int(user): {int(role) for role in roles} for user, roles in members.items()}


async def apply_member_roles(db, origin, member, desired):
    key = (origin, member.guild.id, member.id)
    owned = {row[0] for row in db.execute(
        'SELECT role_id FROM portal_managed_roles WHERE origin=? AND guild_id=? AND user_id=?', key)}
    present = {role.id for role in member.roles}
    for role_id in sorted(owned - desired):
        role = member.guild.get_role(role_id)
        if role and role_id in present:
            if not role.is_assignable():
                continue
            await member.remove_roles(role, reason='LCA Fahrerportal')
        db.execute('DELETE FROM portal_managed_roles WHERE origin=? AND guild_id=? AND user_id=? AND role_id=?',
                   (*key, role_id))
    for role_id in sorted(desired - present):
        role = member.guild.get_role(role_id)
        if not role or not role.is_assignable():
            continue
        await member.add_roles(role, reason='LCA Fahrerportal')
        db.execute('INSERT OR IGNORE INTO portal_managed_roles VALUES (?,?,?,?)', (*key, role_id))
