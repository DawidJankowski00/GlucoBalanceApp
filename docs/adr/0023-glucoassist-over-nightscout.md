# 0023. GlucoAssist sends its readings through the Nightscout protocol

- Status: accepted
- Date: 2026-12-25

## Context

GlucoAssist is the owner's Android app (a fork of Juggluco) that reads the sensor directly. GlucoBalanceApp should get those readings without LibreLinkUp in between. LibreLinkUp is unofficial, may be switched off (ADR 0014), and delivers a value every few minutes at best.

GlucoAssist can already send to a Nightscout server: `POST /api/v1/entries` with a list of readings, `DELETE` and `PUT /api/v1/treatments` for its journal, and the SHA-1 of a secret in the `api-secret` header.

## Decision

- **GlucoBalanceApp answers those addresses itself** (`web/nightscout.py`). GlucoAssist needs no change: the user enters the server address and a key in *Data exchange, Nightscout*. Only the parts GlucoAssist uses are there; it is not a Nightscout server.
- **The phone pushes, the server does not poll.** The phone has no fixed address, and a pushed low arrives at once. The scheduler still notices when readings stop coming.
- **A key per user**, random, shown once, stored as a SHA-256 of the SHA-1 the phone sends. SHA-1 is the protocol's choice and is acceptable for a random key. It is not the login: it can only send data. Wrong keys are limited per address.
- **A separate source, `glucoassist`.** One CGM source is active at a time. When GlucoAssist is connected, its 30-day backlog is taken only from after the newest sensor reading already stored, so the days LibreLinkUp covered are not counted twice.
- **Every value is stored, one per 5 minutes is used** for statistics, the weekly chart and the day list (`sampled_between`). A value every minute is five times the work for the same picture, and would outweigh days from another source. The live page, the alerts and the export use them all. The logbook reads only the page it shows.
- **LO and HI become 40 and 500.** GlucoAssist can send a number beyond the sensor's range; a deep low must still alert.
- **Insulin and carbs keep the phone's id**, so an entry changed or deleted there changes here. The same amount already logged here by hand within 10 minutes is not added again. Doses above the user's max bolus are kept: they were taken, and insulin on board must know them.

## Consequences

- The phone must reach the server: at home over the local network, elsewhere through https or a VPN. Plain http shows the key and the readings to others in that network; the settings page says so.
- Other apps that send to Nightscout (Juggluco, xDrip+) should work too, but only GlucoAssist's messages are tested.
- Two equal doses really taken within 10 minutes, one logged in each app, count once.
- Notes from the journal and the Nightscout v3 API are not supported.

## Alternatives considered

- **A protocol of our own:** needs code in both apps for the same result.
- **Reading GlucoAssist's own web server on the phone:** only works in the same network, and every poll wakes the phone.
- **Health Connect:** stays on the phone; a web app cannot read it.
- **A real Nightscout server in between:** one more server with a database to run.
