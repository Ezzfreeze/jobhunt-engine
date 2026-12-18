# Legwork Browser Companion

A local-only MV3 companion for Chrome, Edge, Firefox and Opera. It lets Legwork's currently configured AI model read an open advert and fill application forms in your browser. With the companion connected, any AI Legwork supports (including local Ollama) fills the form and stops before Submit; Legwork itself drives the extension and the AI only maps your facts to fields. Without it, Claude Code can use Claude in Chrome, and other AIs prepare the materials. Password fields are never read or filled. Legwork does not submit applications: review every field and click Submit yourself. Safari is not currently built or supported.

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

The advert reader uses only `open_tab` (background), `wait_tab`, `read_page`, and `close_tab` for fast reading. The bridge tracks opened tab IDs and refuses to close tabs it did not open. This read-only path never clicks, types, fills forms or submits.

The form-fill path (`legwork.form_fill`, dashboard **Fill the form in my browser** / **Fill this page**, `legwork fill`) uses `open_tab` with `active: true` (the person sees the tab), `wait_tab`, `inspect_form`, `fill_fields`, `attach_file` and `highlight_submit`. `attach_file` uploads your tailored CV (and cover letter, where the form has its own upload) into a file input, including hidden inputs behind a drop zone: Legwork only sends files it generated for that application, from its CV folder, as PDF/DOCX/DOC/TXT up to 5 MB, and the content script checks the input's `accept` list. Nothing is clicked; the person reviews every field and presses Submit. Form actions (`inspect_form`, `fill_fields`, `attach_file`, `highlight_submit`) only target tabs the extension opened for Legwork (kept in session storage across worker restarts), and Legwork refuses to open or fill pages on local, private or bare-IP addresses; the card shows the site it is filling on. Radio and checkbox options are reported with their group's question, each option has its own selector, and Legwork only sets one when your own confirmed answer names that option.

Limits: the content script runs in the top document only (not `all_frames`), so forms embedded in an iframe (some Greenhouse, Lever, Workday or iCIMS embeds on an employer's careers page) are not seen. Open the form's own page (the iframe's address) and click **Fill this page** there. Custom widgets that are not real inputs (some dropdowns and upload zones) are listed for the person to complete.

For store submission copy, image requirements, permission/privacy disclosures, screenshot guidance, and a manual submission checklist, see [STORE_LISTING.md](STORE_LISTING.md).

## Safety and privacy

- No application form can be submitted through this bridge. Do not add a click/submit command.
- Password inputs and password autocomplete fields are omitted/rejected.
- Browser internal pages, extension pages, and `file://` are not supported.
- The listener is loopback-only and every `/ext/*` route requires the per-install 32-byte bearer token.
- No external requests, CDNs, npm install, or third-party extension dependencies are used.
