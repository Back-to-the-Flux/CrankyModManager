# Cranky ModManager

A mod manager for **Dragon's Dogma 2**: it installs and removes mods, sorts out files two mods both
want, checks Nexus Mods and GitHub for updates, and downloads and installs them in one click. It can
take over the mods Fluffy Mod Manager installed without reinstalling them.

## What you need

- Windows 10 or 11 and Dragon's Dogma 2 on Steam
- A free Nexus Mods account, for update checks and downloads

Nothing else: Python is built into the exe.

## Install

1. Unzip the `Cranky ModManager` folder somewhere permanent, for example `C:\Games\Cranky ModManager`.
   The manager keeps its data (backups, mod archives) inside this folder, so don't put it in Downloads.
2. Double-click **Cranky ModManager.exe**.
   - The exe isn't signed, so Windows may say it "protected your PC". Click **More info**, then
     **Run anyway**. It only asks once.
   - Antivirus programs (Norton, for one) sometimes block or quarantine new, unsigned programs like
     this. If yours does, add an exclusion for the `Cranky ModManager` folder.
3. Optional: right-click `install.ps1` and choose **Run with PowerShell** to add Desktop and
   Start menu shortcuts.

**Updating Cranky ModManager:** it checks for new versions of itself along with your mods. When
there is one, the *Cranky ModManager* row at the top of the list shows it: select it and press
**Update**. It closes, updates and reopens; your mods, settings and backups (in `data`) are kept.
(By hand: close it and unzip the new version over the old folder.)

## First start

The setup window asks for three things:

- **Game folder.** It's found through Steam; change it only if it's wrong.
- **Mods you already have.**
  - If you used **Fluffy Mod Manager**, keep *Take over the mods Fluffy installed*. Press
    **Check Fluffy's mods** to see what will be taken over first.
  - Taking over doesn't reinstall anything. It records what Fluffy put in the game, keeps any
    settings files you edited, and makes a safety copy of your mod folders first.
  - **Close Fluffy before you start, and don't use it for Dragon's Dogma 2 afterwards.**
  - If you never used Fluffy, choose *Start fresh*.
- **Nexus Mods.** Paste your API key (nexusmods.com > Site preferences > API Keys > Personal API Key).
  Tick *Handle "Mod Manager Download" links* so the Nexus button sends files straight here. Links
  for other games keep going to Vortex, or whatever had them before.

Press **Set up**.

## Everyday use

| Button | What it does |
|---|---|
| Check updates | Asks Nexus and GitHub what's new (also done every time it opens) |
| Update | Downloads the selected mod's update and installs it |
| Update all | Updates every mod that has one (see below) |
| Add mod | Installs a mod archive (.zip, .7z or .rar) you downloaded yourself |
| Enable / Disable | Takes a mod out of the game without forgetting it, or puts it back |
| Verify | Re-checks every installed file and marks any that are missing or that you edited |
| Game folder | Opens the Dragon's Dogma 2 folder |
| Launch game | Starts the game through Steam |
| Settings | API key, Nexus links, folders, and *Uninstall all mods* |

- **Updates from Nexus** need a click on Nexus per file, even with Update all: the mod's download
  page opens, you press **Slow download**, and the manager downloads and installs it.
  RE Framework and mods released on GitHub update by themselves.
- **New mods:** press **Mod Manager Download** on a mod's Files page on Nexus, or use **Add mod**.
- **Right-click a mod** for more: Remove, and *Set update link* (paste the mod's Nexus page or
  GitHub repository if it isn't getting update checks).
- **What's new:** select a mod with an update to see its changelog in the About panel.
- **Locked files:** the game must be closed when mods are installed or removed (RE Framework's
  dinput8.dll is locked while it runs).
- **Uninstall all mods** (in Settings) takes every mod out, for a plain game. The same button then
  puts them back, with your edited settings.

## After taking over from Fluffy

Once you're happy everything works, Fluffy can be deleted. In the game folder these files and
folders are Fluffy's: `Modmanager.exe`, `Updater.exe`, `unrar.dll`, `fmodex64.dll`, `readme.txt`,
`change-log.txt`, `ModdedByFluffyModManager.txt`, and the `Games`, `Data`, `Legalese` and
`TmpDownload` folders.

- Leave `_storage_` alone: that one belongs to the game.
- Fluffy renames the game's crash reporter to `CrashReport_FMMBACKUP.exe` while mods are
  installed. You can rename it back to `CrashReport.exe`, or leave it.

## If something goes wrong

- `data\log.txt` lists everything the manager has done.
- `data\backups` has the safety copy made at setup, and copies of settings files you'd edited
  that a mod update replaced.
- Steam's **Verify integrity of game files** puts the game's own files back. Afterwards, press
  **Verify** to see which mod files need reinstalling.

## Removing Cranky ModManager

1. In **Settings**, press **Uninstall all mods** if you want the game back to plain.
2. Also in **Settings**, untick *Handle Nexus "Mod Manager Download" links*. That gives them back
   to the program that had them before.
3. Delete the folder and the shortcuts.
