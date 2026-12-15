# Legwork Browser Companion

A local-only MV3 companion for Chrome, Edge, Brave and Firefox. It lets Legwork's currently configured AI model read an open advert and prepare visible application fields in your browser. Password fields are never read or filled. Legwork does not submit applications: review every field and click Submit yourself.

## Build

From the Legwork repository root, with Python 3.10+ and no extra packages:

```sh
python extension/build.py
```

This creates unpacked browser folders and distributable archives in `extension/dist/`:

- `chrome/` + `legwork-chrome.zip`
- `edge/` + `legwork-edge.zip`
- `brave/` + `legwork-brave.zip`
- `firefox/` + `legwork-firefox.xpi`

The Chromium packages use MV3 `background.service_worker`; Firefox uses MV3 background scripts and requires Firefox 128+. The build generates crisp PNG icons using only the Python standard library.

## Install for development

Start the Legwork local bridge on `127.0.0.1:8765` and copy the token shown by the Legwork integration (stored locally at `$JOBHUNT_HOME/data/ext_token`; default `~/.jobhunt/data/ext_token`). Never share the token.

- **Chrome:** open `chrome://extensions`, enable Developer mode, choose **Load unpacked**, and select `extension/dist/chrome/`.
- **Edge:** open `edge://extensions`, enable Developer mode, choose **Load unpacked**, and select `extension/dist/edge/`.
- **Brave:** open `brave://extensions`, enable Developer mode, choose **Load unpacked**, and select `extension/dist/brave/`.
- **Firefox:** open `about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on…**, and select `extension/dist/firefox/manifest.json` (or install the XPI where permitted).

Open the extension popup, enter the local bridge URL and token, then select **Connect**. **Test** checks the authenticated status endpoint. **Pause** stops command polling. **Send current tab to Legwork** shares only the current tab's URL/title descriptor with the local bridge; page text is read only when a model requests it.

The extension restricts its bridge URL to HTTP on `127.0.0.1`; it cannot be pointed at a remote host. Page extraction and form actions are limited to HTTP(S) pages. A final Submit/send-application action is blocked in both extension and Python bridge code; `highlight_submit` only outlines the button and shows a reminder toast.

## Post-merge app integration

The bridge module is standalone so the next `app.py` merge can wire it in with a four-line hook. Bind only on loopback; do not expose the bridge on a LAN interface:

```python
from jobhunt import browser_bridge
browser_server = browser_bridge.create_server(host="127.0.0.1", port=8765); threading.Thread(target=browser_server.serve_forever, daemon=True).start()  # start the authenticated local bridge
```

AI/tool adapters should call `browser_bridge.read_url(url)`, `inspect_form(tab_id)`, `fill_form(tab_id, fields)`, or `highlight_submit(tab_id)` from the model selected in Legwork. The helper API is model-agnostic. `fill_form` is never a submit capability.

## Safety and privacy

- No application form can be submitted through this bridge. Do not add a click/submit command.
- Password inputs and password autocomplete fields are omitted/rejected.
- Browser internal pages, extension pages, and `file://` are not supported.
- The listener is loopback-only and every `/ext/*` route requires the per-install 32-byte bearer token.
- No external requests, CDNs, npm install, or third-party extension dependencies are used.
