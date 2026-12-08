"""Read the portal's role assignments and manage only roles added by this integration."""
import json
import re
from uuid import UUID
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class PortalHTTPError(Exception):
    pass


def portal_error(exc):
    try:
        payload = json.loads(exc.read(4096))
        code = payload.get('error') if isinstance(payload, dict) else None
    except (OSError, ValueError):
        code = None
    reason = {
        'invalid-bot-token': 'verify the same FLEET_BOT_SYNC_SECRET (at least 32 characters) in both projects',
        'email-verification-required': 'the website may be running an older image without role catalogue support',
        'invalid-discord-role-catalogue': 'the website rejected the Discord role catalogue',
    }.get(code if isinstance(code, str) else None)
    if reason is None:
        if 300 <= exc.code < 400:
            reason = 'FLEET_PORTAL_URL must be the final HTTPS origin without a redirect'
        elif exc.code == 403:
            reason = 'the website or its reverse proxy refused the role sync request'
        else:
            reason = 'verify the website and its proxy logs for the role sync request'
    return PortalHTTPError(f'HTTP {exc.code}: {reason}')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def role_catalogue(guild):
    can_manage_roles = guild.me is not None and guild.me.guild_permissions.manage_roles
    catalogue = []
    for role in guild.roles:
        name = role.name
        # A portal release deployed before the rebrand still matches this name.
        if name.strip().casefold() in ('au member', 'lca member'):
            name = 'Asphalt Union Member'
        catalogue.append({
            'id': str(role.id),
            'name': name,
            'assignable': can_manage_roles and role.is_assignable(),
        })
    return catalogue


def fetch_roles(origin, secret, roles, sync_origin="", completed=()):
    url = urlsplit(origin)
    if (url.scheme != 'https' or not url.hostname or url.username or url.password
            or url.path.rstrip('/') or url.query or url.fragment or len(secret) < 32):
        raise ValueError('Portal role sync requires an HTTPS origin and a shared secret')
    if sync_origin and sync_origin != 'http://asphalt-union-portal:3000':
        raise ValueError('The Docker role sync URL must be http://asphalt-union-portal:3000')
    endpoint = sync_origin or origin.rstrip('/')
    handlers = [NoRedirect()]
    if sync_origin:
        handlers.append(ProxyHandler({}))
    req = Request(
        endpoint + '/api/fleet?action=discord-roles',
        data=json.dumps({'roles': roles, **({'completedRemovals': sorted(completed)} if completed else {})}).encode(),
        headers={
            'Authorization': f'Bearer {secret}',
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'User-Agent': 'Asphalt-Union-DiscordBot/1.0',
        },
        method='POST',
    )
    try:
        with build_opener(*handlers).open(req, timeout=15) as response:
            payload = response.read(8 * 1024 * 1024 + 1)
    except HTTPError as exc:
        with exc:
            raise portal_error(exc) from None
    if len(payload) > 8 * 1024 * 1024:
        raise ValueError('Portal role snapshot too large')
    snapshot = json.loads(payload)
    members = snapshot['members']
    snowflake = re.compile(r'[0-9]{17,20}')
    if not isinstance(members, dict) or any(
        not snowflake.fullmatch(user) or not isinstance(roles, list)
        or any(not isinstance(role, str) or not snowflake.fullmatch(role) for role in roles)
        for user, roles in members.items()
    ):
        raise ValueError('Invalid portal role snapshot')
    removals = {}
    for item in snapshot.get('removals', []):
        job = str(UUID(item['id']))
        discord_id = item['discordId']
        if not snowflake.fullmatch(discord_id):
            raise ValueError('Invalid Discord role removal')
        removals[job] = int(discord_id)
    return {int(user): {int(role) for role in roles} for user, roles in members.items()}, removals


async def remove_account_roles(member):
    roles = [role for role in member.roles if not role.is_default() and not role.managed]
    assignable = [role for role in roles if role.is_assignable()]
    if assignable:
        await member.remove_roles(*assignable, reason='Asphalt Union Fahrerportal: account deleted')
    return len(assignable) == len(roles)



async def apply_member_roles(db, origin, member, desired):
    if member.pending:
        return
    key = (origin, member.guild.id, member.id)
    owned = {row[0] for row in db.execute(
        'SELECT role_id FROM portal_managed_roles WHERE origin=? AND guild_id=? AND user_id=?', key)}
    present = {role.id for role in member.roles}
    for role_id in sorted(owned - desired):
        role = member.guild.get_role(role_id)
        if role and role_id in present:
            if not role.is_assignable():
                continue
            await member.remove_roles(role, reason='Asphalt Union Fahrerportal')
        db.execute('DELETE FROM portal_managed_roles WHERE origin=? AND guild_id=? AND user_id=? AND role_id=?',
                   (*key, role_id))
    for role_id in sorted(desired - present):
        role = member.guild.get_role(role_id)
        if not role or not role.is_assignable():
            continue
        await member.add_roles(role, reason='Asphalt Union Fahrerportal')
        present.add(role_id)
        db.execute('INSERT OR IGNORE INTO portal_managed_roles VALUES (?,?,?,?)', (*key, role_id))
    if any((role := member.guild.get_role(role_id)) and role.name == 'Community Member'
           for role_id in desired & present):
        guest = next((role for role in member.roles if role.name == 'Guest'), None)
        if guest and guest.id not in desired and guest.is_assignable():
            await member.remove_roles(guest, reason='Asphalt Union Fahrerportal: community onboarding')
