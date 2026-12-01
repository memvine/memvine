# Memvine console

The customer web app for the Memvine memory platform: create and revoke API keys,
browse and correct memories (with evidence and the history of each fact), see every
source sent and what synthesis made of it, try recall as an agent would receive it,
and see requests and usage.

Design: see the platform design doc, section "Customer console".

## Run against the server

```sh
cd server && docker compose up -d && MEMVINE_MANAGEMENT_KEY=mv_mk_dev .venv/bin/memvine-server serve   # :8400
cd console && npm install
MEMVINE_API_URL=http://127.0.0.1:8400 MEMVINE_MANAGEMENT_KEY=mv_mk_dev npm run dev                      # :3000
```

Started like this, with `MEMVINE_MANAGEMENT_KEY` set, the console sends the
organization's key with every request and nobody signs in: whoever can reach it
acts as the organization's owner, so keep it to your own machine. Leave the key
unset and people sign in instead, with an email and password, an invite link or
an organization key, and see what their role allows. Either way the console
names the selected project on every request (`X-Memvine-Project`).

## Run on mock data

Leave `MEMVINE_API_URL` unset and every screen reads from an in-memory mock
seeded with two demo projects (`lib/mock-data.ts`); the sidebar shows a
"mock data" badge. Useful for UI work without a database.

## Run as a public sandbox

`MEMVINE_SANDBOX=1`, with `MEMVINE_API_URL` unset, makes the console something
you can put on the open internet for people to look around in: no sign-in, no
server and no database behind it.

```sh
cd console && npm run build && MEMVINE_SANDBOX=1 npx next start -p 3000
docker build -t memvine-console console && docker run -p 3000:3000 -e MEMVINE_SANDBOX=1 memvine-console
```

- It holds one project, the sample a Memvine server offers (`lib/sample-data.ts`,
  the same as `server/memvine_server/sample.py`), seeded again each day so its
  dates stay close to today. The demo projects of mock mode are not in it.
- It is read-only. Every visitor reads the same store, so `lib/api.ts` lets the
  sandbox call the reads it names and refuses everything else; a form that would
  write is stopped in the page with a note (`components/Sandbox.tsx`).
- It says what it is: a note on every page, and on Ask that recall there matches
  by shared words and that no answer is written, since no model runs.
- Connect and Integrations point to a Memvine of your own (`deploy/quickstart.sh`).
- Pages carry `X-Robots-Tag: noindex`.

A console with `MEMVINE_API_URL` set is never a sandbox, whatever
`MEMVINE_SANDBOX` says.

## Code layout

- `lib/types.ts`: the console's view of the API, including the `MemvineApi`
  interface every backend implements.
- `lib/api-live.ts`: the HTTP client for the server.
- `lib/api-mock.ts`: the in-memory backend.
- `lib/api.ts`: picks a backend and is the only module pages import.
- `lib/sandbox.ts`: the public sandbox's switch.
- `app/*`: one folder per screen; `app/actions.ts` holds every write.

## Not built yet

Webhooks on memory events (#13).
