"""Asphalt Union: safe Discord bootstrap and persistent management bot."""
import asyncio
import calendar
from datetime import date
import io
import logging
import os
import re
import sqlite3
import time
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks
from config import *
from portal_sync import PortalHTTPError, apply_member_roles, fetch_roles, remove_account_roles, role_catalogue

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
LOG = logging.getLogger('lca')
GUILD_ID = int(os.environ['GUILD_ID'])
DRY_RUN = os.getenv('DRY_RUN', 'true').lower() in ('true', '1', 'yes')
FLEET_PORTAL_URL = os.getenv('FLEET_PORTAL_URL', 'https://asphaltunion.com').rstrip('/')
FLEET_BOT_SYNC_SECRET = os.getenv('FLEET_BOT_SYNC_SECRET', '')
FLEET_PORTAL_SYNC_URL = os.getenv('FLEET_PORTAL_SYNC_URL', '').rstrip('/')
APPLY_EXISTING = os.getenv('APPLY_EXISTING', 'false').lower() in ('true', '1', 'yes')
SKIN_SUBSCRIPTIONS_ENABLED = False
SKIN_CHANNEL = '💬・executive-chat'
DATA = Path(os.getenv('DATA_DIR', '/data'))
DATA.mkdir(parents=True, exist_ok=True)
DB = sqlite3.connect(DATA / 'lca.sqlite', isolation_level=None)
DB.execute('PRAGMA journal_mode=WAL')
DB.executescript("""
CREATE TABLE IF NOT EXISTS skin_subscriptions(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, username TEXT NOT NULL, skin TEXT NOT NULL, starts TEXT NOT NULL, interval TEXT NOT NULL, due TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS trials(user_id INTEGER PRIMARY KEY, fleet TEXT NOT NULL, started INTEGER NOT NULL, notified INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS tickets(channel_id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, kind TEXT NOT NULL, closed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS driver_applications(channel_id INTEGER PRIMARY KEY, fleet TEXT NOT NULL, accepted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS portal_managed_roles(origin TEXT NOT NULL, guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, role_id INTEGER NOT NULL, PRIMARY KEY(origin,guild_id,user_id,role_id));
CREATE TABLE IF NOT EXISTS panels(channel_id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL);
""")
LOCK = asyncio.Lock()
TRIAL_LOCK = asyncio.Lock()
APPLICATION_KIND = 'Driver Application'
PARTNERSHIP_KIND = 'Partnership Request'
MEMBER_REPORT_KIND = 'Report a Member'
intents = discord.Intents.default()
intents.members = True
bot = commands.Bot(command_prefix=commands.when_mentioned, intents=intents,
                   allowed_mentions=discord.AllowedMentions.none())
guild_commands = discord.Object(id=GUILD_ID)


LEGACY_ROLES = {
    'AU Member': ('LCA Member', 'Asphalt Union Member'),
    'Asphalt Union Veteran': ('LCA Veteran',),
    'Asphalt Union Bot': ('LCA Bot',),
}
LEGACY_MEMBER_CATEGORY = 'LCA MEMBERS'
MEMBER_CATEGORY = 'ASPHALT UNION MEMBERS'
LEGACY_ABOUT_CHANNEL = '🏢・about-lca'
ABOUT_CHANNEL = '🏢・about-asphalt-union'
LEGACY_PORTAL_ORIGIN = 'https://lcatransport.com'


def role(g, name):
    names = (name, *LEGACY_ROLES.get(name, ()))
    for candidate in names:
        for existing in g.roles:
            if existing.name.strip().casefold() == candidate.casefold():
                return existing
    return None


def chan(g, key):
    current = next((c for c in g.text_channels if c.name.split('・')[-1] == key), None)
    if current is None and key == 'about-asphalt-union':
        return discord.utils.get(g.text_channels, name=LEGACY_ABOUT_CHANNEL)
    return current


async def rebrand_guild(g):
    if DRY_RUN:
        return
    if g.name != 'Asphalt Union' or not g.icon:
        try:
            icon = Path(__file__).with_name('asphalt-union-icon.png').read_bytes()
            await g.edit(name='Asphalt Union', icon=icon, reason='Asphalt Union rebrand')
        except discord.HTTPException:
            LOG.exception('Could not update the Discord server name and icon')
    if g.me and g.me.nick != 'Asphalt Union Bot':
        try:
            await g.me.edit(nick='Asphalt Union Bot', reason='Asphalt Union rebrand')
        except discord.HTTPException:
            LOG.exception('Could not update the bot nickname')


def is_staff(member, permitted):
    return member.guild.owner_id == member.id or any(r.name in permitted for r in member.roles)


def role_perms(name):
    p = discord.Permissions.none()
    if name == 'Chief Executive Officer':
        p.administrator = True
    elif name == 'Chief Operating Officer':
        p.update(kick_members=True, ban_members=True, moderate_members=True,
                 view_audit_log=True, manage_events=True, manage_channels=True)
    elif name == 'Community Manager':
        p.update(kick_members=True, moderate_members=True)
    elif name == 'Event Manager':
        p.manage_events = True
    elif name == 'Asphalt Union Bot':
        p.update(manage_roles=True, manage_channels=True, manage_messages=True,
                 manage_guild=True, view_audit_log=True)
    return p


def overwrites(g, access=None, readonly=False, writers=(), moderators=(), public=False):
    visible = public or access is None
    ov = {g.default_role: discord.PermissionOverwrite(
        view_channel=visible, read_message_history=visible,
        send_messages=visible and not readonly, connect=visible,
        create_public_threads=False, create_private_threads=False,
        mention_everyone=False)}
    for name in set((access or []) + EXEC + list(writers) + list(moderators)):
        r = role(g, name)
        if r:
            ov[r] = discord.PermissionOverwrite(
                view_channel=True, read_message_history=True,
                send_messages=not readonly or name in writers or name in EXEC,
                connect=True, speak=True, attach_files=True,
                manage_messages=name in moderators, manage_threads=name in moderators,
                move_members=name in moderators, mute_members=name in moderators,
                deafen_members=name in moderators)
    if g.me:
        ov[g.me] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True,
            manage_channels=True, manage_messages=True, attach_files=True)
    return ov


def channel_rights(g, category, name):
    key = name.split('・')[-1]
    access = ACCESS[category]
    writers = list(EXEC)
    moderators = list(EXEC)
    readonly = category in ("INFORMATION", "SYSTEM & LOGS") or key in {
        'apply-now', 'internal-announcements',
        'official-skins',
        'partner-announcements',
        'support-information', 'create-ticket',
        'staff-announcements', 'select-roles',
    } or key.endswith(('-announcements', '-dispatch', '-information'))
    if category in ("COMMUNITY", "SUPPORT"):
        moderators.append('Community Manager')
    if category == "INFORMATION" and key in ('announcements', 'about-asphalt-union'):
        writers.append('Media Manager')
    if category == "RECRUITMENT":
        writers.append('Human Resources Manager')
    if category == "EVENTS & CONVOYS":
        writers.append('Event Manager')
        moderators.append('Event Manager')
    if key == 'Event Control':
        access = STAFF
    if category == "HUMAN RESOURCES":
        writers.append('Human Resources Manager')
    if category == "STAFF AREA":
        moderators += STAFF
    return overwrites(g, access, readonly, writers, moderators)


async def audit(g, key, message):
    c = chan(g, key)
    if c and not DRY_RUN:
        try:
            await c.send(message[:1900], allowed_mentions=discord.AllowedMentions.none(), silent=True)
        except discord.HTTPException:
            LOG.exception('Cannot log to %s', key)


