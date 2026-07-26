from pathlib import Path


def _read(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text("utf-8")


def test_installments_page_is_routed_and_exported():
    root = Path("frontend/src")
    app_tsx = root / "App.tsx"
    pages_index = root / "pages" / "index.ts"
    nav_tsx = root / "components" / "ui" / "GlobalNav.tsx"

    assert "/installments" in _read(app_tsx), "App.tsx missing /installments route"
    assert "InstallmentsPage" in _read(
        pages_index
    ), "pages/index.ts missing InstallmentsPage export"
    assert "/installments" in _read(nav_tsx), "GlobalNav.tsx missing /installments link"


def test_installments_page_components_exist():
    root = Path("frontend/src")
    page_tsx = root / "pages" / "InstallmentsPage" / "index.tsx"
    api_ts = root / "components" / "installments" / "api.ts"
    form_tsx = root / "components" / "installments" / "InstallmentCreateForm.tsx"
    sheet_tsx = (
        root / "components" / "installments" / "InstallmentConfirmationSheet.tsx"
    )

    assert page_tsx.exists(), "InstallmentsPage/index.tsx does not exist"
    assert api_ts.exists(), "installments/api.ts does not exist"
    assert form_tsx.exists(), "InstallmentCreateForm.tsx does not exist"
    assert sheet_tsx.exists(), "InstallmentConfirmationSheet.tsx does not exist"
