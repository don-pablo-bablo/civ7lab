"""Offline tests for `workshop`: the tag rules, reading the web API's reply,
dry runs, and creating an item through a stand-in for Steam's library.
Nothing here talks to Steam or the network.
"""

import ctypes
import itertools
import os
import types

import pytest

from civ7lab import commands, workshop

REPLY = {
    "response": {
        "result": 1,
        "resultcount": 1,
        "publishedfiledetails": [
            {
                "publishedfileid": "1234567890",
                "result": 1,
                "title": "Example Mod",
                "creator": "76561198000000000",
                "consumer_app_id": 1295660,
                "tags": [{"tag": "Mod"}, {"tag": "Legacy Thing"}],
            }
        ],
    }
}


def test_mod_always_first():
    assert workshop.resolve_tags(["UI"]) == ["Mod", "UI"]
    assert workshop.resolve_tags([]) == ["Mod"]
    assert workshop.resolve_tags(["game setup", "Mod", "GAMEPLAY TWEAKS"]) == [
        "Mod",
        "Game Setup",
        "Gameplay Tweaks",
    ]


def test_commas_and_duplicates():
    assert workshop.resolve_tags(["Mod, Game Setup", "Game Setup,UI"]) == [
        "Mod",
        "Game Setup",
        "UI",
    ]


def test_unknown_refused():
    try:
        workshop.resolve_tags(["UI", "Gameplay"])
    except workshop.WorkshopError as error:
        assert "Gameplay" in str(error).splitlines()[0]
    else:
        raise AssertionError("an unknown tag was accepted")


def test_parse_details():
    item = workshop.parse_details(REPLY, "1234567890")
    assert item.title == "Example Mod"
    assert item.consumer_app_id == 1295660
    assert item.tags == ["Mod", "Legacy Thing"]


def test_missing_item():
    reply = {"response": {"publishedfiledetails": [{"publishedfileid": "1", "result": 9}]}}
    try:
        workshop.parse_details(reply, "1")
    except workshop.WorkshopError:
        pass
    else:
        raise AssertionError("a missing item was parsed")


def test_submit_result_layout():
    # SubmitItemUpdateResult_t: EResult, bool, then the uint64 at offset 8.
    assert workshop.SubmitItemUpdateResult.item_id.offset == 8
    assert ctypes.sizeof(workshop.SubmitItemUpdateResult) == 16


def test_dry_run_submits_nothing(monkeypatch, capsys):
    # Steam and the web API are the boundary; everything inside runs for real.
    monkeypatch.setattr(workshop, "details", lambda item_id: workshop.parse_details(REPLY, item_id))

    def refuse(*args, **kwargs):
        raise AssertionError("dry run submitted")

    monkeypatch.setattr(workshop, "submit", refuse)
    code = commands.main(["workshop", "tags", "1234567890", "UI", "--dry-run"])
    text = capsys.readouterr().out
    assert code == 0
    assert "  now: Mod, Legacy Thing" in text
    assert "  new: Mod, UI" in text
    assert "  dropped: Legacy Thing" in text
    assert "dry run: nothing submitted" in text


def item_with(description):
    reply = {
        "response": {
            "publishedfiledetails": [
                {**REPLY["response"]["publishedfiledetails"][0], "description": description}
            ]
        }
    }
    return lambda item_id: workshop.parse_details(reply, item_id)


