import re

FLEETS = ['Truck', 'Escort', 'Bus']
EXEC = ['Chief Executive Officer', 'Chief Operating Officer']
GROUP = ['Human Resources Manager', 'Community Manager', 'Event Manager', 'Media Manager']
MANAGERS = [f + ' Fleet Manager' for f in FLEETS]
DISPATCH = [f + ' Dispatcher' for f in FLEETS]
DRIVERS = [f + ' Driver' for f in FLEETS]
MEMBERS = ['Asphalt Union Veteran', 'Asphalt Union Member', 'Trial Driver', 'VTC Partner', 'Applicant', 'Community Member', 'Guest', 'On Leave']
SELF = ['German', 'English', 'HaulMP', 'TruckersMP', 'Convoy Ping', 'Event Ping', 'News Ping', 'Media Ping']
ROLES = EXEC + GROUP + MANAGERS + DISPATCH + ['Asphalt Union Bot'] + DRIVERS + MEMBERS + SELF
STAFF = EXEC + GROUP + MANAGERS + DISPATCH
HR = EXEC + ['Human Resources Manager']
ACTIVE = STAFF + DRIVERS + ['Asphalt Union Member', 'Trial Driver']
COMM = ACTIVE + ['Community Member', 'Applicant', 'VTC Partner']
COLORS = dict(zip(EXEC + GROUP, [0xe74c3c, 0xe67e22, 0x9b59b6, 0x8e44ad, 0x16a085, 0xd35400]))
for f, color in zip(FLEETS, [0x3498db, 0xf1c40f, 0x2ecc71]):
    for suffix in [' Fleet Manager', ' Dispatcher', ' Driver']:
        COLORS[f + suffix] = color
COLORS.update({'Asphalt Union Bot': 0x607d8b, 'VTC Partner': 0xe91e63, 'Trial Driver': 0xaab7b8})

# v: is an internal marker; the actual Discord voice channel name begins with 🔊.
CATS = {
'INFORMATION': '👋・welcome|📜・rules|📢・announcements|🏢・about-asphalt-union|📊・company-structure|🔗・official-links|🤝・partners|🎭・select-roles',
'RECRUITMENT': '📋・requirements|📝・how-to-apply|🎫・apply-now|❓・questions',
'COMMUNITY': '💬・general-de|💬・general-en|👋・introductions|📸・screenshots|🎬・clips-and-videos|💭・off-topic|💡・suggestions|v:Community Lounge 01|v:Community Lounge 02|v:AFK',
'ASPHALT UNION MEMBERS': '📢・internal-announcements|💬・member-chat|📋・driver-information|📅・absence-notice|🎨・official-skins|📥・downloads-and-tools|💡・member-feedback|📸・member-gallery|v:Drivers Lounge 01|v:Drivers Lounge 02|v:Drivers Lounge 03',
'EVENTS & CONVOYS': '📅・upcoming-events|📝・convoy-registration|📋・convoy-information|💬・event-chat|📸・event-gallery|v:Event Briefing|v:Convoy 01|v:Convoy 02|v:Event Control',
'PARTNERSHIPS': '📢・partner-announcements|💬・partner-chat|📅・joint-events|🎫・partnership-request|v:Partner Meeting',
'SUPPORT': 'ℹ️・support-information|🎫・create-ticket|v:Support Waiting Room',
'STAFF AREA': '📢・staff-announcements|💬・staff-chat|📋・fleet-coordination|📅・event-planning|🎬・media-planning|📝・staff-tasks|v:Staff Meeting',
'HUMAN RESOURCES': '📥・applications|🆕・trial-drivers|👥・member-management|⬆️・promotions|⚠️・disciplinary-records|v:Recruitment Interview',
'EXECUTIVE OFFICE': '💬・executive-chat|📊・strategic-planning|🤝・partnership-negotiations|📋・management-decisions|v:Executive Meeting',
'SYSTEM & LOGS': '📋・audit-logs|🛡️・moderation-logs|👥・member-logs|🎫・ticket-logs|🤖・bot-commands|🟢・system-status'
}
RETIRED_FLEET_CATEGORIES = {fleet.upper() + ' DIVISION' for fleet in FLEETS}


def is_retired_fleet_category(name):
    words = ' '.join(re.findall(r'[A-Z]+', name.upper()))
    if words.endswith(' DIVISON'):
        words = words.removesuffix(' DIVISON') + ' DIVISION'
    return words in RETIRED_FLEET_CATEGORIES


# These channels have a replacement in the portal. Match category and exact
# channel name so custom channels elsewhere on the server are untouched.
PORTAL_ARCHIVE_CHANNELS = {
    'RECRUITMENT': {'📋・requirements', '📝・how-to-apply'},
    'COMMUNITY': {'💡・suggestions'},
    'ASPHALT UNION MEMBERS': {'📋・driver-information', '📅・absence-notice', '📥・downloads-and-tools', '💡・member-feedback'},
    'EVENTS & CONVOYS': {
        '📅・upcoming-events', '📝・convoy-registration', '📋・convoy-information',
        '📸・event-gallery', '🚛・lca-convoy-server',
    },
    'PARTNERSHIPS': {'📅・joint-events', '🎫・partnership-request'},
    'STAFF AREA': {'📅・event-planning', '📋・fleet-coordination', '📋・fleet-cordination'},
    'EXECUTIVE OFFICE': {'📋・skin-subscriptions'},
    'HUMAN RESOURCES': {'📥・applications', '🆕・trial-drivers', '👥・member-management', '⬆️・promotions'},
}
PORTAL_TICKETS = {
    'Driver Application': 'https://asphaltunion.com/bewerben',
    'Partnership Request': 'https://asphaltunion.com/fahrerportal?area=cooperation',
}

CATS = {name: [channel for channel in channels.split('|')
               if channel not in PORTAL_ARCHIVE_CHANNELS.get(name, ())]
        for name, channels in CATS.items()}
# None = public. Non-public members have explicit role allows.
ACCESS = {
    'INFORMATION': None,
    'RECRUITMENT': None,
    'COMMUNITY': COMM,
    'ASPHALT UNION MEMBERS': ACTIVE,
    'EVENTS & CONVOYS': COMM,
    'PARTNERSHIPS': ['VTC Partner'] + EXEC,
    'SUPPORT': None,
    'STAFF AREA': STAFF,
    'HUMAN RESOURCES': HR,
    'EXECUTIVE OFFICE': EXEC,
    'SYSTEM & LOGS': EXEC,
}
TICKETS = {
    'Driver Application': HR,
    'Partnership Request': EXEC,
    'General Support': EXEC + ['Community Manager'],
    'Report a Member': HR + ['Community Manager'],
    'Human Resources': HR,
    'Event Invitation': EXEC + ['Event Manager'],
    'Media Request': EXEC + ['Media Manager'],
    'Fleet Transfer': HR,
}
assert len(ROLES) == len(set(ROLES)) == 32
assert CATS.keys() == ACCESS.keys()
assert sum(len(c) for c in CATS.values()) == 55
