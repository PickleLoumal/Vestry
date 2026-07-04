# Third-Party Notices

Vestry is licensed under the GNU Affero General Public License v3.0 (see [LICENSE](LICENSE)).

The desktop and server distributions bundle or depend on third-party software.
The most license-relevant dependencies are listed below. This list covers the
packages that drive Vestry's licensing posture; the full dependency tree is
declared in `requirements.txt`, `pyproject.toml`, `frontend/package.json`, and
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
| PostgreSQL (embedded via `pgembed`; legacy `pgserver` on older Python) | PostgreSQL License | Local ledger + RAG database |
| pgvector | PostgreSQL License | Vector similarity extension |
| CPython (python-build-standalone) | PSF License | Sidecar interpreter |
| Electron | MIT | Desktop shell |
| Chromium (via Electron) | BSD-style | Renderer |
| Node.js (via Electron) | MIT | Main process runtime |

## Notable permissive dependencies

| Package | License |
|---------|---------|
| FastAPI, uvicorn, pydantic | MIT |
| SQLAlchemy, asyncpg, alembic | MIT / PostgreSQL-style |
| Riskfolio-Lib | BSD-3-Clause |
| cashflower | MIT |
| numpy, scipy | BSD-3-Clause |
| chromadb | Apache-2.0 |
| LangChain / LangGraph | MIT |
| React, Vite, TanStack Query | MIT |
| electron-builder, electron-updater | MIT |

## API services (not bundled; user-provided credentials)

The desktop app operates BYOK (bring your own key). Outbound calls to xAI,
Google Gemini, Voyage AI, and market data providers are made with the user's
own credentials, subject to those providers' terms of service. No third-party
service code is redistributed for these integrations beyond their permissively
licensed SDKs (`xai-sdk`, `voyageai`).