MESSAGES = {
    'welcome': (
        '🇩🇪 **Willkommen bei Asphalt Union!**\n'
        '1. Öffne das [Fahrerportal](https://asphaltunion.com/fahrerportal?lang=de) und erstelle ein Konto oder melde dich an.\n'
        '2. Bestätige bei der Registrierung deine E-Mail-Adresse über den Link in deinem Postfach und lege dein Passwort fest.\n'
        '3. Melde dich im Portal an und wähle unter **Mein Konto** oder **Mein Profil** im Bereich **Discord** die Option **Discord verknüpfen**. Verwende das Discord-Konto, mit dem du auf diesem Server bist.\n'
        '4. Bestätige gegebenenfalls die Discord-Serverregeln. Der Bot vergibt **Community Member** beim nächsten Abgleich automatisch. Weitere Portalränge werden ebenfalls mit Discord abgeglichen.\n\n'
        '🇬🇧 **Welcome to Asphalt Union!**\n'
        '1. Open the [driver portal](https://asphaltunion.com/fahrerportal?lang=en) to create an account or sign in.\n'
        '2. If you registered, confirm your email using the link in your inbox and set your password.\n'
        '3. Sign in and choose **Link Discord** in the **Discord** section under **My account** or **My profile**. Use the Discord account you joined this server with.\n'
        '4. Accept the Discord server rules if prompted. The bot assigns **Community Member** on the next sync. Other portal ranks sync to Discord as well.'
    ),
    'rules': '🇩🇪 Respektvoller Umgang, realistisches Fahren, Plattformregeln beachten. Kein Racing, keine absichtlichen Kollisionen, keine Belästigung. Interne Informationen vertraulich halten.\n🇬🇧 Be respectful, drive realistically, follow platform rules. No racing, deliberate collisions or harassment. Keep internal information confidential.',
    'about-asphalt-union': '🇩🇪 Internationale virtuelle Spedition mit LKW-, Begleit- und Busflotte.\n🇬🇧 International virtual transport company with Truck, Escort and Bus fleets.\n**Driven Beyond Borders**',
    'company-structure': 'CEO → COO → Group Management / Fleet Managers → Dispatchers → Drivers.\nAll divisions belong to Asphalt Union.',

    'select-roles': '🇩🇪 Wähle deine Sprachen, Plattformen und Benachrichtigungen.\n🇬🇧 Choose your languages, platforms and notifications.',
    'apply-now': '🇩🇪 [Im Fahrerportal bewerben](https://asphaltunion.com/bewerben?lang=de)\n'
                 '🇬🇧 [Apply in the driver portal](https://asphaltunion.com/bewerben?lang=en)',
    'official-links': (
        '**Official Links / Offizielle Links**\n🌐 Website: https://asphaltunion.com\n'
        '🚛 [Asphalt Union auf HaulMP](https://vtc.haulmp.com/aun)\n\n'

        '🇩🇪 [Fahrerportal](https://asphaltunion.com/fahrerportal?lang=de) · Fahrtenbuch, ETS2-Client, Dispo, Abwesenheit und Feedback.\n'
        '🇬🇧 [Driver portal](https://asphaltunion.com/fahrerportal?lang=en) · Trip log, ETS2 client, dispatch, absences and feedback.\n'
        '📅 [Termine / Events](https://asphaltunion.com/fahrerportal?area=events) · '
        '🎨 [Modbibliothek / Mod library](https://asphaltunion.com/fahrerportal?area=mods) · '
        '🛣️ [Mitfahrbörse / Ride board](https://asphaltunion.com/fahrerportal?area=rides) · '
        '🤝 [Partnerportal / Partner portal](https://asphaltunion.com/fahrerportal?area=cooperation)'
    ),
    'create-ticket': '🇩🇪 Support-Ticket öffnen / 🇬🇧 Open a support ticket.',
}


class RolePanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        select = discord.ui.Select(custom_id='lca:roles:v1', placeholder='Rollen auswählen / Select roles',
                                   min_values=0, max_values=len(SELF),
                                   options=[discord.SelectOption(label=s) for s in SELF])
        select.callback = self.select_roles
        self.add_item(select)

    async def select_roles(self, interaction):
        if DRY_RUN:
            return await interaction.response.send_message('Dry-run active', ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        picked = set(interaction.data.get('values', []))
        to_add = [role(interaction.guild, n) for n in picked if role(interaction.guild, n) and role(interaction.guild, n) not in interaction.user.roles]
        to_remove = [r for r in interaction.user.roles if r.name in SELF and r.name not in picked]
        if to_add:
            await interaction.user.add_roles(*to_add, reason='Asphalt Union self-role panel')
        if to_remove:
            await interaction.user.remove_roles(*to_remove, reason='Asphalt Union self-role panel')
        await interaction.followup.send('✅ Rollen aktualisiert / Roles updated', ephemeral=True)


def open_ticket_details(interaction):
    if DRY_RUN or interaction.guild_id != GUILD_ID:
        return None
    return DB.execute('SELECT owner_id, kind FROM tickets WHERE channel_id=? AND closed=0',
                      (interaction.channel_id,)).fetchone()


def open_application_owner(interaction):
    ticket = open_ticket_details(interaction)
    return ticket[0] if ticket and ticket[1] == APPLICATION_KIND else None


class ApplicationForm(discord.ui.Modal, title='Fahrerbewerbung / Driver application'):
    fleet = discord.ui.TextInput(label='Wunschflotte / Preferred fleet',
                                 placeholder='Truck, Escort, Bus', max_length=20)
    age = discord.ui.TextInput(label='Alter in Jahren / Age in years',
                               placeholder='18', max_length=3)
    platform_language = discord.ui.TextInput(label='Plattform & Sprache / Platform & language',
                                             placeholder='HaulMP, Deutsch / TruckersMP, English',
                                             max_length=140)
    availability = discord.ui.TextInput(label='Typische Fahrzeiten / Usual driving times',
                                        placeholder='Mo–Fr ab 19 Uhr (Berlin) / Weekdays from 7 pm',
                                        max_length=200)
    about = discord.ui.TextInput(label='Über dich / About you',
                                 placeholder='Kurzvorstellung, Spielprofil, Erfahrung / Intro, profile, experience',
                                 style=discord.TextStyle.paragraph, required=False, max_length=350)

    async def on_submit(self, interaction):
        if open_application_owner(interaction) != interaction.user.id:
            return await interaction.response.send_message('Keine Berechtigung / Not permitted', ephemeral=True)
        fleet = next((name for name in FLEETS if name.casefold() == self.fleet.value.strip().casefold()), None)
        age = self.age.value.strip()
        if not re.fullmatch(r'[1-9][0-9]{0,2}', age):
            return await interaction.response.send_message(
                'Bitte gib dein Alter in ganzen Jahren ein. / Enter your age in whole years.', ephemeral=True)
        answers = [(field.label, field.value.strip()) for field in
                   (self.platform_language, self.availability)]
        if fleet is None or any(not value for _, value in answers):
            return await interaction.response.send_message(
                'Bitte Truck, Escort oder Bus wählen und alle Pflichtfelder ausfüllen. / '
                'Enter Truck, Escort or Bus and fill in all required fields.', ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        async with LOCK:
            if open_application_owner(interaction) != interaction.user.id:
                return await interaction.followup.send('Ticket geschlossen / Ticket closed', ephemeral=True)
            if DB.execute('SELECT 1 FROM driver_applications WHERE channel_id=?',
                          (interaction.channel_id,)).fetchone():
                return await interaction.followup.send('Formular bereits gesendet / Form already submitted', ephemeral=True)
            answers[:0] = [(self.fleet.label, fleet), (self.age.label, age)]
            if self.about.value.strip():
                answers.append((self.about.label, self.about.value.strip()))
            # Use plain message content so the existing ticket transcript includes the answers.
            summary = '\n'.join(f'**{label}**\n{discord.utils.escape_markdown(value)}' for label, value in answers)
            await interaction.channel.send(f'**Fahrerbewerbung / Driver application**\n\n{summary}',
                                           view=ApplicationReview(),
                                           allowed_mentions=discord.AllowedMentions.none(),
                                           suppress_embeds=True)
            DB.execute('INSERT INTO driver_applications(channel_id, fleet) VALUES (?,?)',
                       (interaction.channel_id, fleet))
        await interaction.followup.send('✅ Bewerbung gesendet / Application submitted', ephemeral=True)


class TicketForm(discord.ui.Modal):
    async def on_submit(self, interaction):
        expected_ticket = (interaction.user.id, self.ticket_kind)
        if open_ticket_details(interaction) != expected_ticket:
            return await interaction.response.send_message('Keine Berechtigung / Not permitted', ephemeral=True)
        answers = [(field, field.value.strip()) for field in self.children]
        if any(field.required and not value for field, value in answers):
            return await interaction.response.send_message(
                'Bitte alle Pflichtfelder ausfüllen. / Fill in all required fields.', ephemeral=True)
        summary = '\n\n'.join(f'**{field.label}**\n{discord.utils.escape_markdown(value)}'
                              for field, value in answers if value)
        await interaction.response.defer(ephemeral=True)
        async with LOCK:
            if open_ticket_details(interaction) != expected_ticket:
                return await interaction.followup.send('Ticket geschlossen / Ticket closed', ephemeral=True)
            await interaction.channel.send(f'**{self.title}**\n\n{summary}',
                                           allowed_mentions=discord.AllowedMentions.none(),
                                           suppress_embeds=True)
        await interaction.followup.send('✅ Formular gesendet / Form submitted', ephemeral=True)


class PartnershipForm(TicketForm, title='Partnerschaftsanfrage / Partnership request'):
    ticket_kind = PARTNERSHIP_KIND
    organization = discord.ui.TextInput(label='Name der VTC oder Community / Group name', max_length=80)
    partnership = discord.ui.TextInput(label='Art der Zusammenarbeit / Partnership type',
                                       placeholder='Konvois, gegenseitige Werbung, Fusion / Convoys, promotion, merger',
                                       max_length=80)
    proposal = discord.ui.TextInput(label='Vorschlag für Asphalt Union / Proposal for Asphalt Union',
                                    placeholder='Was möchtet ihr gemeinsam machen? / What would you like to do together?',
                                    style=discord.TextStyle.paragraph, max_length=400)
    links = discord.ui.TextInput(label='Discord, Website oder VTC-Link / Links',
                                 style=discord.TextStyle.paragraph, required=False, max_length=170)
    contact = discord.ui.TextInput(label='Ansprechperson / Contact person', required=False, max_length=70)


class MemberReportForm(TicketForm, title='Mitglied melden / Report a member'):
    ticket_kind = MEMBER_REPORT_KIND
    platform = discord.ui.TextInput(label='TruckersMP / HaulMP',
                                    placeholder='Plattform, Profilname oder Profil-Link / Platform, profile name or link',
                                    required=False, max_length=160)
    discord_name = discord.ui.TextInput(label='Discord-Name / Discord username', required=False, max_length=80)
    reason = discord.ui.TextInput(label='Kurzer Grund / Short reason', max_length=100)
    description = discord.ui.TextInput(label='Beschreibung / Description',
                                        placeholder='Was ist wann und wo passiert? / What happened, when and where?',
                                        style=discord.TextStyle.paragraph, max_length=450)


TICKET_FORMS = {
    APPLICATION_KIND: ApplicationForm,
    PARTNERSHIP_KIND: PartnershipForm,
    MEMBER_REPORT_KIND: MemberReportForm,
}


class TicketFormPrompt(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Formular öffnen / Open form', style=discord.ButtonStyle.primary,
                       custom_id='lca:application:form:v1')
    async def open_form(self, interaction, button):
        ticket = open_ticket_details(interaction)
        if not ticket or ticket[0] != interaction.user.id or ticket[1] not in TICKET_FORMS:
            return await interaction.response.send_message('Keine Berechtigung / Not permitted', ephemeral=True)
        kind = ticket[1]
        if kind == APPLICATION_KIND and DB.execute(
                'SELECT 1 FROM driver_applications WHERE channel_id=?', (interaction.channel_id,)).fetchone():
            return await interaction.response.send_message('Formular bereits gesendet / Form already submitted', ephemeral=True)
        await interaction.response.send_modal(TICKET_FORMS[kind]())


class ApplicationReview(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label='Probezeit starten / Start trial', style=discord.ButtonStyle.success,
                       custom_id='lca:application:trial:v1')
    async def start_application_trial(self, interaction, button):
        owner_id = open_application_owner(interaction)
        if owner_id is None or not is_staff(interaction.user, HR):
            return await interaction.response.send_message('Nur HR / HR only', ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        async with LOCK, TRIAL_LOCK:
            application = DB.execute('SELECT fleet, accepted FROM driver_applications WHERE channel_id=?',
                                     (interaction.channel_id,)).fetchone()
            if open_application_owner(interaction) != owner_id or not application or application[1]:
                return await interaction.followup.send('Bewerbung nicht offen / Application not open', ephemeral=True)
            try:
                member = await interaction.guild.fetch_member(owner_id)
            except discord.NotFound:
                return await interaction.followup.send('Mitglied nicht gefunden / Member not found', ephemeral=True)
            if (DB.execute('SELECT 1 FROM trials WHERE user_id=?', (owner_id,)).fetchone()
                    or any(r.name in DRIVERS + ['AU Member'] for r in member.roles)):
                return await interaction.followup.send('Probezeit läuft bereits oder Fahrer ist aufgenommen / '
                                                       'Trial is already running or driver is already approved',
                                                       ephemeral=True)
            await start_trial(member, application[0])
            DB.execute('UPDATE driver_applications SET accepted=1 WHERE channel_id=?', (interaction.channel_id,))
        try:
            await interaction.message.edit(view=None)
            await interaction.channel.send('✅ Probezeit gestartet / Trial started')
        except discord.HTTPException:
            LOG.exception('Could not update application ticket %s', interaction.channel_id)
        await interaction.followup.send('✅ Probezeit gestartet / Trial started', ephemeral=True)


async def publish_ticket_form_prompt(channel, kind):
    body = '🇩🇪 Öffne das Formular für dein Ticket.\n🇬🇧 Open the form for your ticket.'
    if kind == MEMBER_REPORT_KIND:
        body += '\n🇩🇪 Screenshots oder Clips kannst du hier anhängen.\n🇬🇧 You can attach screenshots or clips here.'
    message = await channel.send(body, view=TicketFormPrompt())
    DB.execute('INSERT OR REPLACE INTO panels VALUES (?,?)', (channel.id, message.id))


async def publish_existing_ticket_form_prompts(guild):
    rows = DB.execute('SELECT channel_id, kind FROM tickets WHERE closed=0 '
                      'AND kind IN (?, ?, ?) AND channel_id NOT IN (SELECT channel_id FROM panels)',
                      tuple(TICKET_FORMS)).fetchall()
    for channel_id, kind in rows:
        channel = guild.get_channel(channel_id)
        if isinstance(channel, discord.TextChannel):
            try:
                await publish_ticket_form_prompt(channel, kind)
            except discord.HTTPException:
                LOG.exception('Could not publish form in ticket %s', channel_id)


class TicketPanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        select = discord.ui.Select(custom_id='lca:ticket:v1', placeholder='Ticket auswählen / Choose ticket',
                                   options=[discord.SelectOption(label=s) for s in TICKETS if s not in PORTAL_TICKETS])
        select.callback = self.open_ticket
        self.add_item(select)

    async def open_ticket(self, interaction):
        if DRY_RUN:
            return await interaction.response.send_message('Dry-run active', ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        kind = interaction.data['values'][0]
        if kind in PORTAL_TICKETS:
            link = PORTAL_TICKETS[kind]
            return await interaction.followup.send(
                f'🇩🇪 Stelle den Antrag im Fahrerportal. / 🇬🇧 Apply in the driver portal.\n{link}', ephemeral=True)
        if kind not in TICKETS:
            return await interaction.followup.send('Ungültiges Ticket / Invalid ticket', ephemeral=True)
        g = interaction.guild
        async with LOCK:
            if DB.execute('SELECT 1 FROM tickets WHERE owner_id=? AND kind=? AND closed=0',
                          (interaction.user.id, kind)).fetchone():
                return await interaction.followup.send('Ticket bereits offen / Ticket already open', ephemeral=True)
            permissions = overwrites(g, TICKETS[kind])
            permissions[g.default_role] = discord.PermissionOverwrite(view_channel=False)
            permissions[interaction.user] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True, attach_files=True)
            category = discord.utils.get(g.categories, name='SUPPORT')
            clean = re.sub('[^a-z0-9-]', '-', kind.lower().replace(' ', '-'))
            c = await g.create_text_channel(f'ticket-{interaction.user.id}-{clean}',
                                            category=category, overwrites=permissions,
                                            reason='Asphalt Union private support ticket')
            DB.execute('INSERT INTO tickets VALUES (?,?,?,0)', (c.id, interaction.user.id, kind))
            if kind == APPLICATION_KIND:
                applicant = role(g, 'Applicant')
                if applicant and not is_staff(interaction.user, ACTIVE):
                    await interaction.user.add_roles(applicant, reason='Asphalt Union application')
            if kind in TICKET_FORMS:
                await publish_ticket_form_prompt(c, kind)
            else:
                await c.send('🇩🇪 Beschreibe dein Anliegen. / 🇬🇧 Describe your request.')
            await audit(g, 'ticket-logs', f'Ticket created: {c.mention}, category: {kind}, member: {interaction.user.mention} ({interaction.user.name}, ID: {interaction.user.id})')
            await interaction.followup.send(f'✅ {c.mention}', ephemeral=True)


async def ensure_roles(g):
    # Discord inserts each new role at the bottom; top-down creation preserves the hierarchy.
    for name in ROLES:
        existing = role(g, name)
        LOG.info('%s ROLE %s', 'EXISTS' if existing else 'CREATE', name)
        if DRY_RUN:
            continue
        kwargs = dict(colour=discord.Colour(COLORS.get(name, 0x95a5a6)),
                      permissions=role_perms(name),
                      hoist=name in STAFF + DRIVERS + ['Trial Driver', 'VTC Partner', 'Community Member'],
                      mentionable=False)
        try:
            if existing and not existing.managed and (APPLY_EXISTING or existing.name != name):
                updates = kwargs if APPLY_EXISTING else {}
                previous_name = existing.name
                await existing.edit(name=name, **updates, reason='Asphalt Union role configuration')
                if previous_name != name:
                    LOG.info('Renamed role %s to %s (ID %s)', previous_name, name, existing.id)
            elif not existing:
                await g.create_role(name=name, **kwargs, reason='Asphalt Union initial bootstrap')
        except discord.HTTPException as exc:
            LOG.warning('Could not update role %s (HTTP %s); check Manage Roles and bot hierarchy', name, exc.status)

    # Assign the dedicated bot role when it is below the bot's managed role.
    if not DRY_RUN and g.me:
        bot_role = role(g, 'Asphalt Union Bot')
        if bot_role and bot_role not in g.me.roles and bot_role < g.me.top_role:
            try:
                await g.me.add_roles(bot_role, reason='Asphalt Union bot bootstrap')
            except discord.HTTPException as exc:
                LOG.warning('Could not assign Asphalt Union Bot role: %s', exc)


async def archive_portal_channels(g):
    fleet_categories = [category for category in g.categories if is_retired_fleet_category(category.name)]
    channels = [
        channel for category in g.categories
        for channel in category.channels
        if is_retired_fleet_category(category.name)
        or (isinstance(channel, discord.TextChannel)
            and channel.name in PORTAL_ARCHIVE_CHANNELS.get(MEMBER_CATEGORY if category.name == LEGACY_MEMBER_CATEGORY else category.name, ()))
    ]
    if DRY_RUN:
        for channel in channels:
            LOG.info("ARCHIVE CHANNEL %s", channel.name)
        return
    permissions = overwrites(g, EXEC, readonly=True)
    archive = None
    archived_count = 50
    archive_number = 0
    for channel in channels:
        try:
            while archived_count >= 50:
                archive_number += 1
                suffix = '' if archive_number == 1 else f' {archive_number:02}'
                archive_name = 'ARCHIVE · PORTAL' + suffix
                archive = discord.utils.get(g.categories, name=archive_name)
                if archive is None:
                    archive = await g.create_category(archive_name, overwrites=permissions)
                    archived_count = 0
                else:
                    archived_count = len(archive.channels)
            await channel.edit(category=archive, overwrites=permissions,
                               reason='Asphalt Union Discord channel consolidation; preserve history')
            archived_count += 1
        except discord.HTTPException:
            LOG.exception('Could not archive channel %s', channel.id)
    if fleet_categories:
        try:
            # Discord can return channel types this discord.py version cannot decode.
            # The raw response keeps their parent IDs in the occupancy check.
            current_channels = await bot.http.get_all_guild_channels(g.id)
        except discord.HTTPException:
            LOG.exception('Could not verify which fleet categories are empty')
            return
        occupied = {str(channel.get('parent_id')) for channel in current_channels}
        for category in fleet_categories:
            if str(category.id) in occupied:
                LOG.warning('Fleet category %s still contains channels; keeping it for the next startup', category.name)
            else:
                try:
                    await category.delete(reason='Empty fleet category after consolidation')
                    LOG.info('Removed empty fleet category %s', category.name)
                except discord.HTTPException:
                    LOG.exception('Could not remove empty fleet category %s', category.id)


async def ensure_channels(g):
    await archive_portal_channels(g)
    for name, channels in CATS.items():
        cat = discord.utils.get(g.categories, name=name)
        if cat is None and name == MEMBER_CATEGORY:
            cat = discord.utils.get(g.categories, name=LEGACY_MEMBER_CATEGORY)
        LOG.info('%s CATEGORY %s', 'EXISTS' if cat else 'CREATE', name)
        if not DRY_RUN:
            if not cat:
                cat = await g.create_category(name, overwrites=overwrites(g, ACCESS[name]))
            elif cat.name != name or APPLY_EXISTING:
                settings = {'overwrites': overwrites(g, ACCESS[name])} if APPLY_EXISTING else {}
                cat = await cat.edit(name=name, **settings)
        for raw in channels:
            voice = raw.startswith('v:')
            label = '🔊 ' + raw[2:] if voice else raw
            c = discord.utils.get(cat.channels, name=label) if cat else None
            if c is None and cat and label == ABOUT_CHANNEL:
                c = discord.utils.get(cat.text_channels, name=LEGACY_ABOUT_CHANNEL)
            LOG.info('%s %s %s', 'EXISTS' if c else 'CREATE', 'VOICE' if voice else 'TEXT', label)
            if DRY_RUN:
                continue
            permissions = channel_rights(g, name, label)
            if not c and name == 'ASPHALT UNION MEMBERS' and raw == 'v:Drivers Lounge 01':
                previous = discord.utils.get(cat.voice_channels, name='🔊 Drivers Lounge')
                if previous:
                    await previous.edit(name=label, overwrites=permissions)
                    continue
            if not c:
                make = g.create_voice_channel if voice else g.create_text_channel
                await make(label, category=cat, overwrites=permissions)
            elif c.name != label or APPLY_EXISTING:
                settings = {'overwrites': permissions} if APPLY_EXISTING else {}
                await c.edit(name=label, **settings)

    cat = discord.utils.get(g.categories, name='STAFF AREA')
    name = '🤖・command-reference'
    existing = discord.utils.get(cat.channels, name=name) if cat else None
    LOG.info('%s TEXT %s', 'EXISTS' if existing else 'CREATE', name)
    if not DRY_RUN and cat:
        permissions = overwrites(g, STAFF, readonly=True)
        if not existing:
            await g.create_text_channel(name, category=cat, overwrites=permissions)
        elif APPLY_EXISTING:
            await existing.edit(overwrites=permissions)

MESSAGES['command-reference'] = "**🛠️ Asphalt Union Bot – Command Reference / Befehlsübersicht**\n\n`/trial member fleet` — 7 Tage Probezeit starten / Start 7-day trial (CEO, COO, HR)\n`/promote member` — Nach 7 Tagen aufnehmen / Approve after 7 days (CEO, COO, HR, responsible Fleet Manager)\n`/fleet member fleet` — Hauptflotte wechseln / Change primary fleet (CEO, COO, HR)\n`/absence on_leave` — Abwesenheit setzen / Toggle leave (AU Member)\n`/close` — Ticket schließen / Close ticket (ticket owner or assigned staff)\n`/template` — Servervorlage aktualisieren / Sync server template (CEO, COO)\n\n**Flotten / Fleets:** Truck, Escort, Bus.\nBefehle im jeweiligen passenden Kanal ausführen / Run commands in the appropriate channel."



OFFICIAL_MESSAGES = {
    'about-asphalt-union': ["## 🇩🇪 Über Asphalt Union\n\n🚛 **Dein Truck. Dein Abenteuer. Unser Team.**\n\nWillkommen bei der Asphalt Union! Wir sind eine internationale virtuelle Spedition für Euro Truck Simulator 2 und HaulMP mit Hauptsitz in Deutschland (Berlin/Bremen).\n\nOb gemütliche Landstraßen, lange Autobahnfahrten oder gemeinsame Konvois – bei uns verbindet uns die Leidenschaft für den virtuellen Transport.\n\n### 💙 Was dich bei uns erwartet:\n\n• **Entspanntes Fahren:** Fahre, wann du Zeit und Lust hast. Der Spaß steht im Vordergrund.\n• **Gemeinsam oder alleine:** Ob Singleplayer oder Multiplayer – du entscheidest.\n• **Gemeinsame Konvois:** Erkunde Europas Straßen zusammen mit anderen Fahrern.\n• **Eine starke Gemeinschaft:** Freundlichkeit, Zusammenhalt und gegenseitiger Respekt.\n• **Realistisches Fahren:** Professionalität statt Raserei.\n• **Internationale Community:** Gemeinsam unterwegs, unabhängig von Herkunft und Landesgrenzen.\n\n### 🛣️ Unsere Philosophie\n\nBei uns geht es nicht darum, möglichst schnell ans Ziel zu kommen. Wir legen Wert auf sauberes, realistisches und rücksichtsvolles Fahren.\n\nEgal, ob du gerade erst angefangen hast oder bereits tausende Kilometer hinter dir liegen – bei uns bist du herzlich willkommen!\n\n### 🔑 Bereit für deine nächste Tour?\n\nBewirb dich direkt über unser Firmenprofil und werde Teil der Asphalt Union!\n\n🌐 Website: https://asphaltunion.com\n\n**Asphalt Union – Driven Beyond Borders.**", "## 🇬🇧 About Asphalt Union\n\n🚛 **Your Truck. Your Adventure. Our Team.**\n\nWelcome to Asphalt Union! We are an international virtual trucking company for Euro Truck Simulator 2 and HaulMP, based in Germany (Berlin/Bremen).\n\nWhether it's peaceful country roads, long highway journeys or exciting convoys – we share a passion for virtual trucking.\n\n### 💙 What you can expect:\n\n• **Relaxed driving:** Drive whenever you have the time and feel like it. Enjoyment comes first.\n• **Solo or together:** Singleplayer or multiplayer – the choice is yours.\n• **Group convoys:** Explore European roads alongside fellow drivers.\n• **A strong community:** Friendliness, teamwork and mutual respect.\n• **Realistic driving:** Professionalism over racing.\n• **International community:** Bringing drivers together across borders.\n\n### 🛣️ Our philosophy\n\nIt's not about reaching your destination as quickly as possible. We value clean, realistic and respectful driving.\n\nWhether you're a beginner or an experienced driver with thousands of kilometres behind you – everyone is welcome!\n\n### 🔑 Ready for your next journey?\n\nApply directly through our company profile and become part of Asphalt Union!\n\n🌐 Website: https://asphaltunion.com\n\n**Asphalt Union – Driven Beyond Borders.**"],
    'rules': ["# 🇩🇪 Regelwerk\n\n## Allgemein\n\n- Das Mindestalter für die Mitgliedschaft beträgt 12 Jahre.\n- Respektiere alle Fahrer und Mitglieder.\n- Keine Beleidigungen oder toxisches Verhalten.\n- Kein unnötiges Drama.\n- Höre auf die Anweisungen des Managements und der Convoy Control.\n\n## Fahren\n\n- Keine Rennfahrer.\n- Kein gefährliches Überholen.\n- Abstand halten.\n- Konvois sauber und ruhig fahren.\n- Keine absichtlichen Crashes oder Rammen.\n- Geschwindigkeit dem Konvoi anpassen.\n- Realistisches Fahren wird bevorzugt.\n\n## Aktivität\n\n- Inaktive Mitglieder können entfernt werden.\n- Teilnahme an Konvois ist gerne gesehen.\n- Repräsentiere Asphalt Union professionell.", "# 🇬🇧 Rules\n\n## General\n\n- You must be at least 12 years old to join.\n- Respect all drivers and members.\n- No insults or toxic behavior.\n- No unnecessary drama.\n- Follow instructions from management and convoy control.\n\n## Driving\n\n- No racing.\n- No dangerous overtaking.\n- Keep safe distance.\n- Drive calmly during convoys.\n- No intentional crashing or ramming.\n- Match the convoy speed.\n- Realistic driving is preferred.\n\n## Activity\n\n- Inactive members may be removed.\n- Participation in convoys is appreciated.\n- Represent Asphalt Union professionally."],
}
DB.execute('CREATE TABLE IF NOT EXISTS official_panels(channel_id INTEGER, part INTEGER, message_id INTEGER NOT NULL, PRIMARY KEY(channel_id, part))')


async def publish_brand_attachment(g, key, content, path=None):
    channel = chan(g, key)
    if not channel:
        return
    saved = DB.execute('SELECT message_id FROM official_panels WHERE channel_id=? AND part=99',
                       (channel.id,)).fetchone()
    message = None
    if saved:
        try:
            message = await channel.fetch_message(saved[0])
        except discord.NotFound:
            pass
    if not message or message.author.id != bot.user.id:
        previous_filename = f'{key}.webp'
        async for candidate in channel.history(limit=75):
            if candidate.author.id == bot.user.id and any(
                attachment.filename in (previous_filename, path.name if path else previous_filename)
                for attachment in candidate.attachments
            ):
                message = candidate
                break
    if not path and (not message or message.author.id != bot.user.id):
        return
    if message and message.author.id == bot.user.id:
        if message.content == content and [item.filename for item in message.attachments] == ([path.name] if path else []):
            return
        attachments = [discord.File(path)] if path else []
        await message.edit(content=content, attachments=attachments)
        DB.execute('INSERT OR REPLACE INTO official_panels VALUES (?,?,?)', (channel.id, 99, message.id))
        return
    options = {'file': discord.File(path)} if path else {}
    message = await channel.send(content, **options, silent=True)
    DB.execute('INSERT OR REPLACE INTO official_panels VALUES (?,?,?)', (channel.id, 99, message.id))


async def publish_company_structure(g):
    # Replace the old branded attachment in its existing bot message.
    await publish_brand_attachment(g, 'company-structure', '🌐 https://asphaltunion.com/flotten')


async def publish_official_skins(g):
    path = Path(__file__).with_name('asphalt-union-official-skins.webp')
    await publish_brand_attachment(g, 'official-skins',
                                   '🎨 Asphalt Union · Scania & Auflieger / tractor & trailer', path)


def matches_legacy_panel(key, content, expected):
    first_line = content.splitlines()[0] if content else ''
    target_line = expected.splitlines()[0]
    if first_line == target_line:
        return True
    if key in ('welcome', 'about-asphalt-union', 'command-reference'):
        return first_line.replace('LCA Transport Group', 'Asphalt Union').replace(
            'LCA Transport', 'Asphalt Union').replace('LCA Bot', 'Asphalt Union Bot') == target_line
    if key == 'apply-now':
        return first_line.startswith('🇩🇪 Bewerben /')
    return False


async def find_bot_panel(channel, saved, key, text):
    if saved:
        try:
            message = await channel.fetch_message(saved[0])
            if message.author.id == bot.user.id:
                return message
        except discord.NotFound:
            pass
    async for message in channel.history(limit=75):
        if message.author.id == bot.user.id and matches_legacy_panel(key, message.content, text):
            return message
    return None


async def publish_panels(g):
    for key, text in MESSAGES.items():
        channel = chan(g, key)
        if not channel:
            continue
        try:
            if key in OFFICIAL_MESSAGES:
                for part, body in enumerate(OFFICIAL_MESSAGES[key]):
                    assert len(body.encode('utf-16-le')) // 2 <= 2000
                    saved = DB.execute('SELECT message_id FROM official_panels WHERE channel_id=? AND part=?',
                                       (channel.id, part)).fetchone()
                    message = await find_bot_panel(channel, saved, key, body)
                    if message and message.content != body:
                        await message.edit(content=body)
                    if not message:
                        message = await channel.send(body)
                    DB.execute('INSERT OR REPLACE INTO official_panels VALUES (?,?,?)',
                               (channel.id, part, message.id))
                continue

            view = RolePanel() if key == 'select-roles' else TicketPanel() if key == 'create-ticket' else None
            saved = DB.execute('SELECT message_id FROM panels WHERE channel_id=?', (channel.id,)).fetchone()
            message = await find_bot_panel(channel, saved, key, text)
            if not message:
                message = await channel.send(text, view=view)
            elif key == 'apply-now' and (message.content != text or message.components):
                await message.edit(content=text, view=None)
            elif key == 'create-ticket':
                options = [option.label for row in message.components for item in row.children
                           for option in getattr(item, 'options', ())]
                if options != [name for name in TICKETS if name not in PORTAL_TICKETS]:
                    await message.edit(content=text, view=view)
            elif message.content != text:
                await message.edit(content=text)
            DB.execute('INSERT OR REPLACE INTO panels VALUES (?,?)', (channel.id, message.id))
        except discord.HTTPException as exc:
            LOG.warning('Could not publish panel %s in channel %s (HTTP %s)', key, channel.id, exc.status)


async def sync_template(g):
    try:
        # Only the code is needed. Avoid deserializing the template guild, whose
        # roles can have a null colors field in Discord's response.
        templates = await bot.http.guild_templates(g.id)
        name = 'Asphalt Union'
        existing = next((template for template in templates if template['name'] == name), None)
        if not existing:
            existing = next((template for template in templates if template['name'] == 'LCA Transport Group'), None)
            if existing:
                await bot.http.edit_template(g.id, existing['code'], {'name': name})
        if existing:
            template = await bot.http.sync_template(g.id, existing['code'])
        else:
            template = await bot.http.create_template(g.id, {
                'name': name, 'description': 'Driven Beyond Borders',
            })
        url = f"https://discord.new/{template['code']}"
        LOG.info('Native Discord template: %s', url)
        return url
    except discord.HTTPException as exc:
        LOG.warning('Template not available: %s', exc)
        return None


@bot.tree.command(name='trial', description='Sieben Tage Probezeit starten / Start trial', guild=guild_commands)
@app_commands.choices(fleet=[app_commands.Choice(name=f, value=f) for f in FLEETS])
async def trial(interaction: discord.Interaction, member: discord.Member, fleet: app_commands.Choice[str]):
    if DRY_RUN or not is_staff(interaction.user, HR):
        return await interaction.response.send_message('Keine Berechtigung / Not permitted', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    async with TRIAL_LOCK:
        await start_trial(member, fleet.value)
    await interaction.followup.send('✅ Probezeit gestartet / Trial started', ephemeral=True)


async def start_trial(member, fleet_name):
    guild = member.guild
    for name in ('Trial Driver', 'Community Member'):
        r = role(guild, name)
        if r:
            await member.add_roles(r)
    remove = [r for r in member.roles if r.name in ('Applicant', 'Guest')]
    if remove:
        await member.remove_roles(*remove)
    DB.execute('INSERT OR REPLACE INTO trials VALUES (?,?,?,0)', (member.id, fleet_name, int(time.time())))
    await audit(guild, 'trial-drivers', f'{member.mention}: {fleet_name} trial started')


@bot.tree.command(name='promote', description='Fahrer nach Probezeit aufnehmen / Approve driver', guild=guild_commands)
async def promote(interaction: discord.Interaction, member: discord.Member):
    row = DB.execute('SELECT fleet, started FROM trials WHERE user_id=?', (member.id,)).fetchone()
    allowed_names = HR + ([row[0] + ' Fleet Manager'] if row else [])
    if DRY_RUN or not row or time.time() - row[1] < 604800 or not is_staff(interaction.user, allowed_names):
        return await interaction.response.send_message('Probezeit nicht beendet oder keine Berechtigung / Not permitted', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    remove = [r for r in member.roles if r.name in DRIVERS + ['Trial Driver', 'Applicant']]
    if remove:
        await member.remove_roles(*remove)
    await member.add_roles(role(interaction.guild, 'AU Member'), role(interaction.guild, row[0] + ' Driver'))
    DB.execute('DELETE FROM trials WHERE user_id=?', (member.id,))
    await audit(interaction.guild, 'promotions', f'{member.mention} → {row[0]} Driver')
    await interaction.followup.send('✅ Fahrer aufgenommen / Driver approved', ephemeral=True)


@bot.tree.command(name='fleet', description='Hauptflotte ändern / Change primary fleet', guild=guild_commands)
@app_commands.choices(fleet=[app_commands.Choice(name=f, value=f) for f in FLEETS])
async def fleet(interaction: discord.Interaction, member: discord.Member, fleet: app_commands.Choice[str]):
    if DRY_RUN or not is_staff(interaction.user, HR) or not any(r.name == 'AU Member' for r in member.roles):
        return await interaction.response.send_message('Keine Berechtigung / Not permitted', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    remove = [r for r in member.roles if r.name in DRIVERS]
    if remove:
        await member.remove_roles(*remove)
    await member.add_roles(role(interaction.guild, fleet.value + ' Driver'))
    await audit(interaction.guild, 'member-logs', f'{member.mention} switched to {fleet.value}')
    await interaction.followup.send('✅ Flotte geändert / Fleet updated', ephemeral=True)


@bot.tree.command(name='absence', description='Abwesenheit setzen / Toggle absence', guild=guild_commands)
async def absence(interaction: discord.Interaction, on_leave: bool):
    if DRY_RUN or not any(r.name == 'AU Member' for r in interaction.user.roles):
        return await interaction.response.send_message('Nur Mitglieder / Members only', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    marker = role(interaction.guild, 'On Leave')
    await (interaction.user.add_roles if on_leave else interaction.user.remove_roles)(marker)
    await interaction.followup.send('✅ Aktualisiert / Updated', ephemeral=True)


@bot.tree.command(name='close', description='Ticket schließen / Close ticket', guild=guild_commands)
async def close(interaction: discord.Interaction):
    row = DB.execute('SELECT owner_id, kind FROM tickets WHERE channel_id=? AND closed=0',
                     (interaction.channel_id,)).fetchone()
    if DRY_RUN or not row or not (row[0] == interaction.user.id or is_staff(interaction.user, TICKETS[row[1]])):
        return await interaction.response.send_message('Kein offenes Ticket / Not permitted', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    async with LOCK:
        if not DB.execute('SELECT 1 FROM tickets WHERE channel_id=? AND closed=0',
                          (interaction.channel_id,)).fetchone():
            return await interaction.followup.send('Ticket geschlossen / Ticket closed', ephemeral=True)
        lines = []
        async for msg in interaction.channel.history(limit=None, oldest_first=True):
            lines.append(f'{msg.created_at.isoformat()} {msg.author.id}: {msg.content} ' + ' '.join(a.url for a in msg.attachments))
        content = '\n'.join(lines)
        path = DATA / f'ticket-{interaction.channel_id}.txt'
        path.write_text(content, encoding='utf8')
        log_channel = chan(interaction.guild, 'ticket-logs')
        if not log_channel:
            return await interaction.followup.send('Ticket-Log fehlt; Ticket bleibt offen / Ticket log missing; ticket remains open', ephemeral=True)
        await log_channel.send(f'Ticket {interaction.channel_id}: {row[1]} closed by {interaction.user.mention} ({interaction.user.name}, ID: {interaction.user.id})',
                               allowed_mentions=discord.AllowedMentions.none(), silent=True,
                               file=discord.File(io.BytesIO(content.encode()), filename=f'ticket-{interaction.channel_id}.txt'))
        try:
            await interaction.channel.delete(reason=f'Asphalt Union ticket closed by {interaction.user.id}')
        except discord.HTTPException:
            LOG.exception('Could not delete ticket channel %s', interaction.channel_id)
            return await interaction.followup.send('Transkript gespeichert, Kanal konnte nicht gelöscht werden / Transcript saved, channel deletion failed', ephemeral=True)
        DB.execute('UPDATE tickets SET closed=1 WHERE channel_id=?', (interaction.channel_id,))
    await interaction.followup.send('✅ Ticket geschlossen und gelöscht / Ticket closed and deleted', ephemeral=True)


@bot.tree.command(name='template', description='Discord-Servervorlage aktualisieren / Sync template', guild=guild_commands)
async def template(interaction: discord.Interaction):
    if DRY_RUN or not is_staff(interaction.user, EXEC):
        return await interaction.response.send_message('Keine Berechtigung / Not permitted', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    url = await sync_template(interaction.guild)
    await interaction.followup.send(url or 'Servervorlage nicht verfügbar / Template unavailable', ephemeral=True)



def skin_next(start, interval, anchor=None):
    anchor = anchor or start
    month = start.year * 12 + start.month - 1 + (12 if interval == 'yearly' else 1)
    year, m = divmod(month, 12)
    m += 1
    return date(year, m, min(anchor.day, calendar.monthrange(year, m)[1]))

def skin_embed(sid, uid, name, skin, starts, interval, due, title=None):
    remaining = (date.fromisoformat(due) - date.today()).days
    status = '🔴 Überfällig / Overdue' if remaining < 0 else '🟠 Heute fällig / Due today' if remaining == 0 else '🟡 Bald fällig / Due soon' if remaining <= 7 else '🟢 Aktiv / Active'
    color = 0xed4245 if remaining <= 0 else 0xfee75c if remaining <= 7 else 0x3498db
    e = discord.Embed(title=title or f'🎨 {skin}', color=color)
    if title:
        e.description = f'**{discord.utils.escape_markdown(skin)}**'
    e.add_field(name='Auftraggeber / Requested by', value=f'<@{uid}> ({discord.utils.escape_markdown(name)})', inline=False)
    e.add_field(name='Startdatum / Start', value=date.fromisoformat(starts).strftime('%d.%m.%Y'), inline=True)
    e.add_field(name='Intervall / Billing', value='Monatlich / Monthly' if interval == 'monthly' else 'Jährlich / Yearly', inline=True)
    e.add_field(name='Nächste Verlängerung / Renewal', value=date.fromisoformat(due).strftime('%d.%m.%Y'), inline=False)
    e.add_field(name='Status', value=f'{status} · {abs(remaining)} Tage / days' if remaining else status, inline=False)
    e.set_footer(text=f'Asphalt Union • HaulMP • Slot #{sid}')
    return e

class SkinGroup(app_commands.Group):
    async def interaction_check(self, interaction: discord.Interaction):
        if (DRY_RUN or not interaction.guild or not is_staff(interaction.user, EXEC)
                or not interaction.channel or interaction.channel.name != SKIN_CHANNEL
                or not interaction.channel.category or interaction.channel.category.name != 'EXECUTIVE OFFICE'):
            await interaction.response.send_message('Nur CEO/COO in #executive-chat / CEO or COO in #executive-chat only', ephemeral=True)
            return False
        return True

skin_group = SkinGroup(name='skin', description='HaulMP Skin-Slots verwalten / Manage skin slots')

@skin_group.command(name='add', description='Skin-Slot erfassen / Record skin slot')
@app_commands.choices(interval=[app_commands.Choice(name='Monatlich / Monthly', value='monthly'), app_commands.Choice(name='Jährlich / Yearly', value='yearly')])
@app_commands.describe(start='Startdatum YYYY-MM-DD', skin='Skin oder Fahrzeug / Skin or vehicle')
async def skin_add(interaction: discord.Interaction, member: discord.Member, skin: str, start: str, interval: app_commands.Choice[str]):
    try:
        starts = date.fromisoformat(start)
        due = skin_next(starts, interval.value)
    except (ValueError, OverflowError):
        return await interaction.response.send_message('Ungültiges Datum / Invalid date (YYYY-MM-DD)', ephemeral=True)
    if not skin.strip() or len(skin) > 200:
        return await interaction.response.send_message('Skin: 1–200 Zeichen / characters', ephemeral=True)
    cur = DB.execute('INSERT INTO skin_subscriptions(user_id,username,skin,starts,interval,due) VALUES (?,?,?,?,?,?)',
                     (member.id, member.name, skin.strip(), starts.isoformat(), interval.value, due.isoformat()))
    await interaction.response.send_message(embed=skin_embed(cur.lastrowid, member.id, member.name, skin.strip(), starts.isoformat(), interval.value, due.isoformat(), '✅ Skin-Slot erfasst / Slot recorded'), allowed_mentions=discord.AllowedMentions.none())

@skin_group.command(name='list', description='Aktive Skin-Slots anzeigen / List active skin slots')
async def skin_list(interaction: discord.Interaction):
    rows = DB.execute('SELECT id,user_id,username,skin,starts,interval,due FROM skin_subscriptions WHERE active=1 ORDER BY due,id').fetchall()
    await interaction.response.defer(ephemeral=True)
    if not rows:
        return await interaction.followup.send('Keine aktiven Skin-Slots / No active slots', ephemeral=True)
    due_count = sum(row[6] <= date.today().isoformat() for row in rows)
    overview = discord.Embed(title='📋 HaulMP Skin-Slots', description=f'**{len(rows)}** aktive Slots / active slots · **{due_count}** fällig / due', color=0x3498db)
    overview.set_footer(text='Asphalt Union • Executive Office • Nach Fälligkeit sortiert')
    await interaction.followup.send(embed=overview, ephemeral=True)
    for i in range(0,len(rows),5):
        await interaction.followup.send(embeds=[skin_embed(*row) for row in rows[i:i+5]], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


@skin_group.command(name='renew', description='Verlängerung erfassen / Record renewal')
@app_commands.choices(interval=[app_commands.Choice(name='Monatlich / Monthly', value='monthly'), app_commands.Choice(name='Jährlich / Yearly', value='yearly')])
@app_commands.describe(interval='Neues Zahlungsintervall / New billing interval')
async def skin_renew(interaction: discord.Interaction, slot_id: int, interval: app_commands.Choice[str]):
    row = DB.execute('SELECT starts,interval,due,user_id,username,skin FROM skin_subscriptions WHERE id=? AND active=1',(slot_id,)).fetchone()
    if not row:
        return await interaction.response.send_message('Slot nicht gefunden / Slot not found', ephemeral=True)
    try:
        due = skin_next(date.fromisoformat(row[2]),interval.value,date.fromisoformat(row[0]))
    except (ValueError, OverflowError):
        return await interaction.response.send_message('Ungültiges Datum / Invalid date', ephemeral=True)
    DB.execute('UPDATE skin_subscriptions SET due=?, interval=? WHERE id=?',(due.isoformat(),interval.value,slot_id))
    await interaction.response.send_message(embed=skin_embed(slot_id,row[3],row[4],row[5],row[0],interval.value,due.isoformat(),'✅ Skin-Slot verlängert / Slot renewed'), allowed_mentions=discord.AllowedMentions.none())

@skin_group.command(name='cancel', description='Skin-Slot beenden / End skin slot')
async def skin_cancel(interaction: discord.Interaction, slot_id: int):
    cur = DB.execute('UPDATE skin_subscriptions SET active=0 WHERE id=? AND active=1',(slot_id,))
    if cur.rowcount:
        await interaction.response.send_message(embed=discord.Embed(title='Skin-Slot beendet / Slot ended', description=f'Slot #{slot_id}', color=0x747f8d))
    else:
        await interaction.response.send_message('Slot nicht gefunden / Slot not found', ephemeral=True)

if SKIN_SUBSCRIPTIONS_ENABLED:
    bot.tree.add_command(skin_group, guild=guild_commands)


@tasks.loop(minutes=15)
async def reminders():
    g = bot.get_guild(GUILD_ID)
    if not g or DRY_RUN:
        return
    now = time.time()
    for member_id, fleet_name, started in DB.execute(
        'SELECT user_id,fleet,started FROM trials WHERE notified=0').fetchall():
        if now - started >= 604800:
            await audit(g, 'trial-drivers', f'⏰ Probezeit abgeschlossen / Trial complete: <@{member_id}> ({fleet_name}). HR review required.')
            DB.execute('UPDATE trials SET notified=1 WHERE user_id=?', (member_id,))


@bot.event
async def on_member_join(member):
    if not DRY_RUN and member.guild.id == GUILD_ID and not member.bot:
        guest = role(member.guild, 'Guest')
        if guest:
            await member.add_roles(guest, reason='Asphalt Union onboarding')
        await audit(member.guild, 'member-logs', f'Joined / Beigetreten: {member.mention} ({member.name}, ID: {member.id})')


@bot.event
async def on_member_remove(member):
    if not DRY_RUN and member.guild.id == GUILD_ID:
        await audit(member.guild, 'member-logs', f'Left / Verlassen: {member.name} (ID: {member.id})')


@bot.event
async def on_member_update(before, after):
    if not DRY_RUN and after.guild.id == GUILD_ID and before.roles != after.roles:
        await audit(after.guild, 'member-logs', f'Role update / Rollenänderung {after.mention} ({after.name}, ID: {after.id}): ' + ', '.join(r.name for r in after.roles if not r.is_default()))


@bot.event
async def on_member_ban(guild, user):
    if not DRY_RUN and guild.id == GUILD_ID:
        await audit(guild, 'moderation-logs', f'Ban: {user.name} (ID: {user.id})')


completed_role_removals = set()


@tasks.loop(minutes=1)
async def sync_portal_roles():
    guild = bot.get_guild(GUILD_ID)
    if not guild or DRY_RUN:
        return
    try:
        snapshot, removals = await asyncio.to_thread(
            fetch_roles, FLEET_PORTAL_URL, FLEET_BOT_SYNC_SECRET, role_catalogue(guild),
            FLEET_PORTAL_SYNC_URL, completed_role_removals,
        )
    except PortalHTTPError as exc:
        LOG.warning('Portal role sync failed: %s', exc)
        return
    except Exception as exc:
        LOG.warning('Portal role snapshot unavailable (%s via %s); keeping Discord roles',
                    type(exc).__name__, 'Docker network' if FLEET_PORTAL_SYNC_URL else 'public URL')
        return
    if FLEET_PORTAL_URL == 'https://asphaltunion.com':
        with DB:
            DB.execute(
                'INSERT OR IGNORE INTO portal_managed_roles SELECT ?, guild_id, user_id, role_id '
                'FROM portal_managed_roles WHERE origin=? AND guild_id=?',
                (FLEET_PORTAL_URL, LEGACY_PORTAL_ORIGIN, guild.id),
            )
            DB.execute('DELETE FROM portal_managed_roles WHERE origin=? AND guild_id=?',
                       (LEGACY_PORTAL_ORIGIN, guild.id))
    completed_role_removals.clear()
    for job, user_id in removals.items():
        try:
            member = await guild.fetch_member(user_id)
        except discord.NotFound:
            member = None
        except discord.HTTPException as exc:
            LOG.warning('Unable to fetch member for portal role removal %s (HTTP %s)', job, exc.status)
            continue
        try:
            if member is not None and not await remove_account_roles(member):
                LOG.warning('Discord role hierarchy blocks part of portal role removal %s', job)
                continue
        except discord.HTTPException as exc:
            LOG.warning('Unable to finish portal role removal %s (HTTP %s)', job, exc.status)
            continue
        DB.execute('DELETE FROM portal_managed_roles WHERE origin=? AND guild_id=? AND user_id=?',
                   (FLEET_PORTAL_URL, guild.id, user_id))
        completed_role_removals.add(job)

    for user_id, desired in snapshot.items():
        try:
            member = await guild.fetch_member(user_id)
            await apply_member_roles(DB, FLEET_PORTAL_URL, member, desired)
        except discord.NotFound:
            continue
        except discord.HTTPException as exc:
            LOG.warning('Unable to sync portal roles for %s (HTTP %s)', user_id, exc.status)


@bot.event
async def on_ready():
    if getattr(bot, '_lca_initialized', False):
        return
    g = bot.get_guild(GUILD_ID)
    if not g:
        LOG.error('Guild %s not found: check GUILD_ID and bot invitation', GUILD_ID)
        return
    bot._lca_initialized = True
    LOG.info('Asphalt Union bot connected to %s; DRY_RUN=%s APPLY_EXISTING=%s', g.name, DRY_RUN, APPLY_EXISTING)
    try:
        await rebrand_guild(g)
        await ensure_roles(g)
        try:
            await ensure_channels(g)
        except discord.HTTPException as exc:
            LOG.warning('Channel setup incomplete (HTTP %s); continuing with existing channels', exc.status)
        if DRY_RUN:
            LOG.info('Dry-run completed, no Discord objects changed.')
            return
        bot.add_view(RolePanel())
        bot.add_view(TicketPanel())
        bot.add_view(TicketFormPrompt())
        bot.add_view(ApplicationReview())
        async with LOCK:
            await publish_existing_ticket_form_prompts(g)
        await bot.tree.sync(guild=guild_commands)
        await publish_panels(g)
        for publish in (publish_company_structure, publish_official_skins):
            try:
                await publish(g)
            except discord.HTTPException as exc:
                LOG.warning('Could not update %s (HTTP %s)', publish.__name__, exc.status)
        await sync_template(g)
        reminders.start()
        if FLEET_PORTAL_URL and FLEET_BOT_SYNC_SECRET and not sync_portal_roles.is_running():
            sync_portal_roles.start()
        await audit(g, 'system-status', '✅ Asphalt Union Discord Bot online')
        LOG.info('Asphalt Union Discord Bot ready')
    except Exception:
        bot._lca_initialized = False
        LOG.exception('Bootstrap failed; fix permissions and restart container')
        raise


@bot.tree.error
async def on_tree_error(interaction, err):
    LOG.exception('Command failed', exc_info=err)
    message = '❌ Fehler / Error. Please contact staff.'
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


if __name__ == '__main__':
    if not os.getenv('DISCORD_TOKEN'):
        raise RuntimeError('DISCORD_TOKEN missing')
    bot.run(os.environ['DISCORD_TOKEN'])
