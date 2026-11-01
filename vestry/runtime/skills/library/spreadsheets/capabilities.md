# Capability mapping and distribution

Reference reviewed: OpenAI Spreadsheets plugin `26.1020.11618`, including its main
workflow, creation/editing guides, styling and finance/healthcare/marketing/research
guidance. This is an independently authored Vestry adaptation of the workflow;
it is not the original plugin or a claim of identical engine behavior. The user
selected distributable components and an explicit capability-difference list.
No `@oai/artifact-tool`, private Codex native runtime or connected-app credentials
are copied into Vestry. See `python-api.md` for actual supported APIs.

| Workflow | Vestry implementation | Difference / acceptance boundary |
| --- | --- | --- |
| Discover/load instructions | Native Skill discovery plus on-demand companion files | Same workflow roles; Python APIs replace artifact-tool's JavaScript APIs |
| Read/search workbook | Owned XLSX/XLSM source → spreadsheet_read → sheet/cell evidence | Bounded ranges; formulas and saved caches distinguished; no automatic refresh |
| Create/edit XLSX | OpenPyXL / XlsxWriter in analysis_exec | Targeted supported edits; unsupported native parts can be lost on round-trip |
| CSV/TSV analysis/export | Existing canonical table metadata, PyArrow/pandas | No styling, formulas or multiple sheets in delimited output |
| Formula calculation | Installed/bundled LibreOffice Calc, private profile | Real recalculation, not Excel-engine identity; verify functions and changed inputs |
| Formulas, styles, tables, named ranges, validation | Python libraries, export/reopen validation | Feature preservation must be checked on the resulting file |
| Charts and sparklines | OpenPyXL charts / XlsxWriter authoring | Supported authoring is not universal Calc import/export fidelity |
| Scenarios/sensitivities | Editable drivers, shared formula build, recomputed cases | No native Excel What-If Data Table authoring; label recalculated snapshots |
| Preview and visual review | LibreOffice PDF → existing pdf_read page images | Print-layout rendering, not artifact-tool range renderer; font/pagination can differ |
| Deliver/edit later | Existing session artifacts, immutable copies and downloads | XLSX remains editable in compatible spreadsheet apps; no new spreadsheet editor UI |
| Ledger integration | VQL result/evidence reuse, existing proposal/write approval | Spreadsheet output never bypasses ledger ownership or proposal approval |
| Excel live control | Unavailable | Original requires connected Excel add-in/session capabilities absent in Vestry |
| Google Sheets live/import | Unavailable | Deliver XLSX for manual import; no Drive/Sheets connector is added or implied |
| macOS system spellchecking | Disabled for headless conversion | Chart text otherwise initializes AppKit; only a temporary registry copy excludes MacOSXSpellChecker, leaving the installed app unchanged |
| Macros, Power Query, external connections, pivots/slicers, advanced shapes | Unsupported for reliable editing/recalculation | Preserve original and disclose limitations; no silent flattening |

## Distributable components

- OpenPyXL (MIT) and XlsxWriter (BSD-2-Clause) already belong to the Python runtime.
- LibreOffice is distributed with its upstream LICENSE/NOTICE and third-party
  notices intact. Desktop preparation copies the official installation, records
  version/binary digest/source route, and packages it as a separate native resource.
  It does not download or install anything from model-generated code.
- The original artifact-tool license is not used as permission to distribute that
  private runtime. Vestry's workflow documentation and bridge are separate code.

Primary references:

- https://openpyxl.readthedocs.io/en/stable/tutorial.html (cached values, read-only
  mode, unsupported shapes/round-trip limits)
- https://xlsxwriter.readthedocs.io/ (new workbook authoring and feature APIs)
- https://help.libreoffice.org/latest/en-US/text/shared/guide/start_parameters.html
  (conversion, headless mode, private UserInstallation)
- https://www.libreoffice.org/about-us/licenses/ (upstream licensing and source)
- https://download.documentfoundation.org/libreoffice/src/ (matching source releases)

Local native-sandbox tests establish the tested creation/edit/recalculation and
preview path. They do not establish Excel equivalence, all complex workbook
features, provider-driven model success, or a signed desktop release. Release
packaging verification executes the spreadsheet smoke test against bundled engines.
