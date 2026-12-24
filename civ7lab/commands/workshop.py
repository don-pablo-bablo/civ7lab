"""workshop: Steam Workshop items."""

from __future__ import annotations

import difflib
import shlex
import sys
from pathlib import Path

from .. import workshop
from ._common import actions, command, print_json


def cmd_workshop(args) -> int:
    if args.action == "create":
        return cmd_create(args)
    item = workshop.details(args.item)
    if item.consumer_app_id != workshop.CONSUMER_APP_ID:
        print(f"item {item.id} is for app {item.consumer_app_id}, not Civ VII")
        return 1
    if args.action == "description":
        return cmd_description(args, item)
    if args.action == "upload":
        return cmd_upload(args, item)
    if args.action == "preview":
        return cmd_preview(args, item)
    if not args.tags:
        if args.json:
            print_json(item.__dict__)
            return 0
        print(f"{item.title} ({item.id})")
        print("  tags: " + (", ".join(item.tags) or "none"))
        return 0
    tags = workshop.resolve_tags(args.tags)
    dropped = [tag for tag in item.tags if tag not in tags]
    report = {
        "item": item.id,
        "title": item.title,
        "now": item.tags,
        "new": tags,
        "dropped": dropped,
    }
    if not args.json:
        print(f"{item.title} ({item.id})")
        print("  now: " + (", ".join(item.tags) or "none"))
        print("  new: " + ", ".join(tags))
        if dropped:
            print("  dropped: " + ", ".join(dropped))
    if args.dry_run:
        if args.json:
            print_json(report)
        else:
            print("dry run: nothing submitted")
        return 0
    submitted = workshop.submit(item, tags=tags)
    report["attempts"] = [{"app_id": a, "result": r} for a, r in submitted.attempts]
    if not args.json:
        for app_id, outcome in submitted.attempts:
            print(f"  submit as app {app_id}: {outcome}")
    if not submitted.ok:
        if args.json:
            print_json(report)
        return 1
    after = workshop.read_back(item.id, lambda now: sorted(now.tags) == sorted(tags))
    report["read_back"] = after.tags
    matched = sorted(after.tags) == sorted(tags)
    if args.json:
        print_json(report)
    else:
        print("  read back: " + (", ".join(after.tags) or "none"))
        if not matched:
            print(
                "  the web API does not show the new tags yet; it can lag. "
                f"Check again with: civ7lab workshop tags {item.id}"
            )
    return 0 if matched else 1


def cmd_description(args, item: workshop.Item) -> int:
    text = Path(args.file).read_text(encoding="utf-8").strip()
    print(f"{item.title} ({item.id})")
    if len(text) > workshop.DESCRIPTION_LIMIT:
        print(
            f"  {args.file} has {len(text)} characters; Steam takes at most "
            f"{workshop.DESCRIPTION_LIMIT}"
        )
        return 1
    if workshop.same_text(item.description, text):
        print(f"  the description already matches {args.file}")
        return 0
    changes = difflib.unified_diff(
        item.description.replace("\r\n", "\n").strip().splitlines(),
        text.splitlines(),
        "on Steam",
        args.file,
        lineterm="",
    )
    for line in changes:
        print(f"  {line}")
    if args.dry_run:
        print("dry run: nothing submitted")
        return 0
    submitted = workshop.submit(item, description=text)
    for app_id, outcome in submitted.attempts:
        print(f"  submit as app {app_id}: {outcome}")
    if not submitted.ok:
        return 1
    after = workshop.read_back(item.id, lambda now: workshop.same_text(now.description, text))
    if not workshop.same_text(after.description, text):
        print(
            "  the web API does not show the new description yet; it can lag. "
            f"Check again with: civ7lab workshop description {item.id} {args.file} --dry-run"
        )
        return 1
    print("  read back: matches")
    return 0


def print_mod(mod: workshop.ModFolder) -> None:
    print(f"  mod: {mod.id} {mod.version}")
    print(f"  folder: {mod.path}, {len(mod.files)} files, {mod.size / 1024:.0f} KB")
    for file in mod.files:
        print(f"    {file.relative_to(mod.path).as_posix()}")


def print_note(note: str) -> None:
    if note:
        print("  release notes:")
        for line in note.splitlines():
            print(f"    {line}")
    else:
        print("  release notes: none")


