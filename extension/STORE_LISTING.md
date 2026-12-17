# Legwork Browser Companion — store listing

Working submission brief for Chrome Web Store, Microsoft Edge Add-ons, Firefox Add-ons (AMO), and Opera Add-ons. Store requirements change; verify each dashboard immediately before submitting. This is packaging/listing guidance, not approval to publish.

## Product listing copy

**Name**
Legwork Browser Companion

**Short description**
Read job adverts and prepare application fields with your local Legwork setup. You review every field and submit applications yourself.

**Description**
Legwork Browser Companion connects your browser to the Legwork dashboard running on your own computer. It can share the current HTTP(S) tab’s URL and title with Legwork, read visible page text when requested, inspect supported application fields, and prepare field values for your review. Password fields are excluded. A final application submission is never made by the extension: check every prepared answer and submit yourself. The connection is limited to the local Legwork bridge at `127.0.0.1`; the extension has no third-party extension dependencies or external service connection. You control the connection and can pause its polling from the popup.

**Single purpose**
Connect the user's browser to their local Legwork dashboard so they can read job adverts and prepare application fields for their own review. The extension never submits applications.

**Data disclosure (all stores).** The extension never sends anything to a remote server itself. When you ask Legwork to read an advert or prepare a form, it sends that tab's URL, title, visible page text and non-password field labels to the Legwork app on your own computer (`127.0.0.1`). Legwork may then pass that material to the AI provider *you* configured, under your own key and that provider's terms. There are no analytics, no advertising and no data sales.

## Privacy and permissions disclosures (final, matches manifest 1.0.0)

Permissions requested: `tabs`, `storage`, `nativeMessaging`; host access `http://127.0.0.1/*`; content script on `http://*/*` and `https://*/*`. (`activeTab` was removed on 17 Dec: nothing used it.)

- **tabs:** Find the tab you are on when you ask Legwork to read it, and open an advert in a background tab at Legwork's request, read it, then close it. The extension only closes tabs it opened itself.
- **storage:** Keep the local Legwork address, the pairing token and the on/paused state in the browser's own extension storage. Nothing is synced.
- **nativeMessaging:** Pair with the Legwork app installed on the same computer, so you do not have to copy a pairing token by hand. The native host only returns the local address and a pairing token.
- **Host access `http://127.0.0.1/*`:** Talk to the Legwork dashboard on your own computer. Nothing else.
- **Content script on all http/https pages:** Job adverts and application forms live on thousands of different sites (company careers pages, ATS platforms, job boards), so the list of sites can't be fixed in advance. The script does nothing until Legwork asks for it: then it reads the visible text or fills in the fields you are going to review. It never reads password fields, and it refuses to press submit-type buttons.

**Remote code:** No. All code ships in the package and there is no `eval` or remote script loading.

**Chrome Web Store privacy tab:** data types = "Website content" (page text you ask to read); "User activity" is **not** collected. Certify: not sold, not used for unrelated purposes, not used for credit. Privacy policy URL: https://getlegwork.app/privacy (fallback https://github.com/Ezzfreeze/legwork-app/blob/main/docs/PRIVACY.md).
**Firefox:** `data_collection_permissions.required = ["websiteContent"]` (already in the manifest).
**Edge:** same answers as Chrome. Single purpose: the statement above.

