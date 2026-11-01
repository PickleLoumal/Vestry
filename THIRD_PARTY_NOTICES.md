# Third-Party Notices

Vestry is licensed under the GNU Affero General Public License v3.0 (see [LICENSE](LICENSE)).

The desktop and server distributions bundle or depend on third-party software.
The most license-relevant dependencies are listed below. This list covers the
packages that drive Vestry's licensing posture; the full dependency tree is
declared in `desktop/requirements-runtime.lock`, `pyproject.toml`, `frontend/package.json`, and
`desktop/package.json`.

## Copyleft dependencies (drive the AGPL choice)

| Package | License | Use |
|---------|---------|-----|
| OpenBB Platform (`openbb`) | AGPL-3.0 | Market data / research (Scout, Quant market engine) |

OpenBB's AGPL-3.0 requires that any distributed or network-served work that
incorporates it be licensed compatibly. Vestry adopts AGPL-3.0 for the whole
project accordingly.

## Bundled runtime components (desktop distribution)

| Component | License | Notes |
|-----------|---------|-------|
| PostgreSQL (embedded via `pgembed`) | PostgreSQL License | Local ledger + runtime database |
| CPython (python-build-standalone) | PSF License | Sidecar interpreter |
| Electron | MIT | Desktop shell |
| Chromium (via Electron) | BSD-style | Renderer |
| Node.js (via Electron) | MIT | Main process runtime |
| LibreOffice | MPL-2.0 and bundled third-party licenses | Local spreadsheet recalculation and PDF preview; upstream LICENSE/NOTICE remain in `spreadsheets/LibreOffice.app/Contents/Resources`. Matching version/source route is recorded in `spreadsheets/manifest.json`; sources: https://download.documentfoundation.org/libreoffice/src/ |

## Notable permissive dependencies

| Package | License |
|---------|---------|
| CleverCSV | MIT |
| OpenPyXL | MIT |
| XlsxWriter | BSD-2-Clause |
| FastAPI, uvicorn, pydantic | MIT |
| SQLAlchemy, asyncpg, alembic | MIT / PostgreSQL-style |
| Riskfolio-Lib | BSD-3-Clause |
| numpy, scipy | BSD-3-Clause |
| langchain-core | MIT |
| React, Vite, TanStack Query | MIT |
| electron-builder, electron-updater (legacy feed tests only) | MIT |
| Sparkle 2.10.1 | MIT and bundled component licenses; full notices ship in `Contents/Resources/native/Sparkle-LICENSE` |
| node-api-headers (build only) | MIT |

## Vestry Loop architecture references

The ChatGPT connection mark in `frontend/src/assets/icons/openai.svg` is the
unchanged `assets/brand/chatgpt-callout-24.svg` from
[OpenAI's Sign in with ChatGPT design assets](https://github.com/openai/sign-in-with-chatgpt-devkit/blob/0a36fefeb913055c8c7a1a29b63d82b96b2e841a/assets/brand/chatgpt-callout-24.svg).
OpenAI names and marks remain OpenAI's trademarks and are subject to the
[OpenAI brand guidelines](https://openai.com/brand/); their use does not imply
endorsement. DevKit implementation code is not bundled. Its noncommercial code
license does not grant trademark rights or service access. The independently
implemented public protocol and pinned Codex/DevKit comparison are documented
in [`docs/architecture/openai-chatgpt.md`](docs/architecture/openai-chatgpt.md).

The framework-free runtime adopts session/task ownership, event ordering,
provider-loop, tool-dispatch, compaction, and recovery semantics from the
following pinned open-source revisions. Their source code is not bundled as a
runtime dependency; the exact files and applied invariants are recorded in
[`docs/architecture/vestry-loop.md`](docs/architecture/vestry-loop.md).

| Project | Revision | License |
|---------|----------|---------|
| OpenAI Codex (runtime base) | `65ae4c26e088913176a50d6daeb742d00942caee` | Apache-2.0 |
| OpenAI Codex (context compaction parity) | `70b465323282e51b8843c6801b72359e6fa32e94` | Apache-2.0 |
| xAI grok-build | `3af4d5d39897855bdcc74f23e690024a5dc05573` | Apache-2.0 |
| NousResearch Hermes Agent | `8967e73e67838c8a67cc412e9c8eb9d791cc1f20` | MIT |

Memory V2 ports the lifecycle and SQL from OpenAI Codex revision
`1cc7e2361237ce7244430ee1d581c77f95c57ac8` (2026-09-28), copyright OpenAI.
Its templates are copied unchanged; exact source paths and checksums are in
`vestry/memories/UPSTREAM.json`. The Apache-2.0 license is distributed at
`vestry/memories/LICENSE-Codex`. The Python implementation maps Codex's local
thread storage to Vestry's authenticated runtime history and provider configuration.

## CSV import design references

Vestry's CSV import pipeline uses the following open-source projects as
documented design references. Source-specific code is not embedded in the
generic parser; provider differences are represented as data mappings or
isolated adapters.

| Project | License | Referenced design |
|---------|---------|-------------------|
| Actual Budget | MIT | Initial field-role suggestions, persisted per-account import mappings, date and inflow/outflow modes |
| Firefly III Data Importer | AGPL-3.0 | Staged raw-row, typed-column, transaction conversion and validation pipeline |
| hledger | GPL-3.0 | Source-independent CSV rules engine with declarative conditional mappings |
| Beangulp | GPL-2.0 | Importer protocol boundary and non-destructive duplicate marking |

## API services (not bundled; user-provided credentials)

The desktop app operates BYOK (bring your own key). Outbound calls to xAI,
Google Gemini, Z.ai, DeepSeek, Qwen, and market data providers are made with the user's
own credentials, subject to those providers' terms of service. No third-party
service code is redistributed for these integrations beyond their permissively
licensed SDKs.
