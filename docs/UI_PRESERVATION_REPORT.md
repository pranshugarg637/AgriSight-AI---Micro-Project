# UI preservation report (research upgrade, October 2026)

Rule followed: **keep the existing look; add, don't redesign.** No page was
restyled, no existing component was replaced, no colour/typography token was
changed, and no existing CSS rule was edited or removed
(`git diff a19c069 -- 'frontend/src/**.css'` contains only added lines).

## How the existing design was reused

| Area | Existing system | What new UI uses |
|---|---|---|
| Account Mode (`AccountLayout.css`, `DiagnosisCard.css`) | CSS custom properties (`--ink`, `--ink-dim`, `--hairline`, `--space-*`, `--fs-*`, `--font-mono`, `--focus-ring`, `--confidence-*`) and `acct-card` / `acct-form` / `btn` / `muted` classes | Only those tokens and classes. New rules are prefixed `mp-` (model performance) and `trust-` and appended at the end of the files |
| Farmer Mode (`Farmer.css`) | Its own dark, high-contrast palette written as literal colours (no tokens), `fbtn`, `fcam__*`, big round buttons | The same literal colours already in the file (`#0f1712`, `#253a2c`, `#1d2d22`, `#3f6a4a`, `#ffd84d`, `#cfe3d3`, `#9fb7a5`, `#fff`), `fbtn` buttons, same radii and 56 px touch targets. New blocks: `fweather*`, `fcam__side`, `fcam__debug`, `fcam__shutter--hint` |
| Text | i18next `en.json` / `hi.json` | Every new string is an i18n key in both files (Hindi still needs native review — HUMAN_TODO 0.7) |
| Charts | none existed | The confusion matrix is hand-written SVG coloured with existing tokens; no chart library added |

## Existing screens that changed (additions only)

| File | What was added | What stayed the same |
|---|---|---|
| `farmer/FarmerApp.jsx` | Photo resized before upload; on network failure a screen with **Try again / Save and check later / Take a new photo** instead of a dead end; reason-specific camera messages; "Weather for my place" button | Flow, layout, audio, result screen |
| `farmer/CameraCapture.jsx` | After 8 s without auto-capture the shutter pulses with a hint; torch toggle where supported; gallery button beside the shutter; `?debug=1` overlay | Viewfinder, cues, automatic capture logic |
| `farmer/HelpFinder.jsx` | Kisan Call Centre + KVK finder always shown; last results kept for offline; "busy, try again" message | Consent step, list layout |
| `components/DiagnosisCard.jsx` | Trust panel, Look-Check / "several possible diseases" note, follow-up question box | Card structure, tabs, Grad-CAM/segmentation views |
| `components/SourcesList.jsx` | Small tier badge per source and `#source-N` anchors | List layout |
| `components/ExplanationSections.jsx` | "When to get help" treated as a caution heading; note when Hindi failed the fidelity check | Five-heading rendering |
| `pages/account/RiskPanel.jsx` | 7-day forecast table, "updated / old data" line | Rule-based indicator and wording |
| `pages/account/AdminMonitor.jsx` | Provider health card | All existing cards |
| `pages/account/AccountLayout.jsx`, `App.jsx` | "Research" nav item for admin/expert/researcher; routes `/account/research`, `/check` | Other navigation |
| `pages/account/DiagnosePage.jsx` | Feedback / follow-up wiring | Upload flow |

## New screens / components

`ConnectionCheck` (`/check`), `ModelPerformance` (`/account/research`),
`TrustPanel`, `FollowupQuestion`, `ReliabilityCard`, `ProviderHealthCard`,
`FieldPhotosCard`, `farmer/WeatherCard`. All built from the existing classes
above.

## Accessibility kept or improved

- New buttons have visible focus (`--focus-ring` in Account Mode, the existing
  yellow outline colour in Farmer Mode).
- The confusion matrix has an equivalent HTML table (expandable "Show the matrix as a table") for
  screen readers and keyboard users; non-empty SVG cells are keyboard-focusable.
- Status messages use `role="status"`.
- Farmer touch targets stay ≥ 56 px.

## Not verified

- No visual regression screenshots were taken (no browser on a phone in the
  build environment); the 115 frontend tests and `vite build` passed, and
  `oxlint` is clean. Please look at Farmer Mode and the Research page on a
  real phone (docs/PHONE_TESTING.md) and note anything that looks off in
  `docs/PROGRESS.md`.