**Reviewer notes (paste into every store):**
> This extension is the browser half of Legwork, an open-source job-search app that runs locally (https://github.com/Ezzfreeze/legwork-app). Without the desktop app it shows "Not connected" and does nothing. To test: on Windows run `irm https://raw.githubusercontent.com/Ezzfreeze/legwork-app/main/install.ps1 | iex` (macOS/Linux: `curl -fsSL https://raw.githubusercontent.com/Ezzfreeze/legwork-app/main/install.sh | sh`), accept the demo with made-up data, then set the environment variable `LEGWORK_EXTENSION_PREVIEW=1` and run `legwork serve`. Open http://127.0.0.1:8765/automations#browser-companion and click Connect. The demo uses a fictional candidate. The extension never submits an application; the user always presses submit.

## Listing assets and platform requirements

Dimensions below are from the cited official documentation reviewed on 2026-12-17. Store dashboards may change their forms or limits; recheck at upload.

| Store | Listing content / privacy | Icons and screenshots | Promotional assets / packaging |
| --- | --- | --- | --- |
| **Chrome Web Store** | Detailed description, category, language, privacy-practices declaration, distribution/regions; provide policy/support URLs as applicable. Justify permissions and data practices accurately in the dashboard. | Store icon **128×128 PNG** (store listing asset; package also needs its manifest-referenced icons). At least **1**, up to **5** screenshots; **1280×800** preferred or **640×400**. | Optional small promo tile **440×280**; optional marquee **1400×560**. Upload a ZIP package. |
| **Microsoft Edge Add-ons** | Category required; website/support contact optional; privacy form includes single-purpose statement, permission justifications, remote-code declaration, data-use certification, privacy-policy URL when personal information is accessed/transmitted/collected; listing needs a description (250–10,000 chars), name and short description. Select visibility/markets and add certification notes. | Listing logo **1:1**, recommended **300×300**, minimum **128×128**. Up to **6** screenshots at **640×480** or **1280×800**. | Optional small promo tile **440×280**; optional large promo tile **1400×560 PNG**. Upload ZIP. |
| **Firefox Add-ons (AMO)** | Name, add-on URL, summary (max **250 chars**), description, experimental/payment flags, up to two categories, support contact, license, reviewer notes. Disclose transmission/data practices; provide a privacy policy if data is transmitted. Request only necessary permissions and accurately disclose purpose/data use. | Listing guidance specifies **32×32** and **64×64 PNG/JPEG** icons. Screenshots recommended **1280×800** (maximum display size), or other sizes at **1.6:1** aspect ratio. | No promo-image dimensions confirmed in the cited listing guidance. Submit package for AMO validation/signing; use current AMO portal guidance. |
| **Opera Add-ons** | Prepare name, version, category, license, brief summary, fuller description, icon, screenshots; support page is optional. | Screenshot preferred **612×408**; maximum **800×600**. | No promotional-image dimensions stated in cited Opera guidelines. Upload extension and listing details in Opera's developer portal; moderators review against acceptance criteria. |

**Safari status: not built.** This repository currently builds Chrome, Edge, Firefox, and Opera packages only. There is no Safari-specific package, macOS app wrapper, App Store Connect listing, or Safari submission workflow. Do not advertise Safari availability or submit these packages as a Safari extension. A Safari release would require a separate port/package and Apple App Store Connect preparation.

## Screenshot / creative brief

Capture genuine, current product UI; do not use mock claims or private candidate/job data. Replace names, tokens, URLs, and employer/advert details with synthetic examples before capture. Use clean, legible UI and show these moments in order:

1. Legwork dashboard's Browser companion area and explicit local pairing/connect step; no token visible.
2. Extension popup connected to a local Legwork instance, with the pause control visible.
3. A fictional job advert being read in Legwork/browser, making clear it is read-only.
4. A fictional application form with prepared non-password fields, plus the extension's review/reminder state; make “you submit yourself” explicit.
5. Optional safety view showing password fields are excluded and submit is not automated.

Do not add browser chrome that looks like another platform's official UI, fake store badges, fabricated endorsements, or claims of automatic applications. Avoid putting user/job personal information in screenshots. Reframe/reshoot per store dimensions rather than stretching images. Keep screenshots consistent with actual shipped behavior and permission prompts.

## Submission checklist

- [ ] Confirm the exact four build targets and generated archives; validate each archive contains only expected files and the intended browser manifest. The builder includes `pair-content.js` for the current Firefox pairing manifest; verify that Firefox-specific file is still present in the shipping manifest/source.
- [ ] Inspect each final manifest and justify every permission/host permission. Remove unneeded permissions; never change the source manifests as part of this listing task without a separate review.
- [ ] Reconcile permission text, single-purpose statement, data declaration, remote-code answer, and privacy policy with actual extension, local bridge, and configured AI-provider data flow.
- [ ] Publish and test an accessible privacy-policy URL; avoid promising that content never leaves the device if a configured provider can receive it.
- [ ] Test install, pairing, reconnect, pause/resume, reading, field preparation, password exclusion, and blocked submission paths in supported browser versions and operating systems.
- [ ] Confirm archive names, version, manifest/browser support, icons, translations, and extension IDs are intentional. Ensure no private keys, pairing tokens, test profiles, or generated build output are in the upload.
- [ ] Capture and inspect sanitized store imagery at each store's accepted dimensions. Complete name, short summary, full description, category, locale, support contact/site, markets/visibility, and optional promo assets as supported.
- [ ] Supply reviewer notes explaining local Legwork setup and safe test steps; use only a dedicated synthetic profile and test data. Never provide a real user's account, application, CV, or credentials.
- [ ] Read current store policies and resolve validator warnings; submit manually only after human review and approval.
- [ ] Track certification/review feedback and test the published listing/install before announcing availability.

## Official references

- [Chrome Web Store image requirements](https://developer.chrome.com/docs/webstore/images)
- [Chrome Web Store listing information](https://developer.chrome.com/docs/webstore/cws-dashboard-listing)
- [Microsoft Edge extension publishing](https://learn.microsoft.com/en-us/microsoft-edge/extensions/publish/publish-extension)
- [Firefox listing guidance](https://extensionworkshop.com/documentation/develop/create-an-appealing-listing/)
- [Firefox add-on submission](https://extensionworkshop.com/documentation/publish/submitting-an-add-on/)
- [Firefox add-on policies](https://extensionworkshop.com/documentation/publish/add-on-policies/)
- [Opera publishing guidelines](https://help.opera.com/en/extensions/publishing-guidelines/)
- [Apple Safari web extension packaging and distribution](https://developer.apple.com/documentation/safariservices/packaging-and-distributing-safari-web-extensions-with-app-store-connect)
- [App Store screenshot specifications](https://developer.apple.com/help/app-store-connect/reference/app-information/screenshot-specifications/)