class Progress:
    """Prints an upload's percentage on one line.

    Steam's count drops back to 0 once the files are sent, while it commits
    the update, so only a rise is shown."""

    def __init__(self) -> None:
        self.shown = -1

    def __call__(self, done: int, total: int) -> None:
        percent = done * 100 // total if total else 0
        if percent > self.shown:
            self.shown = percent
            print(f"\r  uploading: {percent}%", end="", file=sys.stderr, flush=True)

    def end(self) -> None:
        if self.shown >= 0:
            print(file=sys.stderr)


def cmd_upload(args, item: workshop.Item) -> int:
    print(f"{item.title} ({item.id})")
    try:
        mod = workshop.mod_folder(Path(args.folder))
    except workshop.WorkshopError as error:
        print(f"  {error}")
        return 1
    try:
        note = Path(args.note).read_text(encoding="utf-8").strip() if args.note else ""
    except (OSError, UnicodeDecodeError) as error:
        print(f"  cannot read the release notes in {args.note}: {error}")
        return 1
    if len(note) > workshop.DESCRIPTION_LIMIT:
        print(
            f"  {args.note} has {len(note)} characters; Steam takes at most "
            f"{workshop.DESCRIPTION_LIMIT}"
        )
        return 1
    print_mod(mod)
    print_note(note)
    if args.dry_run:
        print("dry run: nothing submitted")
        return 0
    progress = Progress()
    submitted = workshop.submit(item, content=mod.path, note=note or None, progress=progress)
    progress.end()
    for app_id, outcome in submitted.attempts:
        print(f"  submit as app {app_id}: {outcome}")
    if not submitted.ok:
        return 1
    after = workshop.read_back(item.id, lambda now: now.updated > item.updated)
    if after.updated <= item.updated:
        print(
            "  the web API does not show the update yet; it can lag. Check the "
            "item's Change Notes page on Steam."
        )
        return 1
    print("  read back: updated")
    return 0


def cmd_preview(args, item: workshop.Item) -> int:
    print(f"{item.title} ({item.id})")
    try:
        image = workshop.preview_image(Path(args.image))
    except workshop.WorkshopError as error:
        print(f"  {error}")
        return 1
    print(f"  now: {item.preview_url or 'none'}")
    print(f"  new: {image}, {image.stat().st_size / 1024:.0f} KB")
    if args.dry_run:
        print("dry run: nothing submitted")
        return 0
    submitted = workshop.submit(item, preview=image)
    for app_id, outcome in submitted.attempts:
        print(f"  submit as app {app_id}: {outcome}")
    if not submitted.ok:
        return 1
    # Steam serves each new preview from a new URL.
    after = workshop.read_back(item.id, lambda now: now.preview_url != item.preview_url)
    if after.preview_url == item.preview_url:
        print(
            "  the web API does not show the new preview yet; it can lag. Check the "
            "item's page on Steam."
        )
        return 1
    print(f"  read back: {after.preview_url}")
    return 0


