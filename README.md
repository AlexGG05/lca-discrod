# Asphalt Union — Discord Bot

**Driven Beyond Borders** · [Website](https://asphaltunion.com)

Discord-Bot für die endgültig ausgewählten **32 Rollen, 11 aktive Kategorien, 55 Basiskanäle (40 Text / 15 Voice)** und alle drei aktiven Flotten **Truck / Escort / Bus**.

- Idempotenter Discord-Server-Bootstrap: legt fehlende Objekte an; **löscht keine bestehenden Rollen, Kanäle oder Nachrichten**.
- Rechtevergabe, deutsche und englische Infotexte, Rollen-Selbstauswahl.
- Acht private Ticketarten, Transkripte, SQLite-Datenhaltung, 7-Tage-Probezeit mit HR-Reminder und manueller Freigabe.
- Discord-Servervorlage, Mitglieder- und Moderationslogs.
- GitHub Action baut bei jedem Push zu `asphalt-union` ein Docker-Image nach **ghcr.io/alexgg05/lca-discrod:asphalt-union**.
- Ein mit dem LCA-Container gescopeter Watchtower-Fork zieht Updates alle fünf Minuten.

## Arcane: Nur Docker Compose

1. Im Discord Developer Portal einen Bot erstellen, **Server Members Intent** aktivieren und mit Scopes `bot` sowie `applications.commands` einladen. Er braucht für die Einrichtung eine Rolle **oberhalb der 32 Asphalt-Union-Rollen**, mit **Manage Roles, Manage Channels, Manage Guild, Send Messages, Manage Messages, Read Message History**. Um die CEO-Rolle mit Administratorrecht zu erzeugen, benötigt er für die Ersteinrichtung selbst entsprechend ausreichende Rechte; diese nach Abschluss auf das Nötige reduzieren.
2. Discord-Server-ID kopieren (Entwicklermodus).
3. In Arcane einen Stack anlegen, [compose.yaml](compose.yaml) einfügen und die Stack-Variablen `DISCORD_TOKEN` und `GUILD_ID` angeben. **Niemals den Token in GitHub speichern.**
4. `DRY_RUN=true` für eine Vorschau; zum tatsächlichen Erstellen `DRY_RUN=false` verwenden. Der Compose-Standardwert ist `false`.
5. **`APPLY_EXISTING=false` beibehalten**, damit die Berechtigungen gleichnamiger vorhandener Kategorien, Kanäle und Rollen nicht umkonfiguriert werden. Fehlende Objekte werden trotzdem erstellt.
6. GitHub Action [Docker Publish](.github/workflows/docker-publish.yml) prüfen. Sobald das Image erzeugt wurde, muss es bei einem öffentlichen Deployment als **Public** freigeschaltet werden, sofern GHCR es zunächst privat angelegt hat.

**Hinweis:** Die neue GitHub Action muss einmal erfolgreich gelaufen sein, bevor Arcane das Image ziehen kann.

## Automatische Updates

Der Compose-Stack enthält `nickfedor/watchtower`, den weiterhin gepflegten Fork des archivierten ursprünglichen Watchtower. Dieser prüft ausschließlich den mit `com.centurylinklabs.watchtower.scope=lca-discord` markierten Bot-Container.

**Sicherheit:** Das Mounten von `/var/run/docker.sock` gibt dem Update-Container weitreichenden Zugriff auf den Docker-Host. Wenn du das vermeiden möchtest, entferne den Dienst `lca-updater` aus Compose und aktiviere die Container-Update-Funktion in Arcane.

## Einstieg auf Discord

Im Welcome-Kanal führt die zweisprachige Anleitung zum
[Fahrerportal](https://asphaltunion.com/fahrerportal). Mitglieder bestätigen
ihre E-Mail-Adresse und verknüpfen dann im Portal ihr Discord-Konto. Beim
nächsten Abgleich erhält das Discord-Konto die Rolle **Community Member**,
und der Bot entfernt anschließend die Einstiegsrolle **Guest**.

## Slash-Befehle

| Kommando | Funktion |
|---|---|
| `/trial @user Truck/ Escort/ Bus` | Probezeit starten (HR) |
| `/promote @user` | Nach mindestens 7 Tagen manuell freigeben (HR/Flottenleitung) |
| `/fleet @user Truck/ Escort/ Bus` | Hauptflotte wechseln (HR) |
| `/absence true/false` | On-Leave-Rolle setzen/entfernen |
| `/close` | Privates Ticket schließen und Transkript sichern |
| `/template` | Native Discord-Servervorlage aktualisieren (CEO/COO) |

## Datenspeicherung und Schutz vorhandener Inhalte

Im Named Volume `lca_discord_data` liegen die SQLite-Datenbank und Ticket-Transkripte. Bei einem normalen Image-Update bleibt das Volume bestehen. Transkripte enthalten möglicherweise personenbezogene Inhalte; Backup- und Aufbewahrungsregeln beachten.

`APPLY_EXISTING=false` verhindert Änderungen an **gleichnamigen vorhandenen** Rollen/Kanälen, nicht die Erstellung fehlender oder umbenannter Objekte. Neue Begrüßungs- und Ticketpanels werden gepostet, wenn der Bot keinen bestehenden eigenen Panel-Eintrag hat. Ein Server-Testlauf ist daher empfehlenswert.

Discord-Servervorlagen kopieren **keine Bots, Nachrichten, Tickets oder persistente Daten**. Die Erzeugung kann bei Discord-Serverbeschränkungen fehlschlagen; dann steht der Fehler im Container-Log.

## Fehlerbehebung

- **Image not found / unauthorized:** GitHub Action überprüfen, GHCR-Paket gegebenenfalls öffentlich machen.
- **Missing Permissions / Forbidden:** Discord-Botrolle oberhalb der Asphalt-Union-Rollen platzieren und Einladungsberechtigungen prüfen.
- **Keine Änderungen:** `DRY_RUN` prüfen.
- **Rollen oder Kanäle existieren bereits:** Werden mit `APPLY_EXISTING=false` nicht überschrieben; exakte Namensgleichheit erforderlich.
- **Command not found:** `applications.commands` beim Invite prüfen; Bot neu starten.
- **Template failed:** `Manage Guild` sowie Discord-Template-Unterstützung prüfen.

## Entwicklung

```bash
python -m compileall -q bot.py config.py
python -m unittest discover -s tests -v
```

Der Docker-Build wird über GitHub Actions automatisch ausgeführt. Vor dem produktiven Einsatz empfiehlt sich ein Test auf einem separaten Discord-Server.

## Fahrerportal-Rangabgleich

Nutze für diesen Stand das Image-Tag `asphalt-union` aus der Compose.
Hinterlege `FLEET_PORTAL_URL` (HTTPS-Adresse ohne weiteren Pfad) und denselben
zufälligen `FLEET_BOT_SYNC_SECRET` mit mindestens 32 Zeichen wie im Website-Projekt.
Im Portal trägt ein Admin die Discord-Rollen-IDs je Portalrang ein. Sobald ein
Fahrer Discord verknüpft hat, gleicht der Bot seine Rollen etwa einmal pro Minute ab.
Die Rolle des Bots muss über den Zielrollen liegen und Rollen verwalten dürfen.
Bei einer Entfernung im Portal entfernt der Bot nur Rollen, die er für diese
Verknüpfung selbst vergeben hat. Bereits separat erteilte Discord-Rollen bleiben
bestehen. Bei einem Fehler beim Portalabruf führt der Bot keine Änderungen aus.

Standardmäßig greift der Bot über `https://asphaltunion.com` auf das Portal zu. Bei
einer bestehenden Installation in Arcane das Image und `FLEET_PORTAL_URL`
im vorhandenen Bot-Projekt ändern und das bisherige Volume an `/data`
beibehalten. Einen alten Wert für `FLEET_PORTAL_SYNC_URL` entfernen, damit der
Bot die neue öffentliche Adresse verwendet.

Beim ersten Start werden vorhandene LCA-Mitgliedsrollen und der Info-Kanal in
derselben Discord-Instanz umbenannt. Dadurch bleiben Rollen-IDs und bisherige
Zuweisungen erhalten. Die Bot-Infotexte und das Skin-Bild werden im bestehenden
Panel aktualisiert, sofern der Bot es über sein Datenvolume wiederfindet.
Der Bot benennt den über `GUILD_ID` ausgewählten Discord-Server in Asphalt Union
um und setzt bei der Umbenennung das Asphalt-Union-Icon.

## Kanäle mit Ersatz im Fahrerportal

Der Bot verschiebt bestehende Kanalduplikate beim Start in `ARCHIVE · PORTAL`, sobald `DRY_RUN=false` gesetzt ist. Das Archiv ist für Leitung und Bot zugänglich. Nachrichtenverläufe bleiben erhalten. Die Archivierung betrifft nur die in `config.py` festgelegten Kanalnamen in ihren ursprünglichen Kategorien.

Neue Fahrerbewerbungen und Partnerschaftsanträge laufen über das Fahrerportal. Der Discord-Kanal `apply-now` verlinkt direkt zur Bewerbung. Bestehende Tickets bleiben für die Bearbeitung erreichbar. Private Support- und Meldetickets, Chat- und Sprachkanäle, Ankündigungen sowie `official-skins` bleiben im Discord.

Wenn die optionale Skin-Verwaltung aktiviert ist, können CEO und COO `/skin` in `executive-chat` verwenden.

Die Kanäle der bisherigen drei Flottenkategorien werden archiviert und die leeren Kategorien entfernt. Unter `ASPHALT UNION MEMBERS` gibt es eine gemeinsame `member-gallery` und die Sprachkanäle `Drivers Lounge 01–03`.