def test_a_description_dry_run_shows_the_change_and_submits_nothing(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(workshop, "details", item_with("Old line\r\nKept line"))

    def refuse(*args, **kwargs):
        raise AssertionError("dry run submitted")

    monkeypatch.setattr(workshop, "submit", refuse)
    text = tmp_path / "description.txt"
    text.write_text("New line\nKept line\n", encoding="utf-8")
    code = commands.main(["workshop", "description", "1234567890", str(text), "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "  -Old line" in out and "  +New line" in out and "   Kept line" in out
    assert "dry run: nothing submitted" in out


def test_a_matching_description_is_left_alone(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(workshop, "details", item_with("Same\r\ntext"))
    text = tmp_path / "description.txt"
    text.write_text("Same\ntext\n\n", encoding="utf-8")
    assert commands.main(["workshop", "description", "1234567890", str(text)]) == 0
    assert "already matches" in capsys.readouterr().out


def test_a_description_over_steams_limit_is_refused(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(workshop, "details", item_with(""))
    text = tmp_path / "description.txt"
    text.write_text("x" * (workshop.DESCRIPTION_LIMIT + 1), encoding="utf-8")
    assert commands.main(["workshop", "description", "1234567890", str(text)]) == 1
    assert "at most 8000" in capsys.readouterr().out


def make_mod(folder, version="1.1.0"):
    folder.mkdir()
    (folder / "my-mod.modinfo").write_text(
        f'<?xml version="1.0"?>\n<Mod id="my-mod" version="{version}" xmlns="ModInfo"/>\n',
        encoding="utf-8",
    )
    (folder / "ui").mkdir()
    (folder / "ui" / "panel.js").write_text("// panel\n", encoding="utf-8")
    return folder


def test_parse_details_reads_the_update_time():
    reply = {
        "response": {
            "publishedfiledetails": [
                {**REPLY["response"]["publishedfiledetails"][0], "time_updated": 1760400000}
            ]
        }
    }
    assert workshop.parse_details(reply, "1234567890").updated == 1760400000


def test_a_mod_folder_is_read_from_its_modinfo(tmp_path):
    mod = workshop.mod_folder(make_mod(tmp_path / "my-mod"))
    assert (mod.id, mod.version) == ("my-mod", "1.1.0")
    assert [f.name for f in mod.files] == ["my-mod.modinfo", "panel.js"]


def test_a_mod_folder_with_a_version_starting_with_0_is_refused(tmp_path):
    try:
        workshop.mod_folder(make_mod(tmp_path / "my-mod", version="0.9.0"))
    except workshop.WorkshopError as error:
        assert "never loads it" in str(error)
    else:
        raise AssertionError("a 0.x version was accepted")


def test_a_folder_without_a_modinfo_at_its_top_is_refused(tmp_path):
    # The parent of a mod's folder: the game would not find the mod.
    make_mod(tmp_path / "my-mod")
    try:
        workshop.mod_folder(tmp_path)
    except workshop.WorkshopError as error:
        assert "0 .modinfo files" in str(error)
    else:
        raise AssertionError("a folder without a .modinfo was accepted")


def test_an_upload_dry_run_lists_the_files_and_notes_and_submits_nothing(
    monkeypatch, capsys, tmp_path
):
    monkeypatch.setattr(workshop, "details", item_with(""))

    def refuse(*args, **kwargs):
        raise AssertionError("dry run submitted")

    monkeypatch.setattr(workshop, "submit", refuse)
    folder = make_mod(tmp_path / "my-mod")
    note = tmp_path / "notes.txt"
    note.write_text("[list][*]New sizes[/list]\n", encoding="utf-8")
    code = commands.main(
        ["workshop", "upload", "1234567890", str(folder), "--note", str(note), "--dry-run"]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "  mod: my-mod 1.1.0" in out
    assert "    ui/panel.js" in out
    assert "    [list][*]New sizes[/list]" in out
    assert "dry run: nothing submitted" in out


def test_an_upload_sends_the_folder_and_notes(monkeypatch, capsys, tmp_path):
    times = iter([100, 200])

    def details(item_id):
        reply = {
            "response": {
                "publishedfiledetails": [
                    {**REPLY["response"]["publishedfiledetails"][0], "time_updated": next(times)}
                ]
            }
        }
        return workshop.parse_details(reply, item_id)

    sent = {}

    def submit(item, **kwargs):
        sent.update(kwargs)
        return workshop.Submitted(workshop.CREATOR_APP_ID, [(workshop.CREATOR_APP_ID, "OK")])

    monkeypatch.setattr(workshop, "details", details)
    monkeypatch.setattr(workshop, "submit", submit)
    folder = make_mod(tmp_path / "my-mod")
    note = tmp_path / "notes.txt"
    note.write_text("Fixes\n", encoding="utf-8")
    code = commands.main(["workshop", "upload", "1234567890", str(folder), "--note", str(note)])
    assert code == 0
    assert sent["content"] == folder and sent["note"] == "Fixes"
    assert "  read back: updated" in capsys.readouterr().out


def test_an_unreadable_note_is_refused(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(workshop, "details", item_with(""))
    folder = make_mod(tmp_path / "my-mod")
    note = tmp_path / "notes.txt"
    note.write_bytes(b"\xff\xfe not text")
    code = commands.main(["workshop", "upload", "1234567890", str(folder), "--note", str(note)])
    assert code == 1
    assert "cannot read the release notes" in capsys.readouterr().out


def test_an_interface_is_its_newest_version_in_the_library():
    newer, older = object(), object()
    lib = types.SimpleNamespace(SteamAPI_SteamUtils_v011=newer, SteamAPI_SteamUtils_v010=older)
    assert workshop.interface(lib, "SteamAPI_SteamUtils", ("v011", "v010")) is newer


def test_the_games_library_has_an_older_steam_utils():
    older = object()
    lib = types.SimpleNamespace(SteamAPI_SteamUtils_v010=older)
    assert workshop.interface(lib, "SteamAPI_SteamUtils", ("v011", "v010")) is older


def test_a_library_without_the_interface_is_refused():
    with pytest.raises(workshop.WorkshopError, match="SteamAPI_SteamUGC"):
        workshop.interface(types.SimpleNamespace(), "SteamAPI_SteamUGC", ("v021",))


def test_parse_details_reads_the_preview_url():
    reply = {
        "response": {
            "publishedfiledetails": [
                {
                    **REPLY["response"]["publishedfiledetails"][0],
                    "preview_url": "https://images.steamusercontent.com/ugc/1/",
                }
            ]
        }
    }
    assert workshop.parse_details(reply, "1234567890").preview_url.endswith("/ugc/1/")


def test_a_preview_over_1_mb_is_refused(tmp_path):
    image = tmp_path / "preview.jpg"
    image.write_bytes(b"\0" * workshop.PREVIEW_LIMIT)
    with pytest.raises(workshop.WorkshopError, match="under 1024 KB"):
        workshop.preview_image(image)


def test_a_preview_that_is_not_an_image_is_refused(tmp_path):
    image = tmp_path / "preview.webp"
    image.write_bytes(b"RIFF")
    with pytest.raises(workshop.WorkshopError, match="not a JPEG, PNG or GIF"):
        workshop.preview_image(image)


def test_a_preview_dry_run_submits_nothing(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(workshop, "details", item_with(""))

    def refuse(*args, **kwargs):
        raise AssertionError("dry run submitted")

    monkeypatch.setattr(workshop, "submit", refuse)
    image = tmp_path / "preview.jpg"
    image.write_bytes(b"\xff\xd8 jpeg")
    code = commands.main(["workshop", "preview", "1234567890", str(image), "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "  now: none" in out
    assert "dry run: nothing submitted" in out


def test_a_preview_sends_the_image_and_reads_back_its_new_url(monkeypatch, capsys, tmp_path):
    urls = iter(
        ["https://images.steamusercontent.com/ugc/1/", "https://images.steamusercontent.com/ugc/2/"]
    )

    def details(item_id):
        reply = {
            "response": {
                "publishedfiledetails": [
                    {**REPLY["response"]["publishedfiledetails"][0], "preview_url": next(urls)}
                ]
            }
        }
        return workshop.parse_details(reply, item_id)

    sent = {}

    def submit(item, **kwargs):
        sent.update(kwargs)
        return workshop.Submitted(workshop.CREATOR_APP_ID, [(workshop.CREATOR_APP_ID, "OK")])

    monkeypatch.setattr(workshop, "details", details)
    monkeypatch.setattr(workshop, "submit", submit)
    image = tmp_path / "preview.jpg"
    image.write_bytes(b"\xff\xd8 jpeg")
    code = commands.main(["workshop", "preview", "1234567890", str(image)])
    assert code == 0
    assert sent == {"preview": image}
    assert "  read back: https://images.steamusercontent.com/ugc/2/" in capsys.readouterr().out


# --------------------------------------------------------------------------
# create
# --------------------------------------------------------------------------

NEW_ID = 3900000001


class FakeSteam:
    """Steam's API library, as far as `create` uses it. It keeps the calls in
    order. `results` gives the EResult of a submit holding a given call, and
    None means Steam never answers."""

    def __init__(self):
        self.calls = []
        self.submits = []
        self.pending = []
        self.results = {}
        self.create_result = 1
        self.legal = False
        self.logged_on = True
        self.init = 0
        self.apps = []

    def __getattr__(self, name):
        if name.startswith("SteamAPI_ISteamUGC_"):
            return lambda ugc, handle, *values: self.set(name.rsplit("_", 1)[1], *values)
        if name.startswith("SteamAPI_"):
            return lambda *values: 1
        raise AttributeError(name)

    def set(self, name, *values):
        self.pending.append((name, *values))
        return True

    def SteamAPI_InitFlat(self, message):
        self.apps.append(os.environ["SteamAppId"])  # noqa: SIM112
        return self.init

    def SteamAPI_ISteamUser_BLoggedOn(self, user):
        return self.logged_on

    def SteamAPI_ISteamUser_GetSteamID(self, user):
        return 76561198000000000

    def SteamAPI_ISteamUGC_CreateItem(self, ugc, app_id, file_type):
        self.calls.append(("CreateItem", app_id, file_type))
        self.answer = self.create_result
        return 1

    def SteamAPI_ISteamUGC_StartItemUpdate(self, ugc, app_id, item_id):
        assert (app_id, item_id) == (1295660, NEW_ID)
        self.pending = []
        return 5

    def SteamAPI_ISteamUGC_GetItemUpdateProgress(self, *values):
        return 0

    def SteamAPI_ISteamUGC_SubmitItemUpdate(self, ugc, handle, note):
        self.submits.append((self.pending, note))
        names = [name for name, *_ in self.pending]
        self.answer = next((r for name, r in self.results.items() if name in names), 1)
        return 2

    def SteamAPI_ISteamUtils_IsAPICallCompleted(self, utils, call, failed):
        return self.answer is not None

    def SteamAPI_ISteamUtils_GetAPICallResult(self, utils, call, result, size, callback, failed):
        assert callback == (3403 if call == 1 else 3404)
        result._obj.result = self.answer
        result._obj.item_id = NEW_ID if self.answer == 1 else 0
        result._obj.needs_legal_agreement = self.legal
        return True

    def names(self):
        return [[name for name, *_ in pending] for pending, _ in self.submits]


@pytest.fixture
def steam(monkeypatch, tmp_path):
    fake = FakeSteam()
    monkeypatch.setattr(workshop, "_library", fake)
    # Steam's app ID variables are put back after the test.
    monkeypatch.setenv("SteamAppId", "0")
    monkeypatch.setenv("SteamGameId", "0")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))

    def refuse(*args, **kwargs):
        raise AssertionError("create read the web API")

    monkeypatch.setattr(workshop, "details", refuse)
    return fake


@pytest.fixture
def create_args(tmp_path):
    folder = make_mod(tmp_path / "my-mod")
    files = {
        "description.txt": b"What it does\n",
        "notes.txt": b"First release\n",
        "preview.jpg": b"\xff\xd8\xff" + b"\0" * 20,
        "one.png": b"\x89PNG\r\n\x1a\n" + b"\0" * 20,
        "two.png": b"\x89PNG\r\n\x1a\n" + b"\0" * 20,
    }
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    at = {name: str(tmp_path / name) for name in files}
    return [
        *("workshop", "create", str(folder), "--title", "My Mod", "--tags", "UI"),
        *("--description", at["description.txt"], "--preview", at["preview.jpg"]),
        *("--gallery", at["one.png"], at["two.png"], "--note", at["notes.txt"]),
    ]


def test_create_result_layout():
    # CreateItemResult_t: EResult, uint64, bool, packed to 4 or to 8 bytes.
    linux, windows = workshop.create_result_type(4), workshop.create_result_type(8)
    assert (linux.item_id.offset, linux.needs_legal_agreement.offset) == (4, 12)
    assert (windows.item_id.offset, windows.needs_legal_agreement.offset) == (8, 16)
    assert (ctypes.sizeof(linux), ctypes.sizeof(windows)) == (16, 24)


def test_create_makes_a_hidden_item_and_sends_every_part(steam, create_args, capsys, tmp_path):
    assert commands.main(create_args) == 0
    out = capsys.readouterr().out
    assert steam.calls == [("CreateItem", 1295660, 0)]
    assert set(steam.apps) == {"3688890"}
    assert steam.names() == [
        ["SetItemTitle", "SetItemVisibility"],
        ["SetItemDescription"],
        ["SetItemTags"],
        ["SetItemPreview"],
        ["AddItemPreviewFile", "AddItemPreviewFile"],
        ["SetItemContent"],
    ]
    assert steam.submits[0][0] == [("SetItemTitle", b"My Mod"), ("SetItemVisibility", 2)]
    one = str((tmp_path / "one.png").resolve()).encode()
    assert steam.submits[4][0][0] == ("AddItemPreviewFile", one, 0)
    assert [note for _, note in steam.submits] == [None] * 5 + [b"First release"]
    assert out.index(f"created item {NEW_ID}") < out.index("title and hidden: OK")
    assert f"filedetails/?id={NEW_ID}" in out
    assert "done: the item is hidden" in out


def test_the_id_is_printed_before_anything_is_sent(steam, create_args, capsys, monkeypatch):
    def submit(*args, **kwargs):
        assert f"created item {NEW_ID}" in capsys.readouterr().out
        raise KeyboardInterrupt

    monkeypatch.setattr(workshop, "submit", submit)
    with pytest.raises(KeyboardInterrupt):
        commands.main(create_args)
    assert workshop.find_record("my-mod").item == str(NEW_ID)


def test_a_create_dry_run_shows_everything_and_creates_nothing(
    steam, create_args, capsys, tmp_path
):
    assert commands.main([*create_args, "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert steam.calls == [] and steam.submits == []
    assert not (tmp_path / "data").exists()
    for text in ("visibility: hidden", "tags: Mod, UI", "preview.jpg", "one.png", "two.png"):
        assert text in out
    for text in ("ui/panel.js", "First release", "What it does", "nothing created or sent"):
        assert text in out


def test_every_problem_is_listed_and_nothing_is_created(steam, create_args, capsys, tmp_path):
    steam.logged_on = False
    (tmp_path / "one.png").write_bytes(b"\0" * workshop.PREVIEW_LIMIT)
    (tmp_path / "two.png").write_bytes(b"not an image at all")
    (tmp_path / "description.txt").write_text("x" * 8001, encoding="utf-8")
    create_args[create_args.index("My Mod")] = "é" * 65
    create_args[create_args.index("UI")] = "Nonsense"
    assert commands.main(create_args) == 1
    out = capsys.readouterr().out
    assert steam.calls == []
    for text in (
        "the title is 130 bytes",
        "at most 8000",
        "not a Civ VII Workshop tag: Nonsense",
        "one.png is 1024 KB; Steam takes under 1024 KB",
        "two.png does not hold",
        "not logged on",
    ):
        assert text in out


def test_steam_not_running_creates_nothing(steam, create_args, capsys):
    steam.init = 2
    assert commands.main(create_args) == 1
    assert "no Steam client running" in capsys.readouterr().out
    assert steam.calls == []


def test_a_failed_part_is_named_and_a_second_run_sends_only_that(steam, create_args, capsys):
    steam.results = {"SetItemTags": 8, "SetItemContent": 2}
    assert commands.main(create_args) == 1
    out = capsys.readouterr().out
    assert "  tags: InvalidParam" in out
    assert "set: title and hidden, description, preview, gallery\n" in out
    assert "not set: tags, mod files" in out
    assert f"civ7lab workshop tags {NEW_ID} Mod UI" in out
    assert f"civ7lab workshop upload {NEW_ID}" in out

    steam.results, steam.submits = {}, []
    assert commands.main(create_args) == 0
    assert "still to send: tags, mod files" in capsys.readouterr().out
    assert steam.names() == [["SetItemTags"], ["SetItemContent"]]
    assert len(steam.calls) == 1

    assert commands.main(create_args) == 1
    assert "nothing to do" in capsys.readouterr().out
    assert len(steam.calls) == 1


def test_nothing_more_is_sent_if_the_item_cannot_be_hidden(steam, create_args, capsys):
    steam.results = {"SetItemVisibility": 2}
    assert commands.main(create_args) == 1
    out = capsys.readouterr().out
    assert steam.names() == [["SetItemTitle", "SetItemVisibility"]]
    assert "set: nothing" in out and "The item may not be hidden" in out


def test_gallery_images_with_no_clear_answer_are_not_sent_twice(steam, create_args, capsys):
    steam.results = {"AddItemPreviewFile": 16}
    assert commands.main(create_args) == 1
    assert "not known: gallery" in capsys.readouterr().out
    steam.submits = []
    assert commands.main(create_args) == 1
    assert "check the images on its page" in capsys.readouterr().out
    assert steam.submits == [] and len(steam.calls) == 1


def test_a_refused_create_can_be_tried_again(steam, create_args, capsys):
    steam.create_result = 25
    assert commands.main(create_args) == 1
    assert "not created: the account's Steam Cloud space is full" in capsys.readouterr().out
    steam.create_result = 1
    assert commands.main(create_args) == 0


def test_a_create_with_no_answer_is_never_repeated(steam, create_args, capsys, monkeypatch):
    steam.create_result = None
    clock = itertools.count(step=100)
    monkeypatch.setattr(workshop.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(workshop.time, "sleep", lambda seconds: None)
    assert commands.main(create_args) == 1
    assert "The item may exist" in capsys.readouterr().out
    steam.create_result = 1
    assert commands.main(create_args) == 1
    assert "never heard back" in capsys.readouterr().out
    assert len(steam.calls) == 1 and steam.submits == []


def test_the_legal_agreement_is_asked_for_with_its_link(steam, create_args, capsys):
    steam.legal = True
    assert commands.main(create_args) == 0
    assert capsys.readouterr().out.count(workshop.LEGAL_URL) == 1
