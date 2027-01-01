"""The entities, and the commands they send."""

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest

from .conftest import ENTRY_ID
from .test_connection import FAN, pass_time

HEATING = "select.systemair_ventilation_heating_level"


async def call(hass, domain, service, entity_id, **data):
    """Call an action."""
    await hass.services.async_call(domain, service, {"entity_id": entity_id, **data}, blocking=True)


async def test_ids_and_states(hass, loaded):
    """The IDs, as automations and history depend on them. Those of 0.4 came first."""
    entities = er.async_entries_for_config_entry(er.async_get(hass), loaded.entry_id)
    states = {
        entity.entity_id: (
            entity.unique_id.partition(f"systemair_{ENTRY_ID}_")[2],  # empty without the prefix
            state.state if (state := hass.states.get(entity.entity_id)) else None,
        )
        for entity in entities
    }
    name = "systemair_ventilation"
    assert states == {
        f"binary_sensor.{name}_filter_alarm": ("filter_alarm", "off"),
        f"binary_sensor.{name}_alarm": ("alarm", "off"),
        f"binary_sensor.{name}_heat_recovery": ("heat_recovery", "off"),
        f"button.{name}_filter_replaced": ("filter_replaced", "unknown"),
        f"sensor.{name}_active_alarms": ("active_alarms", "None"),
        f"fan.{name}_fan": ("fan", "on"),
        f"select.{name}_heating_level": ("heating_level", "Off"),
        f"sensor.{name}_heating_target": ("208", "0.0"),
        f"sensor.{name}_supply_air_temperature": ("214", "19.0"),
        f"sensor.{name}_extract_air_temperature": ("215", "22.5"),
        f"sensor.{name}_overheat_frost_temperature": ("217", "18.8"),
        f"sensor.{name}_outdoor_air_temperature": ("218", "13.0"),
        f"sensor.{name}_supply_fan_pwm": ("109", "42"),
        f"sensor.{name}_extract_fan_pwm": ("110", "42"),
        f"sensor.{name}_supply_fan_rpm": ("111", "4380"),
        f"sensor.{name}_extract_fan_rpm": ("112", "4020"),
        f"sensor.{name}_damper_position": ("301", "0"),
        f"sensor.{name}_filter_period": ("601", "12"),
        f"sensor.{name}_filter_days_since_change": ("602", "500"),
        f"sensor.{name}_rotor_state": ("rotor_state", "Summer mode"),
        # disabled by default
        f"sensor.{name}_model": ("systemair_model", None),
        f"sensor.{name}_system_type": ("diag_501", None),
        f"sensor.{name}_firmware_version": ("systemair_firmware_version", None),
        f"sensor.{name}_bootloader_version": ("systemair_bootloader_version", None),
        f"sensor.{name}_program_state": ("systemair_program_state", None),
    }
    device = dr.async_get(hass).async_get_device_by_identifier(
        ("systemair", f"systemair_{ENTRY_ID}"), ENTRY_ID
    )
    assert (device.name, device.model, device.sw_version) == (
        "Systemair Ventilation",
        "VSR150",
        "4.5.0",
    )