def cmd_create(args) -> int:
    problems: list[str] = []

    def check(function, *values):
        try:
            return function(*values)
        except (workshop.WorkshopError, OSError) as error:
            problems.append(str(error))
            return None

    title = check(workshop.item_title, args.title)
    mod = check(workshop.mod_folder, Path(args.folder))
    description = check(workshop.text_file, Path(args.description))
    tags = check(workshop.resolve_tags, args.tags)
    preview = check(workshop.new_image, Path(args.preview))
    gallery = [check(workshop.new_image, Path(image)) for image in args.gallery]
    note = check(workshop.text_file, Path(args.note)) if args.note else ""
    record = None
    if mod and not mod.id:
        problems.append(f"{mod.modinfo.name} has no mod id")
    elif mod:
        record = check(workshop.find_record, mod.id)
    owner = check(workshop.steam_account)
    if record and not record.item:
        problems.append(
            "an earlier create never heard back from Steam, so the item may exist.\n"
            f"    Look for it in {workshop.MY_ITEMS_URL}\n"
            f"    Delete it there if it does, then delete {record.path} and run this again"
        )
    elif record and owner and record.owner != owner:
        problems.append(
            f"item {record.item} belongs to {record.owner}, and Steam is logged on as {owner}"
        )

    # Each part is its own submit, so a failure leaves the others set and can
    # be named. Hiding the item comes first, before there is anything to see.
    parts = {
        "title and hidden": {"title": title, "hidden": True},
        "description": {"description": description},
        "tags": {"tags": tags},
        "preview": {"preview": preview},
        "gallery": {"gallery": gallery},
        "mod files": {"content": mod.path if mod else None, "note": note or None},
    }
    if not gallery:
        del parts["gallery"]
    if record and record.item:
        print(f"{title or 'title refused'} (item {record.item}, created earlier)")
        print(f"  {workshop.item_url(record.item)}")
        for part in record.done + record.unsure:
            parts.pop(part, None)
        if not parts and not problems:
            print("  every part was already sent; nothing to do")
            if record.unsure:
                print("  Steam gave no clear answer for the gallery: check the images on its page")
            print(f"  record: {record.path}")
            return 1
        print("  still to send: " + ", ".join(parts))
    else:
        print(f"{title or 'title refused'} (new item)")
        print("  visibility: hidden")
    if tags:
        print("  tags: " + ", ".join(tags))
    if preview:
        print(f"  preview: {preview}, {preview.stat().st_size / 1024:.0f} KB")
    if not args.gallery:
        print("  gallery: none")
    for image in filter(None, gallery):
        print(f"  gallery: {image}, {image.stat().st_size / 1024:.0f} KB")
    if mod:
        print_mod(mod)
    if note is not None:
        print_note(note)
    if description:
        print(f"  description, {len(description)} characters:")
        for line in description.splitlines():
            print(f"    {line}".rstrip())
    if owner:
        print(f"  Steam: running, logged on as {owner}")
    if problems:
        print("problems:")
        for problem in problems:
            print(f"  {problem}")
        print("nothing created or sent")
        return 1
    if args.dry_run:
        print("dry run: nothing created or sent")
        return 0

    legal = [False]
    if not record:

        def created(item_id: str, needs_legal: bool) -> None:
            legal[0] = needs_legal
            print(f"created item {item_id}")
            print(f"  {workshop.item_url(item_id)}", flush=True)

        try:
            record = workshop.create_item(mod.id, created)
        except workshop.CreateRefused as error:
            print(f"not created: {error}")
            return 1
        except workshop.WorkshopError as error:
            if not workshop.record_path(mod.id).exists():
                print(f"not created: {error}")
                return 1
            print(f"no clear answer from Steam: {error}")
            print(f"  The item may exist. Look for it in {workshop.MY_ITEMS_URL}")
            print("  Running this again will not make another one; it will say what to do.")
            return 1
        save_record(record)
    return send_parts(args, record, title, parts, legal[0])


def save_record(record: workshop.Record) -> None:
    try:
        record.save()
    except OSError as error:
        print(f"  cannot save {record.path}: {error}")
        print("  Do not run create again for this mod: it would not know what is set.")


def send_parts(args, record: workshop.Record, title: str, parts: dict, legal: bool) -> int:
    item = workshop.Item(record.item, title, record.owner, workshop.CONSUMER_APP_ID)
    missing = []
    for part, values in parts.items():
        if missing and missing[0] == "title and hidden":
            missing.append(part)
            continue
        progress = Progress() if part in ("gallery", "mod files") else None
        # Gallery images are added, not replaced, so sending them twice would
        # show them twice. They count as sent until Steam clearly says no.
        if part == "gallery":
            record.unsure.append(part)
            save_record(record)
        try:
            submitted = workshop.submit(
                item, app_ids=(workshop.CREATOR_APP_ID,), progress=progress, **values
            )
            ok, outcome = submitted.ok, submitted.attempts[-1][1]
        except (workshop.WorkshopError, OSError) as error:
            ok, outcome = False, str(error)
        if progress:
            progress.end()
        print(f"  {part}: {outcome}", flush=True)
        legal = legal or "legal agreement" in outcome
        if part == "gallery" and (ok or not workshop.no_clear_answer(outcome)):
            record.unsure.remove(part)
        if ok:
            record.done.append(part)
        elif part not in record.unsure:
            missing.append(part)
        save_record(record)
    if legal:
        print("  Steam needs you to accept the Workshop legal agreement. Until then the")
        print(f"  item stays hidden from everyone else: {workshop.LEGAL_URL}")
    if not missing and not record.unsure:
        print("done: the item is hidden. Steam's public web API does not show hidden items, so")
        print("nothing was read back. Look at the page while logged on, and make it public there.")
        return 0
    print("set: " + (", ".join(record.done) or "nothing"))
    if record.unsure:
        print("not known: gallery. Steam may have taken the images. Look at the item's page, and")
        print("add any that are missing there. This command will not send them again.")
    if missing:
        print("not set: " + ", ".join(missing))
        if "title and hidden" in missing:
            print("The item may not be hidden: check its visibility on its page.")
        print("To finish, run the same command again. It sends only what is not set, to this")
        print("item, and does not create another.")
        by_hand = {
            "description": ("description", args.description),
            "tags": ("tags", *(parts["tags"]["tags"] if "tags" in parts else ())),
            "preview": ("preview", args.preview),
            "mod files": ("upload", args.folder, *(("--note", args.note) if args.note else ())),
        }
        commands = [by_hand[part] for part in missing if part in by_hand]
        if commands:
            print("Once the item is no longer hidden, these work too:")
        for action, *rest in commands:
            print("  " + shlex.join(["civ7lab", "workshop", action, record.item, *rest]))
    return 1


