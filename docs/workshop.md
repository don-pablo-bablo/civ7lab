# Workshop items, tags, description, preview and uploads

`civ7lab workshop` changes a published item's tags, description or preview
image, or uploads a new version of its mod with release notes, the way the
SDK's Workshop Uploader does. Nothing else changes: the title and visibility
stay as they are. It can also [create](#create) a new item, which starts
hidden.

## Tags

Under Proton, the uploader will not tick its tag checkboxes, and Steam's web
page has no tag editor for this game.

```bash
civ7lab workshop tags 1234567890                              # show the tags
civ7lab workshop tags 1234567890 UI --dry-run                 # show now and new
civ7lab workshop tags 1234567890 "Game Setup" "Gameplay Tweaks"
```

The list you give is the whole new list. `Mod` is always kept, since without
it the item drops out of the Mod filter. Case does not matter, and commas work
as separators. A name outside the uploader's lists is refused, and the error
lists the valid ones.

A submit changes a public page, so dry-run first.

## Description

```bash
civ7lab workshop description 1234567890 workshop/description.txt --dry-run
civ7lab workshop description 1234567890 workshop/description.txt
```

Replaces the item's description with the file's text, in Steam's markup, and
changes nothing else. It shows the change as a diff first, and does nothing
if the two already match. Steam allows at most 8000 characters.

This keeps the Workshop page in step with a `description.txt` kept in the
mod's repository.

## Preview

```bash
civ7lab workshop preview 1234567890 workshop/preview.jpg --dry-run
civ7lab workshop preview 1234567890 workshop/preview.jpg
```

Replaces the item's main preview image, the one shown in the Workshop's
lists. Steam's web page cannot: its image editor only adds and removes the
extra images in the gallery. Steam takes a JPEG, PNG or GIF under 1 MB, and
anything else is refused before it is sent. The dry run shows the current
preview's URL and the new file's size.

## Upload

```bash
civ7lab workshop upload 1234567890 mod/my-mod --note notes.txt --dry-run
civ7lab workshop upload 1234567890 mod/my-mod --note notes.txt
```

Uploads the folder as the item's new version, with the file's text as its
release notes on the item's Change Notes page. The notes are in Steam's
markup, at most 8000 characters. Without `--note` the version goes up with
none.

The folder is the mod's own: once subscribed, the game finds the mod by the
`.modinfo` at the top of the item, so a folder without exactly one there is
refused. So is a modinfo whose version starts with 0, which the game lists
but never loads. Every file in the folder is uploaded, so the dry run lists
them all.

A dry run shows the mod's id and version, the files and the notes, and
submits nothing. The upload shows its progress, then waits for the web API's
update time to move.

## Create

```bash
civ7lab workshop create mod/my-mod --title "My Mod" --tags UI \
    --description workshop/description.txt --preview workshop/preview.jpg \
    --gallery workshop/one.png workshop/two.png --note notes.txt --dry-run
```

Creates a new item and sends its title, description, tags, preview, gallery
images and mod files.

`--gallery`, `--tags` and `--note` can be left out. The item is always hidden,
which Steam calls private. Make it public on its Steam page when it is ready.

Everything is checked before the item is created, and every problem is listed
at once:

- **Folder**: the same checks as [upload](#upload), and the modinfo needs an
  id.
- **Title**: one line, at most 128 bytes.
- **Description and notes**: at most 8000 characters each.
- **Images**: JPEG, PNG or GIF, each under 1 MB. That is Steam's limit for the
  gallery as well as the preview. A bigger file is refused rather than shrunk.
- **Steam**: running and logged on.

A dry run makes the same checks, so it needs Steam running too. It shows
everything that would be sent and creates nothing.

The new item's ID and URL are printed as soon as it exists. Each part is then
sent on its own. If one fails, the others are still sent and the command lists
what is not set. The one exception is hiding the item: if that fails, nothing
more is sent.

To finish, run the same command again. It goes on with the same item and sends
only what is missing. This has been tested without Steam only: see
[CONTRIBUTING.md](../CONTRIBUTING.md#known-gaps).

The other `workshop` commands look the item up in the public web API first, so
they work only once it is no longer hidden.

The ID and the finished parts are kept in a file named after the mod's id,
under `~/.local/share/civ7lab/workshop/`, or `%LOCALAPPDATA%\civ7lab\workshop\`
on Windows. While it exists, `create` never makes a second item for that mod.
If you delete the item on Steam and want a new one, delete the file too. It is
only on this machine, so do not run `create` for the same mod on another.

If Steam gives no clear answer to the create call, the item may exist. The
command then refuses to run again until you have looked at your Workshop items
and deleted the file.

Steam keeps an item hidden from everyone else until its creator accepts the
[Workshop legal agreement](https://steamcommunity.com/sharedfiles/workshoplegalagreement).
The command says so if Steam asks for it.

## Requirements

- **Steam**: running, and logged on as the item's creator. The command checks
  and refuses otherwise.
- **Steam's API library**: on Linux the Steam runtime's `libsteam_api.so`,
  under the Steam folder's `steamrt64/`, or else the one the game ships in
  `Base/Binaries/linux`, which Steam's update of 2026-10-15 left as the only
  one. On Windows the `steam_api64.dll` the game ships in
  `Base\Binaries\Win64`. No SDK download is needed.

It submits as the SDK's app, 3688890, as the uploader does, and falls back to
the game's, 1295660. `create` uses only the SDK's app, the creator app of
items made with the uploader. Afterwards it reads the tags, description or preview
back from Steam's public web API, which can lag a minute behind. `create` reads nothing back, since that API
does not show hidden items.
