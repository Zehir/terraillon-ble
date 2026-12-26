from datetime import datetime, timedelta, timezone

import pytest
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.components.recorder.statistics import (
    async_list_statistic_ids,
    statistics_during_period,
)
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.recorder import get_instance
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
)

from custom_components.terraillon_ble.const import COLORS, DOMAIN, EVENT_MEASUREMENT
from custom_components.terraillon_ble.history import WeighingHistory
from custom_components.terraillon_ble.scale import Measurement

ADDRESS = "AA:BB:CC:DD:EE:FF"
T0 = datetime(2026, 1, 1, 8, 10, tzinfo=timezone.utc)
ALICE = {"id": "a1", "name": "Alice", "color": "#338ced", "approximate_weight": 60.0}
BOB = {"id": "b1", "name": "Bob", "approximate_weight": 80.0}


async def add_scale(hass, title="Scale", address=ADDRESS):
    entry = MockConfigEntry(
        domain=DOMAIN, title=title, unique_id=address, data={"address": address}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def setup(hass, people=(ALICE, BOB)):
    entry = await add_scale(hass)
    hass.data[DOMAIN].persons = list(people)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def weigh(entry, *weights, day=0):
    entry.runtime_data._publish(
        [
            Measurement(w, T0 + timedelta(days=day + i), f"raw-{day + i}-{w}")
            for i, w in enumerate(weights)
        ]
    )
    return entry.runtime_data.history


def owners(history):
    return [(w.weight, history.people.get(w.person_id)) for w in history.weighings]


async def stats(hass, person_id):
    await hass.async_block_till_done()
    instance = get_instance(hass)
    await instance.async_block_till_done()
    sid = f"{DOMAIN}:weight_{person_id}"
    rows = await instance.async_add_executor_job(
        statistics_during_period, hass, T0 - timedelta(days=9), None, {sid}, "hour", None, {"mean"}
    )
    return [round(r["mean"], 1) for r in rows.get(sid, [])]


def entity(hass, platform, suffix):
    eid = er.async_get(hass).async_get_entity_id(platform, DOMAIN, suffix)
    return hass.states.get(eid) if eid else None


async def option(hass, entry, *steps):
    """Go through the options: menu choice, then one input per form."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": steps[0]}
    )
    for data in steps[1:]:
        result = await hass.config_entries.options.async_configure(result["flow_id"], data)
    await hass.async_block_till_done()
    return result


async def test_assigned_when_a_single_person_matches(hass):
    entry = await setup(hass)
    events = async_capture_events(hass, EVENT_MEASUREMENT)
    # Follows a slow drift, far beyond the tolerance from the first weight.
    history = weigh(entry, 61, 63.5, 66, 80.5, 73)
    await hass.async_block_till_done()
    assert owners(history) == [
        (61, "Alice"), (63.5, "Alice"), (66, "Alice"), (80.5, "Bob"), (73, None),
    ]
    assert [e.data["person"] for e in events] == ["Alice", "Alice", "Alice", "Bob", None]
    assert events[-1].data["weighing_id"] == history.latest.id
    assert events[-1].data["latest"]
    assert entity(hass, "sensor", "person_a1_weight").state == "66"
    assert entity(hass, "sensor", "unassigned").state == "1"
    assert entity(hass, "select", "last_person").state == "unknown"
    assert await stats(hass, "a1") == [61, 63.5, 66]


async def test_doubt_between_two_people(hass):
    entry = await setup(hass, [ALICE, {**BOB, "approximate_weight": 63.0}])
    assert owners(weigh(entry, 61.5)) == [(61.5, None)]


async def test_doubt_when_someone_has_no_known_weight(hass):
    entry = await setup(hass, [ALICE, {"id": "b1", "name": "Bob"}])
    history = weigh(entry, 60)
    assert owners(history) == [(60, None)]
    history.async_assign([history.latest.id], "b1")
    assert owners(weigh(entry, 59.9, day=1))[-1] == (59.9, None)


async def test_select_assigns_the_latest_weighing(hass):
    entry = await setup(hass)
    history = weigh(entry, 80, 77.5)
    await hass.async_block_till_done()
    select = entity(hass, "select", "last_person")
    assert select.state == "Bob"
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select.entity_id, "option": "Alice"}, blocking=True
    )
    assert owners(history) == [(80, "Bob"), (77.5, "Alice")]
    assert await stats(hass, "b1") == [80]
    assert await stats(hass, "a1") == [77.5]


async def test_delete_through_the_options(hass):
    entry = await setup(hass)
    history = weigh(entry, 60, 62)
    wrong = history.latest.id
    await hass.async_block_till_done()
    assert await stats(hass, "a1") == [60, 62]
    result = await option(
        hass, entry, "weighings", {"show": "a1"}, {"weighings": [wrong], "action": "delete"}
    )
    assert result["type"] is FlowResultType.MENU
    assert owners(history) == [(60, "Alice")]
    assert entity(hass, "sensor", "person_a1_weight").state == "60"
    assert await stats(hass, "a1") == [60]
    # The scale sends it again: it stays deleted.
    assert owners(weigh(entry, 60, 62)) == [(60, "Alice")]


async def test_assign_through_the_options(hass):
    entry = await setup(hass)
    history = weigh(entry, 70, 71)
    result = await option(
        hass, entry, "weighings", {"show": "unassigned"}, {"weighings": [], "action": "b1"}
    )
    assert result["errors"] == {"weighings": "none_selected"}
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"weighings": [w.id for w in history.weighings], "action": "b1"}
    )
    assert owners(history) == [(70, "Bob"), (71, "Bob")]


async def test_people_through_the_options(hass):
    entry = await setup(hass, [])
    history = weigh(entry, 60)
    assert entity(hass, "sensor", "unassigned") is None

    await option(hass, entry, "add_person", {"name": " Alice ", "approximate_weight": 60})
    result = await option(hass, entry, "add_person", {"name": "alice"})
    assert result["errors"] == {"name": "name_exists"}
    pid = history.person_id("Alice")
    assert owners(weigh(entry, 60.5, day=1)) == [(60, None), (60.5, "Alice")]
    assert await stats(hass, pid) == [60.5]

    await option(hass, entry, "edit_person", {"person": pid}, {"name": "Alicia"})
    assert entity(hass, "sensor", f"person_{pid}_weight").name == "Weighings Weight Alicia"
    assert owners(entry.runtime_data.history)[-1] == (60.5, "Alicia")

    await option(hass, entry, "remove_person", {"person": pid, "delete_weighings": False})
    assert history.people == {}
    assert owners(history) == [(60, None), (60.5, None)]
    assert entity(hass, "sensor", f"person_{pid}_weight") is None
    assert entity(hass, "select", "last_person") is None
    assert await stats(hass, pid) == []


async def test_tolerance(hass):
    entry = await setup(hass)
    await option(hass, entry, "settings", {"tolerance": 0.5})
    assert owners(weigh(entry, 61)) == [(61, None)]


async def test_actions(hass):
    entry = await setup(hass)
    history = weigh(entry, 60, 70)
    first, second = (w.id for w in history.weighings)

    async def call(action, **data):
        return await hass.services.async_call(
            DOMAIN, action, data, blocking=True, return_response=action == "get_weighings"
        )

    found = await call("get_weighings", unassigned=True)
    assert [w["weighing_id"] for w in found["weighings"]] == [second]
    await call("assign_weighing", weighing_id=second, person="bob")
    found = await call("get_weighings", person="Bob")
    assert [(w["weight"], w["person"]) for w in found["weighings"]] == [(70, "Bob")]
    await call("delete_weighing", weighing_id=[first])
    assert owners(history) == [(70, "Bob")]
    with pytest.raises(ServiceValidationError):
        await call("delete_weighing", weighing_id=first)
    with pytest.raises(ServiceValidationError):
        await call("assign_weighing", weighing_id=second, person="Carol")


async def test_storage(hass, hass_storage):
    entry = await setup(hass)
    history = weigh(entry, 60, 70)
    history.async_delete([history.latest.id])
    await history._store.async_save(history._data())
    key = DOMAIN
    assert key in hass_storage

    # As after a restart.
    restarted = WeighingHistory(hass)
    await restarted.async_load()
    hass.data[DOMAIN] = restarted
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert owners(entry.runtime_data.history) == [(60, "Alice")]
    assert owners(weigh(entry, 60, 70)) == [(60, "Alice")]
    assert entity(hass, "sensor", "person_a1_weight").state == "60"

    # Nothing is lost without any scale, nor after a restart in that state.
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert entity(hass, "sensor", "person_a1_weight") is None
    restarted = WeighingHistory(hass)
    await restarted.async_load()
    hass.data[DOMAIN] = restarted
    await add_scale(hass)
    assert owners(restarted) == [(60, "Alice")]
    assert entity(hass, "sensor", "person_a1_weight").state == "60"
    assert await stats(hass, "a1") == [60]


async def test_pairing_does_not_reload(hass):
    entry = await setup(hass)
    scale = entry.runtime_data
    hass.config_entries.async_update_entry(entry, data={**entry.data, "password": 1})
    await hass.async_block_till_done()
    assert entry.runtime_data is scale


async def test_card_data(hass, hass_ws_client):
    entry = await setup(hass, [ALICE])
    history = weigh(entry, 60, 70)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/subscribe"})
    assert (await client.receive_json())["success"]
    scale = (await client.receive_json())["event"]
    assert scale["people"] == [
        {**ALICE, "points": [[int(T0.timestamp()), 60, history.weighings[0].id, 0]]}
    ]
    assert [point[1] for point in scale["unassigned"]] == [70]
    assert scale["scales"] == ["Scale"]

    history.async_assign([history.latest.id], "a1")
    scale = (await client.receive_json())["event"]
    assert scale["unassigned"] == []
    assert [point[1] for point in scale["people"][0]["points"]] == [60, 70]

    await option(hass, entry, "add_person", {"name": "Bob"})
    scale = (await client.receive_json())["event"]
    assert [p["name"] for p in scale["people"]] == ["Alice", "Bob"]


async def test_page(hass, hass_client):
    entry = await setup(hass)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 2
    assert {d.configuration_url for d in devices} == {"homeassistant://terraillon-ble"}
    panel = hass.data["frontend_panels"]["terraillon-ble"]
    assert panel.sidebar_title is None
    assert not panel.require_admin
    client = await hass_client()
    response = await client.get(panel.config["_panel_custom"]["module_url"])
    assert response.status == 200
    assert "terraillon-ble-panel" in await response.text()


async def test_settings_from_the_page(hass, hass_ws_client):
    entry = await setup(hass, [])
    history = weigh(entry, 60)
    client = await hass_ws_client(hass)

    async def call(command, **data):
        await client.send_json_auto_id(
            {"type": f"{DOMAIN}/{command}", **data}
        )
        answer = await client.receive_json()
        await hass.async_block_till_done()
        return "ok" if answer["success"] else answer["error"]["code"]

    assert await call("save_person", name=" Alice ", approximate_weight=60) == "ok"
    pid = history.person_id("Alice")
    assert entity(hass, "sensor", f"person_{pid}_weight") is not None
    assert await call("save_person", name="ALICE") == "name_exists"
    assert await call("save_person", name=" ") == "name_required"
    assert await call("save_person", name="Bob", approximate_weight=0) == "invalid_format"
    assert await call("save_person", name="Bob", person_id="nope") == "not_found"

    assert await call("save_person", name="Alicia", person_id=pid, approximate_weight=None) == "ok"
    assert history.persons == [{"id": pid, "name": "Alicia", "color": "#338ced"}]
    assert await call("save_settings", tolerance=1.5, show_person_weight=False) == "ok"
    assert history.tolerance == 1.5
    assert history.show_person_weight is False
    assert history.people == {pid: "Alicia"}
    assert await call("save_settings", tolerance=0, show_person_weight=True) == "invalid_format"

    history.async_assign([history.latest.id], pid)
    assert await call("remove_person", person_id=pid, delete_weighings=True) == "ok"
    assert history.people == {}
    assert history.weighings == []


async def test_settings_are_for_administrators(hass, hass_ws_client, hass_read_only_access_token):
    entry = await setup(hass)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    for command, data in (
        ("save_person", {"name": "Carol"}),
        ("remove_person", {"person_id": "a1", "delete_weighings": True}),
        ("save_settings", {"tolerance": 1, "show_person_weight": False}),
    ):
        await client.send_json_auto_id(
            {"type": f"{DOMAIN}/{command}", **data}
        )
        assert (await client.receive_json())["error"]["code"] == "unauthorized"
    assert len(entry.runtime_data.history.persons) == 2


async def test_people_are_shared_by_the_scales(hass, hass_ws_client):
    first = await setup(hass)
    second = await add_scale(hass, "Guest scale", "11:22:33:44:55:66")
    history = weigh(first, 61)
    assert second.runtime_data.history is history
    # Recognized from the other scale, even with an identical frame.
    weigh(second, 61, 63.5)
    await hass.async_block_till_done()
    assert owners(history) == [(61, "Alice"), (61, "Alice"), (63.5, "Alice")]
    assert [history.scale_name(w) for w in history.weighings] == [
        "Scale", "Guest scale", "Guest scale",
    ]
    assert entity(hass, "sensor", "person_a1_weight").state == "63.5"
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/subscribe"})
    await client.receive_json()
    assert (await client.receive_json())["event"]["scales"] == ["Scale", "Guest scale"]


@pytest.mark.parametrize("how", ["remove", "disable"])
async def test_common_entities_move_to_another_scale(hass, how):
    first = await setup(hass)
    second = await add_scale(hass, "Guest scale", "11:22:33:44:55:66")
    history = weigh(first, 61)
    before = entity(hass, "sensor", "person_a1_weight").entity_id
    assert er.async_get(hass).async_get(before).config_entry_id == first.entry_id
    if how == "remove":
        await hass.config_entries.async_remove(first.entry_id)
    else:
        await hass.config_entries.async_set_disabled_by(
            first.entry_id, ConfigEntryDisabler.USER
        )
    await hass.async_block_till_done()
    after = entity(hass, "sensor", "person_a1_weight")
    assert (after.entity_id, after.state) == (before, "61")
    assert er.async_get(hass).async_get(before).config_entry_id == second.entry_id
    assert owners(history) == [(61, "Alice")]
    if how == "disable":  # comes back without taking them again
        await hass.config_entries.async_set_disabled_by(first.entry_id, None)
        await hass.async_block_till_done()
        assert er.async_get(hass).async_get(before).config_entry_id == second.entry_id
        assert hass.states.get(before).state == "61"


async def test_statistics_follow_the_name(hass):
    history = weigh(await setup(hass), 61)
    history.async_save_person("a1", "Alicia", None)
    assert await stats(hass, "a1") == [61]
    (statistic,) = await async_list_statistic_ids(hass, {f"{DOMAIN}:weight_a1"})
    assert statistic["name"] == "Alicia (Terraillon BLE)"


@pytest.mark.parametrize(("language", "name"), [("en", "Weight"), ("fr", "Poids")])
async def test_entity_ids_are_in_english(hass, language, name):
    hass.config.language = language
    entry = await setup(hass, [ALICE, {"id": "c1", "name": "Chloé B."}])
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert {e.entity_id for e in entities} == {
        "sensor.scale_weight",
        "sensor.scale_last_weighing",
        "sensor.weighings_weight_alice",
        "sensor.weighings_weight_chloe_b",
        "sensor.weighings_to_assign",
        "select.weighings_last_weighing_by",
    }
    # Names are still translated.
    assert hass.states.get("sensor.weighings_weight_alice").name.endswith(f"{name} Alice")


async def test_colors(hass):
    history = (await setup(hass, [])).runtime_data.history
    for name in ("Alice", "Bob", "Carol"):
        history.async_save_person(None, name, None)
    alice, bob, _ = history.people

    def colors():
        return [p["color"] for p in history.persons]

    assert colors() == list(COLORS[:3])
    history.async_save_person(bob, "Bob", None, "#123456")
    history.async_save_person(bob, "Bobby", 80)
    assert colors() == [COLORS[0], "#123456", COLORS[2]]
    # The others keep theirs, and the one left is given again.
    history.async_remove_person(alice, True)
    history.async_save_person(None, "Dave", None)
    assert colors() == ["#123456", COLORS[2], COLORS[0]]

    # People stored without a color get one.
    for person in history.persons:
        del person["color"]
    await history._store.async_save(history._data())
    restarted = WeighingHistory(hass)
    await restarted.async_load()
    assert [p["color"] for p in restarted.persons] == list(COLORS[:3])
