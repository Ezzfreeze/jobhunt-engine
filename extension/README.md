# Legwork Browser Companion

A local-only MV3 companion for Chrome, Edge, Firefox and Opera. It lets Legwork's currently configured AI model read an open advert and prepare visible application fields in your browser. Password fields are never read or filled. Legwork does not submit applications: review every field and click Submit yourself. Safari is not currently built or supported.

## Build

From the Legwork repository root, with Python 3.10+ and no extra packages:

```sh
python extension/build.py
```

This creates unpacked browser folders and distributable archives in `extension/dist/`:

- `chrome/` + `legwork-chrome.zip`
- `edge/` + `legwork-edge.zip`
- `firefox/` + `legwork-firefox.xpi`
- `opera/` + `legwork-opera.zip`

The Chromium packages use MV3 `background.service_worker`; Firefox uses MV3 background scripts and requires Firefox 140+ (142+ on Android), the first versions that support the `data_collection_permissions` declaration AMO now requires. The build generates crisp PNG icons using only the Python standard library.

## Availability

The browser companion is hidden from normal setup while its browser-store submissions are under review. When an approved store link is configured, the dashboard will show the supported install link and connection flow. Developers can preview it with `LEGWORK_EXTENSION_PREVIEW=1`.

Developer setup steps are available in the Automations page’s **Advanced: manual setup** section when preview mode is enabled. Set the local bridge URL printed by the dashboard and connect using its token. **Test** checks the authenticated status endpoint; **Pause** stops command polling.

The extension restricts its bridge URL to HTTP on `127.0.0.1`; it cannot be pointed at a remote host. Page extraction and form actions are limited to HTTP(S) pages. A final Submit/send-application action is blocked in both extension and Python bridge code; `highlight_submit` only outlines the button and shows a reminder toast.

## Dashboard integration

When enabled for a developer build, the existing dashboard serves authenticated `/ext/*` routes on its loopback listener; no second bridge server or port is opened. The dashboard routes requests through the bridge's bearer-token, loopback-client, extension-origin, and request-size checks. The Automations page exposes connection status, install links and a pause control only while the companion is available.

The advert reader uses only `open_tab` (background), `wait_tab`, `read_page`, and `close_tab` for fast reading. The bridge tracks opened tab IDs and refuses to close tabs it did not open. This read-only path never clicks, types, fills forms or submits. Other extension tools may prepare form fields, but the user must review and submit them.

For store submission copy, image requirements, permission/privacy disclosures, screenshot guidance, and a manual submission checklist, see [STORE_LISTING.md](STORE_LISTING.md).

## Safety and privacy

- No application form can be submitted through this bridge. Do not add a click/submit command.
- Password inputs and password autocomplete fields are omitted/rejected.
- Browser internal pages, extension pages, and `file://` are not supported.
- The listener is loopback-only and every `/ext/*` route requires the per-install 32-byte bearer token.
- No external requests, CDNs, npm install, or third-party extension dependencies are used.
