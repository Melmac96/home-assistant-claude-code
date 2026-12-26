# Changelog

## 0.1.2 (26 Dec 2026)
- Page: boxes in a row are the same height; name look-ups listed on their own (not counted as readable messages); a device with no router name shows its Home Assistant name; sizes without ".0".

## 0.1.1 (26 Dec 2026)
- Home Assistant sign-in fixed (the token is in the s6 env folder, not the normal environment).

## 0.1.0 (25 Dec 2026)
- First version (Michael 25 Dec 2026: "build a new app that listen all the time & notes everything we need for each device").
- Records on the Dream Router every message going out of the flat, per device; full detail for the small home devices, only connection starts for TVs, phones and other big streamers.
- Learns for each device: where it talks to, how often it checks in, which messages line up with Home Assistant changes, and keeps readable (not locked) messages word for word.
- One page with a box for each device.
