# Device Listener

Listens all the time (read only) to every message each device in the flat sends to, and gets back from, the internet,
and learns what each one is for by lining it up with what Home Assistant sees the device do at the same moment.

- Changes nothing: no blocking, no redirecting, no fake clouds. Devices keep their cloud and their updates.
- Full detail for the small home devices; only connection starts for TVs, phones and other big streamers (the `light_ips` list).
- Raw router recordings are kept 2 days and never go into Home Assistant backups; what it has learned is kept.
- One page (sidebar: Device Listener) with a box for each device; tap a box for everything learned about it.
- `/config/summary.json` (the add-on's own config folder) holds the same, for Claude to read.
