# Changelog

## 0.1.6 — 2026-07-23

- Mona Lisa showcase defaults: **40 columns / 18 colors** (~2400 tiles), matching
  the robust demo and docs / MCP / `glasswarp-demo mona-lisa`

## 0.1.5 — 2026-07-23

- Point package metadata Repository / Issues / Changelog URLs at the public
  [`glasswarp/python-sdk`](https://github.com/glasswarp/python-sdk) repo

## 0.1.4 — 2026-07-23

- `send_input` retries HTTP 429 using `retry_after_ms` / `Retry-After`
- `GlasswarpError.retry_after_ms` + response body fields
- `Screenshot.capture_mode` from `X-Capture-Mode`
- Mona Lisa demos: smaller fill batches + pacing (stay under input burst)

## 0.1.3 — 2026-07-23

- Align `glasswarp.__version__` with package metadata (`0.1.3`)

## 0.1.2 — 2026-07-23

- `Session.capture_mode` (`dxgi` | `gdi` | `unknown`) from session create/get
- Ignore unknown session JSON keys so API additions do not break clients mid-rollout
- `ObserveResult.capture_mode` + nullable `dirty` (unavailable on GDI)

## 0.1.1 — 2026-07-22

- `glasswarp-demo` CLI + `glasswarp[demos]` extra (bundled showcase scripts)
- Align with Assist / Showcase / Scaffold lanes (MCP `list_demos` / `get_demo`)

## 0.1.0 — 2026-07-22

Initial public release on PyPI.

- `GlasswarpClient` over Platform API `/v1/*` (`https://signal.glasswarp.com`)
- Sessions, observe / screenshot, native input, app launch/kill
- Grounding helpers (`som_annotate`, `targets_from_grid`, `click_target`) via optional `glasswarp[grounding]`
- Typed package (`py.typed`)
