# Changelog

## 1.1.4
- Update checks always get GitHub's latest release list. GitHub lets caches keep it for a minute, so checking right after a release could miss it.

## 1.1.3
- Works with Norton's network monitoring: Norton can set SSLKEYLOGFILE for programs it watches, which made the exe's Python crash on its first download or update check. Cranky now ignores it.
- If checking for a new Cranky ModManager fails, its row says "check failed" with the reason (and the log records it), instead of "up to date".

## 1.1.2
- A Nexus file the author moved to Archived or Old versions no longer shows as an update when nothing newer is on Nexus (it said "update to 2.3" with 2.3 installed). The row stays up to date, with a note.

## 1.1.1
- Self-update no longer uses a hidden PowerShell script, which antivirus (Norton) flagged as a threat: the new version now installs itself over the old one, then reopens.

## 1.1.0
- Cranky ModManager now updates itself: it shows at the top of the list, and Update downloads the new version, closes, updates and reopens.
- Update all updates every mod that has one. GitHub mods download by themselves; Nexus pages open together for a click each.
- Uninstall all moved to Settings.
- Names no longer show an old version after an update (names taken over from Fluffy often had one).
- Own icon.

## 1.0.0
- First release: first-run setup that takes over Fluffy Mod Manager's mods (or starts fresh).
- Nexus and GitHub update checks, one-click updates, Nexus "Mod Manager Download" links.
- GitHub Mods section for mods released on GitHub (Hoarder Deluxe mods are recognised automatically).