async def test_first_states_are_the_units(hass, unit, entry):
    """No "unknown" or "Off" before the first poll, which automations would act on."""
    unit.registers[207] = 3
    states = {}
    hass.bus.async_listen(
        "state_changed",
        lambda event: states.setdefault(event.data["entity_id"], event.data["new_state"].state),
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert states[HEATING] == "17 °C"
    states.pop("button.systemair_ventilation_filter_replaced")  # unknown until it is pressed
    assert "unknown" not in states.values()


async def test_diagnostic_sensors(hass, unit, entry):
    """Each version number comes from its own registers."""
    registry = er.async_get(hass)
    for suffix in ("systemair_firmware_version", "systemair_bootloader_version"):
        registry.async_get_or_create(
            "sensor", "systemair", f"systemair_{ENTRY_ID}_{suffix}", suggested_object_id=suffix
        )
    unit.registers[507] = 7
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert hass.states.get("sensor.systemair_firmware_version").state == "4.5.0"
    assert hass.states.get("sensor.systemair_bootloader_version").state == "2.0.7"


async def test_optional_sensors(hass, unit, entry):
    """Sensors for a preheater, water heater, cooler and humidity sensor, if the unit has them."""
    unit.registers |= {
        502: 5,
        201: 1,
        202: 1,
        204: 11,
        205: 12,
        216: 85,
        220: 1,
        381: 47,
        383: 1,
        655: 1,
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    name = "sensor.systemair_ventilation"
    assert hass.states.get(f"{name}_cooler_output").state == "11"
    assert hass.states.get(f"{name}_heater_output").state == "12"
    assert hass.states.get(f"{name}_exhaust_preheater_temperature").state == "8.5"
    assert hass.states.get(f"{name}_relative_humidity").state == "47"


@pytest.mark.parametrize(
    ("raw", "shown"),
    [(65516, "-2.0"), (65236, "-30.0"), (0xFE6C, "unknown"), (0, "0.0"), (351, "35.1")],
)
async def test_temperatures_are_signed(hass, unit, entry, raw, shown):
    """Below zero is two's complement, and -40.4 is a missing probe."""
    unit.registers[218] = raw
    assert await hass.config_entries.async_setup(entry.entry_id)
    state = hass.states.get("sensor.systemair_ventilation_outdoor_air_temperature")
    assert state.state == shown
    assert state.attributes["state_class"] == "measurement"


@pytest.mark.parametrize(
    ("percentage", "level"), [(1, 1), (30, 1), (33, 1), (50, 2), (66, 2), (75, 3), (100, 3), (0, 0)]
)
async def test_fan_percentage(hass, unit, loaded, percentage, level):
    """Every percentage is one of three levels or off, and shows at once."""
    await call(hass, "fan", "set_percentage", FAN, percentage=percentage)
    assert unit.writes == [(101, level)]
    state = hass.states.get(FAN)
    assert state.state == ("on" if level else "off")
    assert state.attributes["percentage"] == [0, 33, 66, 100][level]


@pytest.mark.parametrize(
    ("level", "stop_allowed", "service", "data", "writes"),
    [
        (0, 1, "turn_on", {}, [(101, 1)]),
        (0, 1, "turn_on", {"percentage": 100}, [(101, 3)]),
        (2, 1, "turn_on", {}, []),
        (4, 1, "turn_on", {}, []),  # stays in auto
        (2, 1, "turn_off", {}, [(101, 0)]),
        (2, 0, "turn_off", {}, [(101, 1)]),
        (0, 0, "turn_off", {}, []),  # the lowest speed would start it
    ],
)
async def test_fan_on_off(hass, unit, entry, level, stop_allowed, service, data, writes):
    """On and off, as an action calls them."""
    unit.registers |= {101: level, 114: stop_allowed}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await call(hass, "fan", service, FAN, **data)
    assert unit.writes == writes


async def test_fan_auto(hass, unit, entry):
    """In auto the unit picks the speed, so there is none to show."""
    unit.registers[101] = 4
    assert await hass.config_entries.async_setup(entry.entry_id)
    state = hass.states.get(FAN)
    assert state.state == "on"
    assert state.attributes["percentage"] is None


async def test_quick_second_command_shows(hass, unit, loaded):
    """A second command right after the first shows too."""
    await call(hass, "fan", "set_percentage", FAN, percentage=100)
    await call(hass, "fan", "set_percentage", FAN, percentage=66)
    assert hass.states.get(FAN).attributes["percentage"] == 66


@pytest.mark.parametrize(
    ("polled", "panel", "service", "writes"),
    [
        # (level, manual stop allowed)
        ((0, 1), (2, 1), "turn_off", [(101, 0)]),
        ((0, 0), (2, 0), "turn_off", [(101, 1)]),
        ((2, 0), (2, 1), "turn_off", [(101, 0)]),
        ((2, 1), (2, 0), "turn_off", [(101, 1)]),
        ((2, 1), (0, 1), "turn_on", [(101, 1)]),
        ((2, 1), (0, 1), "toggle", [(101, 1)]),
        ((0, 1), (2, 1), "toggle", [(101, 0)]),
        ((1, 1), (4, 1), "decrease_speed", [(101, 1)]),
        ((4, 1), (1, 1), "increase_speed", [(101, 2)]),
        ((4, 1), (0, 1), "decrease_speed", [(101, 0)]),
    ],
)
async def test_panel_was_used_since_the_last_poll(
    hass, unit, entry, polled, panel, service, writes
):
    """A command goes by what the unit does now, not by the last poll."""
    unit.registers[101], unit.registers[114] = polled
    assert await hass.config_entries.async_setup(entry.entry_id)
    unit.registers[101], unit.registers[114] = panel
    await call(hass, "fan", service, FAN)
    assert unit.writes == writes


async def test_turn_on_without_an_answer_raises(hass, unit, loaded):
    """Nothing was written, but not because the fan is on."""
    unit.silent = True
    with pytest.raises(HomeAssistantError, match="does not answer"):
        await call(hass, "fan", "turn_on", FAN)


@pytest.mark.parametrize(
    ("level", "service", "written"),
    [
        (4, "increase_speed", 3),
        (4, "decrease_speed", 1),
        (2, "increase_speed", 3),
        (2, "decrease_speed", 1),
    ],
)
async def test_speed_steps(hass, unit, entry, level, service, written):
    """Auto has no speed to step from, and slower does not mean off there."""
    unit.registers[101] = level
    assert await hass.config_entries.async_setup(entry.entry_id)
    await call(hass, "fan", service, FAN)
    assert unit.writes == [(101, written)]


async def test_heating_level(hass, unit, loaded):
    """The option's level is written, and a level without an option is unknown, not off."""
    await call(hass, "select", "select_option", HEATING, option="17 °C")
    assert unit.writes == [(207, 3)]
    assert hass.states.get(HEATING).state == "17 °C"

    unit.registers[207] = 8
    await pass_time(hass, 22)
    assert hass.states.get(HEATING).state == "unknown"


async def test_heating_target(hass, unit, entry):
    """Tenths of a degree, from the unit and not from the level's name. Probes do not matter."""
    unit.registers |= {207: 3, 208: 175, 219: 0b11111}
    assert await hass.config_entries.async_setup(entry.entry_id)
    state = hass.states.get("sensor.systemair_ventilation_heating_target")
    assert state.state == "17.5"
    assert hass.states.get(HEATING).state == "17 °C"


async def test_faulty_probe(hass, unit, loaded):
    """A reading the unit itself does not trust stays out of the statistics."""
    unit.registers[219] = 0b10000  # sensor 5
    await pass_time(hass, 11)
    name = "sensor.systemair_ventilation"
    assert hass.states.get(f"{name}_outdoor_air_temperature").state == "unknown"
    assert hass.states.get(f"{name}_supply_air_temperature").state == "19.0"


async def test_humidity_not_valid_yet(hass, unit, entry):
    """A humidity sensor that is not ready at the start needs no reload."""
    unit.registers |= {502: 5, 381: 47, 383: 0, 655: 1}
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert hass.states.get("sensor.systemair_ventilation_relative_humidity").state == "unknown"
    unit.registers[383] = 1
    await pass_time(hass, 11)
    assert hass.states.get("sensor.systemair_ventilation_relative_humidity").state == "47"


@pytest.mark.parametrize("fault", ["refuse_writes", "confirm_wrongly", "silent"])
async def test_failed_command_raises(hass, unit, loaded, fault):
    """The user sees that nothing changed."""
    setattr(unit, fault, True)
    with pytest.raises(HomeAssistantError, match="ventilation unit"):
        await call(hass, "fan", "set_percentage", FAN, percentage=100)
    assert hass.states.get(FAN).attributes["percentage"] == 33


@pytest.mark.parametrize(
    ("alarms", "filter_alarm", "alarm"),
    [
        (0, "off", "off"),
        (1, "on", "off"),
        (0b1000, "off", "on"),
        (0b100001, "on", "on"),
        (0x8000, "off", "on"),
    ],
)
async def test_alarms(hass, unit, loaded, alarms, filter_alarm, alarm):
    """A filter that is due and a fault are told apart."""
    unit.registers[801] = alarms
    await pass_time(hass, 11)
    assert hass.states.get("binary_sensor.systemair_ventilation_filter_alarm").state == filter_alarm
    assert hass.states.get("binary_sensor.systemair_ventilation_alarm").state == alarm


async def test_unit_without_alarms(hass, unit, entry):
    """Unknown is not "no alarm", and the rest works."""
    unit.refuse_read = 801
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert hass.states.get("binary_sensor.systemair_ventilation_filter_alarm").state == "unknown"
    assert hass.states.get("binary_sensor.systemair_ventilation_alarm").state == "unknown"
    assert hass.states.get("sensor.systemair_ventilation_active_alarms").state == "unknown"
    assert hass.states.get(FAN).state == "on"


async def test_alarms_refused_for_a_while(hass, unit, loaded):
    """An alarm that was on does not stay on, nor go off, without the unit saying so."""
    alarms = [f"binary_sensor.systemair_ventilation_{name}" for name in ("filter_alarm", "alarm")]
    unit.registers[801] = 0b1001
    for i, (refused, state) in enumerate([(None, "on"), (801, "unknown"), (None, "on")], 1):
        unit.refuse_read = refused
        await pass_time(hass, 11 * i)
        assert [hass.states.get(alarm).state for alarm in alarms] == [state, state]


@pytest.mark.parametrize(
    ("block", "refusal"),
    [
        (201, bytes([0x83, 2])),  # every unit has it
        (801, bytes([0x83, 4])),  # the unit failed
        (801, bytes([0x83, 11])),  # the gateway got no answer
        (801, bytes([0x84, 2])),  # the answer to something else
    ],
)
async def test_other_refusals_fail_the_poll(hass, unit, loaded, block, refusal):
    """Only a register the unit does not have is skipped."""
    unit.refuse_read, unit.refusal = block, refusal
    await pass_time(hass, 11)
    assert hass.states.get(FAN).state == "unavailable"


async def test_filter_replaced(hass, unit, loaded):
    """The button sets the days to 0, and only them."""
    await call(hass, "button", "press", "button.systemair_ventilation_filter_replaced")
    assert unit.writes == [(602, 0)]
    state = hass.states.get("sensor.systemair_ventilation_filter_days_since_change")
    assert state.state == "0"


@pytest.mark.parametrize(
    ("alarms", "probes", "names"),
    [
        (0, 0, "None"),
        (1, 0, "Filter"),
        (0b11010, 0, "Fan, Rotor, Frost protection"),
        (1 << 6, 0, "Temperature sensor"),
        (1 << 6, 0b10001, "Temperature sensor (supply, outdoor)"),
        (1, 0b1, "Filter"),  # a fault without its alarm
        (1 << 15, 0, "Unknown (15)"),
    ],
)
async def test_active_alarms(hass, unit, loaded, alarms, probes, names):
    """Each alarm has a name, one the manual does not know too."""
    unit.registers |= {801: alarms, 219: probes}
    await pass_time(hass, 11)
    assert hass.states.get("sensor.systemair_ventilation_active_alarms").state == names


async def test_all_alarms_fit_in_a_state(hass, unit, loaded):
    """Home Assistant refuses more than 255 characters."""
    unit.registers |= {801: 0xFFFF, 219: 0b11111}
    await pass_time(hass, 11)
    state = hass.states.get("sensor.systemair_ventilation_active_alarms").state
    assert state.startswith("Filter, Fan, ")
    assert len(state) == 255


async def test_heat_recovery(hass, unit, loaded):
    """On while the rotor is driven."""
    unit.registers[352] = 1
    await pass_time(hass, 11)
    assert hass.states.get("binary_sensor.systemair_ventilation_heat_recovery").state == "on"


async def test_no_rotor(hass, unit, entry):
    """A VTC has a plate heat exchanger."""
    unit.registers[501] = 20
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert hass.states.get("binary_sensor.systemair_ventilation_heat_recovery") is None


@pytest.mark.parametrize("heater", [1, 2, 3])
async def test_heating_levels_with_a_heater(hass, unit, entry, heater):
    """A unit with a heater has other temperatures for its levels, and more of them."""
    unit.registers |= {201: heater, 207: 1}
    assert await hass.config_entries.async_setup(entry.entry_id)
    state = hass.states.get(HEATING)
    assert state.state == "12 °C"
    assert state.attributes["options"] == ["Off", *(f"{t} °C" for t in range(12, 23))]
    await call(hass, "select", "select_option", HEATING, option="22 °C")
    await call(hass, "select", "select_option", HEATING, option="17 °C")
    assert unit.writes == [(207, 11), (207, 6)]


@pytest.mark.parametrize(("before", "now", "level"), [(0, 2, 6), (2, 0, 3)])
async def test_heater_changed_since_the_last_poll(hass, unit, entry, before, now, level):
    """17 °C is another level with a heater than without."""
    unit.registers[201] = before
    assert await hass.config_entries.async_setup(entry.entry_id)
    unit.registers[201] = now
    await call(hass, "select", "select_option", HEATING, option="17 °C")
    assert unit.writes == [(207, level)]


async def test_heating_level_gone_since_the_last_poll(hass, unit, entry):
    """Nothing is written for a temperature the unit no longer has."""
    unit.registers[201] = 2
    assert await hass.config_entries.async_setup(entry.entry_id)
    unit.registers[201] = 0
    with pytest.raises(HomeAssistantError, match="no heating level 22 °C"):
        await call(hass, "select", "select_option", HEATING, option="22 °C")
    assert unit.writes == []


async def test_heating_levels_without_a_heater(hass, loaded):
    """The texts automations use since version 0.4."""
    options = hass.states.get(HEATING).attributes["options"]
    assert options == ["Off", "15 °C", "16 °C", "17 °C", "18 °C", "19 °C"]


@pytest.mark.parametrize(
    ("firmware", "more"), [(4, []), (5, [(381, 4), (651, 6)])], ids=["4.x", "5.x"]
)
async def test_requests_by_firmware(hass, unit, entry, firmware, more):
    """Firmware 4.x is not asked for the blocks it has nothing of, and nothing is asked twice."""
    unit.registers[502] = firmware
    assert await hass.config_entries.async_setup(entry.entry_id)
    blocks = [(101, 14), (201, 20), (301, 2), (351, 2), (501, 8), (601, 2), (801, 1)]
    assert sorted(unit.reads) == sorted(blocks + more)

    unit.reads.clear()
    await pass_time(hass, 11)
    assert sorted(unit.reads) == sorted(blocks + more)


async def test_humidity_after_a_firmware_change(hass, unit, entry):
    """The register is no longer read, so the last reading must not stay."""
    unit.registers |= {502: 5, 381: 47, 383: 1, 655: 1}
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert hass.states.get("sensor.systemair_ventilation_relative_humidity").state == "47"
    unit.registers[502] = 4
    await pass_time(hass, 11)
    assert hass.states.get("sensor.systemair_ventilation_relative_humidity").state == "unknown"
