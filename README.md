# Cuidasa for Home Assistant

[![Open in the Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=cuidasa&repository=ha-cuidasa&category=integration)

[Cuidasa](https://cuidasa.app) is an app that keeps the history of your home room by room. You report a problem with a
photo, get the likely cause and who to call, and follow a maintenance plan for the things in your home. This
integration, made by Cuidasa, connects one Home Assistant to one home in your Cuidasa account. It sends your rooms
and home items, so you do not type them, and the alerts of the leak, smoke and gas sensors you choose.

Step by step with screenshots: [English](https://cuidasa.com/en/help/home-assistant/) ·
[Português (Portugal)](https://cuidasa.com/pt/ajuda/home-assistant/) ·
[Português (Brasil)](https://cuidasa.com/br/ajuda/home-assistant/).

## Requirements

- **A Cuidasa account** with a confirmed email. Create it at [cuidasa.app](https://cuidasa.app); it cannot be created
  from Home Assistant.
- **A connection key** for one home, created in the Cuidasa app (see [Set up](#set-up)).
- **Home Assistant 2026.10.4 or later**, for every install method. The Marketplace (Settings › Marketplace) is built
  in from 2026.11; HACS is only for versions before that.
- The integration is in English, Portuguese (Portugal) and Portuguese (Brazil).

## Cost

The integration is free, and so are connecting and syncing; it never charges anything. The Cuidasa account is free
too. Some results in the Cuidasa app are paid: a problem opened by a sensor follows the same rules as one you open
yourself, and the app shows the price before you pay for anything.

## Install

**Marketplace (Home Assistant 2026.11 or later).** Click the button at the top, or go to Settings › Marketplace ›
**Add from link** and paste `https://github.com/cuidasa/ha-cuidasa`. The Marketplace asks you to connect a GitHub
account (a free one is enough) the first time you add a repository from a link. Open **Cuidasa** in the Marketplace,
select **Install** and restart Home Assistant.

**HACS (only before Home Assistant 2026.11).** HACS › ⋮ › Custom repositories, add `https://github.com/cuidasa/ha-cuidasa` with the
category **Integration**, download **Cuidasa** and restart.

**Manual.** Copy `custom_components/cuidasa` from the [latest release](https://github.com/cuidasa/ha-cuidasa/releases/latest)
into the `custom_components` folder of your configuration and restart. You will not get update notices.

## Set up

1. In the Cuidasa app, go to Account › Integrations › Home Assistant › **Connect a home**. Choose one of your homes, or
   **New home, created by Home Assistant** (Home Assistant then asks for its name and country). Confirm with your
   password and copy the key. The key is shown once and expires after 24 hours if it is not used.
2. In Home Assistant, go to Settings › Devices & services › **Add integration** › Cuidasa and paste the key.
3. **Rooms.** For each Home Assistant area, link it to a room you already have, create a room or skip it.
4. **Home items.** Devices such as air conditioners, blinds, locks and appliances are suggested as home items. Lights,
   relays, TVs and robots start unticked; sensors and phones are not listed. Tick what you want to send.
5. **Review.** Edit the names of the new rooms and items, then confirm. Rooms and items are sent only at this step.

Cuidasa emails you when a Home Assistant is connected to your account. To sync again after you change areas or
devices, open the integration and choose **Reconfigure**. What you edited in the app stays as you left it.

## Options

Open the integration and click the gear icon. Both options start empty.

- **Sensors.** Choose which leak, smoke, carbon monoxide and gas sensors (binary sensors with the device class
  `moisture`, `smoke`, `carbon_monoxide` or `gas`) **open a problem** in Cuidasa, and which **only log** the alert in
  the room history. Only a change from off to on counts. A problem opened by a sensor is not analysed on its own:
  the app asks you for a photo or a description first. Alerts of the same type in the same room within 6 hours go into
  the same problem. A sensor in an area that is not linked to a room is only logged in the home history. Cuidasa is
  not an alarm: keep your Home Assistant notifications for emergencies.
- **From Cuidasa.** Choose what comes back to Home Assistant:
  - three sensors: **Open problems**, **Overdue tasks** and **Next task** (a date, with the task title and a link to
    the app as attributes);
  - a to-do list, **Maintenance plan**, with the pending tasks of the home. It is read only: you mark a task as done in
    the app. If your account does not include the maintenance plan, the list shows one item that links to it in the
    app.

  Home Assistant reads these every 30 minutes.

## What leaves Home Assistant

The integration calls the Cuidasa API (`api.cuidasa.app`) over HTTPS. Cuidasa never connects to your Home Assistant.

Sent to Cuidasa, and only for what you choose:

- the name and country of the home, when Home Assistant creates it;
- the names of the areas you create as rooms, and their suggested room type;
- the name, manufacturer, model and type of the devices you tick;
- for the sensors you choose: the type of alert, the local time and what to do with it (open a problem or only log);
- the versions of Home Assistant and of the integration.

Areas, devices and sensors are sent as codes derived from their Home Assistant ids (a keyed hash, HMAC-SHA256, with a
secret of your home), so Cuidasa never sees the ids. The integration does not send states or readings, energy use, presence, locations,
camera images, serial numbers, MAC or IP addresses of devices, or firmware versions. Cuidasa receives the public IP
address of your network, as with any internet connection.

The connection key gives access to one home only. It cannot read diagnoses, photos, reports, your name or your email.
Home Assistant stores it in plain text in its configuration (`.storage/core.config_entries`), so it is also in your
backups; it is never written to logs or error messages. Cuidasa keeps only a hash of it.

How Cuidasa handles this data, and how long it keeps it, is in the
[Privacy Policy](https://cuidasa.com/en/privacy/) (section 2, "Home Assistant integration", and section 6 for
retention). Use of Cuidasa is governed
by its [Terms](https://cuidasa.com/pt/terms/) (in Portuguese for now).

## Disconnect

Remove the integration in Settings › Devices & services. It also disconnects the home in Cuidasa; if the home still
shows as connected in the app, disconnect it there. You can disconnect at any time in the app, in Account ›
Integrations › Home Assistant.

The connection also ends when you change your Cuidasa password, sign out everywhere, archive or delete the home, or do
not use it for 180 days. Home Assistant then asks for a new key under Settings › Devices & services. Disconnecting does
not delete what already reached Cuidasa: rooms, home items, problems and alerts stay in the home. To erase them,
delete the home or your account in the app (Account › Privacy and data).

## Troubleshooting

- **The key is not accepted.** A key that is not used expires 24 hours after it is created. Create a new one in the
  app. An account can have up to 5 active connections; disconnect one in the app to create another key.
- **Home Assistant asks to connect again.** The connection ended (see [Disconnect](#disconnect)). Create a new key for
  the same home and paste it; a key for another home is refused. Your rooms stay linked.
- **A repair asks you to accept the Terms.** Cuidasa updated its Terms. Open the app and accept them. Home Assistant
  checks the connection every 6 hours, and the repair goes away at the next check.
- **The Cuidasa sensors are unavailable.** Home Assistant could not reach Cuidasa. They come back at the next read.
- **Debug logs.** Add this to `configuration.yaml` and restart. The connection key is never logged.

  ```yaml
  logger:
    logs:
      custom_components.cuidasa: debug
  ```

## Support

Open an [issue](https://github.com/cuidasa/ha-cuidasa/issues) or write to hello@cuidasa.com. This repository receives
one snapshot per release. Development happens in the Cuidasa project, so pull requests here are read but not merged.

To report a vulnerability, follow the [security policy](SECURITY.md) instead of opening an issue.

Cuidasa is not affiliated with or endorsed by Home Assistant, Nabu Casa or the Open Home Foundation.

## Licence

The integration code is under the [MIT licence](LICENSE). The Cuidasa service is governed by its own Terms.
