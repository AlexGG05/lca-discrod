FLEETS = ['Truck', 'Escort', 'Bus']
EXEC = ['Chief Executive Officer', 'Chief Operating Officer']
GROUP = ['Human Resources Manager', 'Community Manager', 'Event Manager', 'Media Manager']
MANAGERS = [f + ' Fleet Manager' for f in FLEETS]
DISPATCH = [f + ' Dispatcher' for f in FLEETS]
DRIVERS = [f + ' Driver' for f in FLEETS]
MEMBERS = ['LCA Veteran', 'LCA Member', 'Trial Driver', 'VTC Partner', 'Applicant', 'Community Member', 'Guest', 'On Leave']
SELF = ['German', 'English', 'HaulMP', 'TruckersMP', 'Convoy Ping', 'Event Ping', 'News Ping', 'Media Ping']
ROLES = EXEC + GROUP + MANAGERS + DISPATCH + ['LCA Bot'] + DRIVERS + MEMBERS + SELF
STAFF = EXEC + GROUP + MANAGERS + DISPATCH
HR = EXEC + ['Human Resources Manager']
ACTIVE = STAFF + DRIVERS + ['LCA Member', 'Trial Driver']
COMM = ACTIVE + ['Community Member', 'Applicant', 'VTC Partner']
COLORS = dict(zip(EXEC + GROUP, [0xe74c3c, 0xe67e22, 0x9b59b6, 0x8e44ad, 0x16a085, 0xd35400]))
for f, color in zip(FLEETS, [0x3498db, 0xf1c40f, 0x2ecc71]):
    for suffix in [' Fleet Manager', ' Dispatcher', ' Driver']:
        COLORS[f + suffix] = color
COLORS.update({'LCA Bot': 0x607d8b, 'VTC Partner': 0xe91e63, 'Trial Driver': 0xaab7b8})

# v: is an internal marker; the actual Discord voice channel name begins with 🔊.
CATS = {
'INFORMATION': '👋・welcome|📜・rules|📢・announcements|🏢・about-lca|📊・company-structure|🔗・official-links|🤝・partners|🎭・select-roles',
'RECRUITMENT': '📋・requirements|📝・how-to-apply|🎫・apply-now|❓・questions',
'COMMUNITY': '💬・general-de|💬・general-en|👋・introductions|📸・screenshots|🎬・clips-and-videos|💭・off-topic|💡・suggestions|v:Community Lounge 01|v:Community Lounge 02|v:AFK',
'LCA MEMBERS': '📢・internal-announcements|💬・member-chat|📋・driver-information|📅・absence-notice|🎨・official-skins|📥・downloads-and-tools|💡・member-feedback|v:Drivers Lounge',
'TRUCK DIVISION': '📢・truck-announcements|💬・truck-chat|📅・truck-dispatch|📋・truck-information|📸・truck-gallery|v:Truck Convoy 01|v:Truck Convoy 02|v:Truck Dispatch Office',
'ESCORT DIVISION': '📢・escort-announcements|💬・escort-chat|📅・escort-dispatch|🚨・escort-requests|📋・escort-information|📸・escort-gallery|v:Escort Operations 01|v:Escort Operations 02|v:Escort Dispatch Office',
'BUS DIVISION': '📢・bus-announcements|💬・bus-chat|📅・bus-dispatch|📋・bus-information|📸・bus-gallery|v:Bus Operations 01|v:Bus Operations 02|v:Bus Dispatch Office',
'EVENTS & CONVOYS': '📅・upcoming-events|📝・convoy-registration|📋・convoy-information|💬・event-chat|📸・event-gallery|v:Event Briefing|v:Convoy 01|v:Convoy 02|v:Event Control',
'PARTNERSHIPS': '📢・partner-announcements|💬・partner-chat|📅・joint-events|🎫・partnership-request|v:Partner Meeting',
'SUPPORT': 'ℹ️・support-information|🎫・create-ticket|v:Support Waiting Room',
'STAFF AREA': '📢・staff-announcements|💬・staff-chat|📋・fleet-coordination|📅・event-planning|🎬・media-planning|📝・staff-tasks|v:Staff Meeting',
'HUMAN RESOURCES': '📥・applications|🆕・trial-drivers|👥・member-management|⬆️・promotions|⚠️・disciplinary-records|v:Recruitment Interview',
'EXECUTIVE OFFICE': '💬・executive-chat|📊・strategic-planning|🤝・partnership-negotiations|📋・management-decisions|v:Executive Meeting',
'SYSTEM & LOGS': '📋・audit-logs|🛡️・moderation-logs|👥・member-logs|🎫・ticket-logs|🤖・bot-commands|🟢・system-status'
}
# These channels have a replacement in the portal. Match category and exact
# channel name so custom channels elsewhere on the server are untouched.
PORTAL_ARCHIVE_CHANNELS = {
    'RECRUITMENT': {'📋・requirements', '📝・how-to-apply'},
    'COMMUNITY': {'💡・suggestions'},
    'LCA MEMBERS': {'📋・driver-information', '📅・absence-notice', '📥・downloads-and-tools', '💡・member-feedback'},
    'TRUCK DIVISION': {'📅・truck-dispatch', '📋・truck-information'},
    'ESCORT DIVISION': {'📅・escort-dispatch', '🚨・escort-requests', '📋・escort-information'},
    'BUS DIVISION': {'📅・bus-dispatch', '📋・bus-information'},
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
    'Driver Application': 'https://lcatransport.com/bewerben',
    'Partnership Request': 'https://lcatransport.com/fahrerportal?area=cooperation',
}

CATS = {name: [channel for channel in channels.split('|')
               if channel not in PORTAL_ARCHIVE_CHANNELS.get(name, ())]
        for name, channels in CATS.items()}
# None = public. Non-public members have explicit role allows.
ACCESS = [None, None, COMM, ACTIVE, ACTIVE, ACTIVE, ACTIVE, COMM,
          ['VTC Partner'] + EXEC, None, STAFF, HR, EXEC, EXEC]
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
assert len(CATS) == 14
assert sum(len(c) for c in CATS.values()) == 70
