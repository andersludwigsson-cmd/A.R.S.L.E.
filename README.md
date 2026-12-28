# A.R.S.L.E.

**Automatic Renault Scheduling & Learning Engine** for Home Assistant.

It has your Renault charged to the level you want just before you leave. It works out when charging must begin, starts it at that time, and learns how fast your car really charges. If you want, it sets the time in the car's own program, so that the car starts and stops by itself.

> **Early test version.** It has been tested with a real Home Assistant and a simulated car. On a real car, the start command and setting the program have worked. A whole night where the car follows the time that was set has not been confirmed yet. Keep an eye on the first nights.

## What you need

- Home Assistant 2026.9 or later. Tested with 2026.12.3.
- A My Renault account that shows your car. The guide helps you connect it through the official [Renault integration](https://www.home-assistant.io/integrations/renault/).
- A car that has a **Start charge** button in that integration.
- A charging program that is turned on in My Renault. Without one, the car charges as soon as it is plugged in, and nothing can delay it. The program also works as a reserve, so set it to a time after your departure.

## How to install

You do this once, in about ten minutes. Home Assistant 2026.11 or later has Marketplace built in. In 2026.10 or earlier, install [HACS](https://hacs.xyz) first; the buttons work there too.

**1. Download it.** Press the button, choose your Home Assistant, and press **Download**. Marketplace may ask you to sign in to GitHub first. Restart Home Assistant when it asks.

[![Open A.R.S.L.E. in Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=andersludwigsson-cmd&repository=A.R.S.L.E.&category=integration)

**2. Start the guide.** It takes you through everything, including the sign-in to Renault if you have not done that yet.

[![Add A.R.S.L.E.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=arsle)

**3. Run the vehicle test.** The guide ends by telling you how. Nothing is sent to the car before that.

If the buttons do not work: go to **Settings > Marketplace**, open **Custom repositories**, and add `https://github.com/andersludwigsson-cmd/A.R.S.L.E.` as an **Integration**. Then go to **Settings > Devices & services > Add integration** and choose **A.R.S.L.E.**

## New versions

Home Assistant shows new versions under **Settings**. If **Notifications to the phone** is on, your phone also tells you what is new and asks whether to install it. Nothing is installed unless you press **Install**. Afterwards it asks before restarting Home Assistant. The buttons work when the phone can reach your Home Assistant.

## Set up

Nothing is filled in for you except the currency, which is taken from Home Assistant.

| Setting | What it is |
| --- | --- |
| Car | Your car in the Renault integration |
| Battery size when new | Usable kWh, from the data sheet |
| Battery health | SOH in percent |
| Charging power | What the car draws from the wall at home |
| Charging losses | Often between 10 and 20 % |
| Target level and departure | At least this much, at this time. Weekends can have a time of their own |
| Electricity price | Optional. Leave it empty to see energy only |
| Weather source | Optional. For slower charging in the cold |

You can change everything later under **Configure**. Before a long trip, turn on **100 % for the next departure**. It switches itself off after that departure. The margin before departure and the cold correction are there too.

## Run the vehicle test first

Automatic charging sends nothing until the vehicle test has passed.

1. Plug in the car at 95 % or below, at a time when no program is active in the car.
2. Press **Run vehicle test**. This starts charging.
3. Wait for the car itself to report that it is charging, usually within 30 minutes.

When it has, automatic charging turns on.

## Let the car start and stop by itself

This is off from the beginning, because **it overwrites the charging program in My Renault**. Write down your own times first if you want them back. Turn on **Let the car start and stop by itself** to use it. Automatic charging must be on.

- When the car is plugged in and needs charging, the time for the coming departure is written into the car's program. The car then starts and stops by itself, even if Home Assistant or the internet is down.
- **Time set in the car** shows the time once it has been read back from Renault.
- The car gets the same time for every day, in whole quarters of an hour, so the level can differ a few percent from the target. The time is set again before the next departure.
- When nothing is needed, the program rests at 12:00 for 15 minutes.
- If the time cannot be set, or the car does not begin, the start command is used instead. Charging is then stopped at the target by turning the program on again, and you are notified if that fails.
- It is not used for cars with more than one program.
- When you turn it off, the last time stays in the car. Set your own program in My Renault again.

## Good to know

- **Otherwise the target sets the start, not a stop.** The car keeps charging until it is unplugged or full.
- The start command can turn off the charging program in the car. Without the setting above, turn it on again in My Renault, or the car charges as soon as it is plugged in.
- Unless you turn on the setting above, programs are read, never changed.
- It tries at most four times per departure, 20 minutes apart, and notifies you if the car never confirms.
- There is no location check. Turn automatic charging off when you charge away from home. **Charging away from home** only leaves that charging out of the cost.
- Energy and cost are estimates from the battery level, not meter readings.
- **Test mode** shows what would happen without sending anything.

## Notifications

Turn on **Notifications to the phone** to be told when charging fails, and to get a short report at departure. For a reminder in the evening when the cable is not plugged in, set a time under **Configure**. Notifications go to the phones of Home Assistant administrators, through the Home Assistant app, in English or Swedish. **With attitude** makes them less polite.

An optional dashboard is in [`dashboard/arsle.yaml`](dashboard/arsle.yaml).

## Report a problem

Open an issue and attach the file from **Download diagnostics** on the integration page. It leaves out your account, vehicle number and position, but it does include your settings, such as departure time and electricity price.

## Development

```
pip install homeassistant==2026.12.3 pytest-homeassistant-custom-component renault-api
python tests/run.py tests
```

The logic is in `custom_components/arsle/core` and does not depend on Home Assistant. The tests use an invented car.

Not affiliated with Renault. MIT licence.
