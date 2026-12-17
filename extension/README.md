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

The Chromium packages use MV3 `background.service_worker`; Firefox uses MV3 background scripts and requires Firefox 128+. The build generates crisp PNG icons using only the Python standard library.

## Install for development

Start the Legwork dashboard on `127.0.0.1` (default `http://127.0.0.1:8765`). The bridge is served from that dashboard; it does not open another port. On **Automations → Browser companion**, choose **Copy pairing token**, then paste it into the extension popup. The token is stored locally at `$LEGWORK_HOME/data/ext_token` (default `~/.legwork/data/ext_token`); it is never embedded in the dashboard page source. Never share the token.

- **Chrome:** open `chrome://extensions`, enable Developer mode, choose **Load unpacked**, and select `extension/dist/chrome/`.
- **Edge:** open `edge://extensions`, enable Developer mode, choose **Load unpacked**, and select `extension/dist/edge/`.
- **Opera:** open `opera://extensions`, enable Developer mode, choose **Load unpacked**, and select `extension/dist/opera/`.
- **Firefox:** open `about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on…**, and select `extension/dist/firefox/manifest.json` (or install the XPI where permitted).

Open the extension popup, enter `http://127.0.0.1:8765` and the copied token, then select **Connect**. **Test** checks the authenticated status endpoint. **Pause** stops command polling. **Send current tab to Legwork** shares only the current tab's URL/title descriptor with the local bridge; page text is read only when a model requests it.

The extension restricts its bridge URL to HTTP on `127.0.0.1`; it cannot be pointed at a remote host. Page extraction and form actions are limited to HTTP(S) pages. A final Submit/send-application action is blocked in both extension and Python bridge code; `highlight_submit` only outlines the button and shows a reminder toast.

## Dashboard integration

The existing dashboard serves the authenticated `/ext/*` routes on its loopback listener; no second bridge server or port is opened. The dashboard routes requests through the bridge's bearer-token, loopback-client, extension-origin, and request-size checks. The Automations page exposes connection/last-seen status, token copy on click, install instructions and a pause control.

The advert reader uses only `open_tab` (background), `wait_tab`, `read_page`, and `close_tab` for fast reading. The bridge tracks opened tab IDs and refuses to close tabs it did not open. This read-only path never clicks, types, fills forms or submits. Other extension tools may prepare form fields, but the user must review and submit them.

For store submission copy, image requirements, permission/privacy disclosures, screenshot guidance, and a manual submission checklist, see [STORE_LISTING.md](STORE_LISTING.md).

## Safety and privacy

- No application form can be submitted through this bridge. Do not add a click/submit command.
- Password inputs and password autocomplete fields are omitted/rejected.
- Browser internal pages, extension pages, and `file://` are not supported.
- The listener is loopback-only and every `/ext/*` route requires the per-install 32-byte bearer token.
- No external requests, CDNs, npm install, or third-party extension dependencies are used.