def register(sub) -> None:
    parser = command(
        sub,
        "workshop",
        doc="workshop.md",
        examples="""
Creates a new, hidden item, or changes an item's tags, description, preview
image or mod files, and nothing else.
Needs Steam running and logged on as the item's creator. A submit changes a
public page, so dry-run first.

examples:
  civ7lab workshop tags 1234567890                          show the tags
  civ7lab workshop tags 1234567890 UI --dry-run             show now and new
  civ7lab workshop tags 1234567890 "Game Setup" "Gameplay Tweaks"
  civ7lab workshop description 1234567890 workshop/description.txt --dry-run
  civ7lab workshop upload 1234567890 mod/my-mod --note notes.txt --dry-run
  civ7lab workshop preview 1234567890 workshop/preview.jpg --dry-run
  civ7lab workshop create mod/my-mod --title "My Mod" --tags UI \\
      --description workshop/description.txt --preview workshop/preview.jpg \\
      --gallery workshop/one.png workshop/two.png --note notes.txt --dry-run""",
    )
    parser.set_defaults(func=cmd_workshop)
    act = actions(parser)
    tags = act.add_parser("tags", help="show or replace an item's tags")
    tags.add_argument("item", help="the Workshop item ID")
    tags.add_argument(
        "tags",
        nargs="*",
        help="the full new tag list; Mod is always kept. Quote names with "
        "spaces, or separate with commas. None: show the current tags",
    )
    tags.add_argument(
        "--dry-run", action="store_true", help="show the current and new tags without submitting"
    )
    tags.add_argument("--json", action="store_true")

    description = act.add_parser(
        "description", help="replace an item's description with a file's text"
    )
    description.add_argument("item", help="the Workshop item ID")
    description.add_argument("file", help="the new description, in Steam's markup")
    description.add_argument(
        "--dry-run", action="store_true", help="show what would change without submitting"
    )

    upload = act.add_parser(
        "upload", help="upload a new version of an item's mod, with release notes"
    )
    upload.add_argument("item", help="the Workshop item ID")
    upload.add_argument("folder", help="the mod's folder, with its .modinfo at the top")
    upload.add_argument("--note", help="a file with the release notes, in Steam's markup")
    upload.add_argument(
        "--dry-run", action="store_true", help="show what would be uploaded without submitting"
    )

    preview = act.add_parser("preview", help="replace an item's preview image")
    preview.add_argument("item", help="the Workshop item ID")
    preview.add_argument("image", help="the new preview: a JPEG, PNG or GIF under 1 MB")
    preview.add_argument(
        "--dry-run", action="store_true", help="show the current and new preview without submitting"
    )

    create = act.add_parser("create", help="create a new, hidden item for a mod")
    create.add_argument("folder", help="the mod's folder, with its .modinfo at the top")
    create.add_argument("--title", required=True, help="the item's title")
    create.add_argument(
        "--description", required=True, help="a file with the description, in Steam's markup"
    )
    create.add_argument(
        "--preview", required=True, help="the main image: a JPEG, PNG or GIF under 1 MB"
    )
    create.add_argument(
        "--gallery",
        nargs="+",
        action="extend",
        default=[],
        metavar="IMAGE",
        help="more images for the item's page, each under 1 MB",
    )
    create.add_argument(
        "--tags",
        nargs="+",
        action="extend",
        default=[],
        metavar="TAG",
        help="the item's tags; Mod is always added",
    )
    create.add_argument("--note", help="a file with the release notes, in Steam's markup")
    create.add_argument(
        "--dry-run",
        action="store_true",
        help="check everything and show what would be sent, without creating the item",
    )
