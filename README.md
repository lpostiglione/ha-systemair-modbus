# Systemair Modbus for Home Assistant

A custom integration for **Systemair residential ventilation units** with the PCU-EC control board (VSR, VTR, VTC and VR series, the ones with a CD3 or CD4 panel). It reads and controls the unit over Modbus TCP, on your own network.

This is a community project and is not affiliated with Systemair.

## Which Systemair integration to use

- **This one** is for the older units with the register map in [docs/modbus_registers.md](docs/modbus_registers.md), over Modbus TCP.
- [Howard0000/home-assistant-systemair-modbus](https://github.com/Howard0000/home-assistant-systemair-modbus) has the same name. It supports the newer SAVE units too, also over Modbus RTU and SAVE Connect.
- [sirkro/hass-systemair-hvac](https://github.com/sirkro/hass-systemair-hvac) works through Systemair's cloud. It uses the same domain (`systemair`) as this one, so the two cannot be installed side by side.

Only one of them should talk to a unit.

## What you get

- A fan with three speeds: 33 % is low, 66 % normal and 100 % high. Setting it **writes** the fan level to the unit. In auto, where the unit picks the speed itself, the fan is on without a percentage
- A select **Heating level**, which **writes** the temperature level to the unit. 15 to 19 °C, or 12 to 22 °C on a unit with a heater. A level that only the panel can set shows as unknown
- Temperatures of supply, extract and outdoor air and of the overheat/frost protection
- **Heat recovery:** running while the unit drives the rotor, for a moment also to clean it (not on VTC units, which have none). A rotor that is stuck is an alarm
- Output (%) and speed (rpm) of both fans, the damper position and the state of the rotor
- The filter period, and the days since the filter was changed
- Two alarms: **Filter alarm**, and **Alarm** for everything else the unit reports (fan, rotor, frost protection, temperature sensors, emergency thermostat and so on). The sensor **Active alarms** names them
- A button **Filter replaced**, which **writes** 0 to the days since the filter was changed. There is no undo
- Only if the unit has the part: exhaust/preheater temperature, relative humidity, heater output, cooler output
- Model, firmware version, bootloader version and program state as diagnostic sensors, disabled by default
- A diagnostics download on the integration's page, without the unit's address

Good to know:

- **Turning off:** if the unit does not allow a manual stop, turning the fan off sets it to low.
- **Power cut:** the unit keeps the fan and heating level only when they are stored in its permanent memory. This integration does not do that, because automations would wear the memory out. After a power cut the unit returns to the levels stored last.
- **Heating level names:** the temperatures in the names are fixed. They were compared with a VSR150 without a heater; those for units with one come from tests of another project. **Heating target** shows the unit's own set point.

The integration polls every 10 seconds (you can change that) over one connection, which it keeps open. When the unit does not answer, the entities go unavailable and come back by themselves.

## Tested hardware

| Unit | Firmware | Tried |
|---|---|---|
| VSR150 | 4.5.0 | Version 0.4: sensors and fan control. Later versions: only against a simulated unit so far |

Please [open an issue](https://github.com/lpostiglione/ha-systemair-modbus/issues) with your model and firmware if it does or does not work for you.

<!-- ha-marketplace:exclude-start -->
## Install

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=lpostiglione&repository=ha-systemair-modbus&category=integration)

Needs Home Assistant 2026.12 or newer.

1. Open the Marketplace, choose **Custom repositories** and add `https://github.com/lpostiglione/ha-systemair-modbus` as an **Integration**.
2. Download it and restart Home Assistant.

To install by hand, copy `custom_components/systemair` into your `config/custom_components` folder and restart.
<!-- ha-marketplace:exclude-end -->

## Set up

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=systemair)

Go to **Settings > Devices & services > Add integration** and pick **Systemair Modbus**.

- **Host:** IP address or host name of the unit's Modbus TCP interface or gateway. Give it a fixed address in your router.
- **Port:** usually 502.
- **Unit ID:** the Modbus address of the unit, usually 1. 0 is not one: any unit may answer to it.
- **Scan interval:** how often the unit is read, 5 to 3600 seconds. You can change it later under **Configure**.

**New address:** choose **Reconfigure** in the menu of the integration's entry. The entities keep their IDs, names and history.

To remove the integration, delete its entry there.

## When the unit is unavailable

- The integration tries again by itself: with every poll while it runs, and after a failed start at growing intervals of up to 10 minutes.
- The unit seems to serve one Modbus connection at a time. Close other programs that are connected to it.
- The diagnostics download (in the menu of the entry) names the last error and the time of the last good poll. Please attach it to an issue.

## Coming from version 0.4

Entities, their IDs and their history stay. What changes:

- Entities go unavailable while the unit does not answer. Before, they kept showing old values. An automation that triggers on any change of state can now see `unavailable`.
- A change the unit refuses raises an error, which stops an automation at that step. Before, it was ignored.
- Temperatures below 0 °C are right. Before, −2 °C showed as 6551.6 °C.
- Temperatures, fan speeds and outputs have long-term statistics.

## Development

```sh
pip install pytest-homeassistant
pip install "$(jq -r '.requirements[]' custom_components/systemair/manifest.json)" \
  -c "$(python -c 'import homeassistant; print(homeassistant.__path__[0])')/package_constraints.txt"
pytest
```

The constraints file picks the pymodbus version that Home Assistant itself uses. Test with that one: versions differ in how they reconnect.

## License

Licensed under [Apache 2.0](LICENSE). [docs/modbus_registers.md](docs/modbus_registers.md) is taken from Systemair's manual D24810; the license does not cover its content.
