# Cuidasa for Home Assistant

[Cuidasa](https://cuidasa.app) keeps the history of your home by room: you report a problem with a photo, get the
likely cause and who to call, and keep a maintenance plan for your home items. This integration connects one Home
Assistant to one home in Cuidasa.

## What it does

- **Rooms and home items.** Each Home Assistant area becomes a room in Cuidasa (or is linked to one you already have).
  Devices such as air conditioners, blinds, locks and appliances are suggested as home items; you choose what to send
  and review the names before anything is saved. Run it again with **Reconfigure** whenever your home changes: what you
  edited in the app stays.
- **Sensors (optional).** Leak, smoke, carbon monoxide and gas sensors can open a problem in Cuidasa, or only add an
  entry to the room's history. Nothing is sent until you choose the sensors in the options.
- **Back in Home Assistant (optional).** Three sensors (open problems, overdue tasks, next task) and a to-do list with
  the tasks of your maintenance plan, read every 30 minutes. The list is read only: you mark tasks as done in the app.

## What leaves Home Assistant

Only what the steps above need: the names of the areas and devices you choose, their manufacturer and model, and, for
the sensors you pick, the type of event and the local time. Areas and devices are sent as opaque references (an HMAC
of the Home Assistant id with a key of your home), so Cuidasa never sees the ids. Serial numbers, MAC and IP
addresses, firmware versions, entity ids and any other state stay in Home Assistant. Cuidasa never calls your Home
Assistant: the integration asks Cuidasa, never the other way round.

The key is stored in the config entry (`.storage/core.config_entries`, and in your Home Assistant backups). It is never
written to logs or error messages.

## Before you start

- Home Assistant 2026.10 or later.
- A Cuidasa account with a home. Create one at [cuidasa.app](https://cuidasa.app).
- A key for that home: in the Cuidasa app, Account › Integrations › Home Assistant › Connect a home. The key is shown
  once and expires after 24 hours if it is not used.

## Install

With the Marketplace (Home Assistant 2026.11 or later) or HACS:

1. Settings › Marketplace › **Add from link**, and paste `https://github.com/cuidasa/ha-cuidasa`. (In HACS: ⋮ ›
   Custom repositories, category Integration.)
2. Download **Cuidasa** and restart Home Assistant.
3. Settings › Devices & services › Add integration › **Cuidasa**, paste the key and follow the steps.

Manual install: copy `custom_components/cuidasa` into the `custom_components` folder of your configuration and restart.

## Disconnect

Remove the integration in Settings › Devices & services. It also disconnects the home in Cuidasa. You can disconnect
at any time in the app (Account › Integrations › Home Assistant); Home Assistant then asks for a new key.

## Support

Open an [issue](https://github.com/cuidasa/ha-cuidasa/issues) or write to hello@cuidasa.com. This repository receives
one snapshot per release; development happens in the Cuidasa project, so pull requests here are read but not merged.

## Licence

[MIT](LICENSE).
