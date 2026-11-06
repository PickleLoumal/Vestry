"""Validate built Docs or a deployed site using only the Python standard library."""

import argparse
import json
import re
import ssl
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

SITE = Path(__file__).resolve().parents[1]
DOCS = SITE / "content/docs"
BUILD = SITE / "build/client"


class Page(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.ids, self.links, self.assets, self.times = set(), [], set(), []
        self.current_links = []
        self.feed(content)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
            if attrs.get("aria-current") == "page":
                self.current_links.append(attrs["href"])
        if tag in ("script", "img") and attrs.get("src", "").startswith("/"):
            self.assets.add(attrs["src"])
        if tag == "link" and attrs.get("href", "").startswith("/"):
            self.assets.add(attrs["href"])
        if tag == "time" and attrs.get("datetime"):
            self.times.append(attrs["datetime"])


def documents():
    result = {}
    for path in sorted(DOCS.rglob("*.mdx")):
        slug = path.relative_to(DOCS).with_suffix("").as_posix()
        slug = "" if slug == "index" else slug.removesuffix("/index")
        route = "/docs" + ("/" + slug if slug else "")
        text = path.read_text()
        frontmatter = text.split("---", 2)[1]
        title = re.search(r"^title: (.+)$", frontmatter, re.M).group(1)
        day = re.search(r"^lastUpdated: (\d{4}-\d{2}-\d{2})$", frontmatter, re.M)
        if not day:
            raise ValueError(f"{path}: missing lastUpdated")
        datetime.strptime(day.group(1), "%Y-%m-%d")
        result[route] = {"title": title, "date": day.group(1)}
    return result


def learn_documents():
    """Read authored lesson slugs, independently of generated route output."""
    text = (SITE / "app/lib/learn.ts").read_text()
    result = {"/learn": {"title": "Learn Vestry"}}
    for match in re.finditer(r'\bslug"?\s*:\s*"([^"\n]+)"', text):
        titles = re.findall(r'\btitle"?\s*:\s*"([^"\n]+)"', text[: match.start()])
        route = "/learn/" + match.group(1)
        if not titles or route in result:
            raise ValueError(f"Invalid or duplicate Learn lesson: {route}")
        result[route] = {"title": titles[-1]}
    return result


def static_check(docs):
    pages, errors, assets = {}, [], set()
    lessons = learn_documents()
    for route, doc in (docs | lessons).items():
        path = BUILD / route.lstrip("/") / "index.html"
        if not path.is_file():
            errors.append([route, "missing built HTML"])
            continue
        content = path.read_text()
        page = pages[route] = Page(content)
        assets.update(page.assets)
        editorial_dates = {
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            .astimezone(ZoneInfo("Asia/Hong_Kong"))
            .date()
            .isoformat()
            for value in page.times
        }
        if route in docs and doc["date"] not in editorial_dates:
            errors.append([route, "footer date does not match editorial date"])
        if route not in page.current_links:
            errors.append([route, "missing current-page navigation semantics"])
    links = 0
    for route, page in pages.items():
        for href in page.links:
            parsed = urlsplit(href)
            if parsed.scheme or parsed.netloc:
                continue
            target = parsed.path.rstrip("/") or route
            if not target.startswith(("/docs", "/learn")):
                continue
            links += 1
            if target not in pages:
                errors.append([route, href, "missing route"])
            elif parsed.fragment and unquote(parsed.fragment) not in pages[target].ids:
                errors.append([route, href, "missing anchor"])
    for asset in assets:
        if not (BUILD / urlsplit(asset).path.lstrip("/")).is_file():
            errors.append([asset, "missing built asset"])
    for path in DOCS.rglob("meta.json"):
        entries = json.loads(path.read_text()).get("pages", [])
        explicit = {
            item for item in entries if not item.startswith(("---", "[", "!", "..."))
        }
        for item in explicit:
            if (
                not (path.parent / item).is_dir()
                and not (path.parent / (item + ".mdx")).is_file()
            ):
                errors.append(
                    [str(path.relative_to(SITE)), item, "missing sidebar target"]
                )
        if "..." not in entries:
            for child in path.parent.iterdir():
                key = child.stem if child.suffix == ".mdx" else child.name
                if (child.suffix == ".mdx" or child.is_dir()) and key not in explicit:
                    errors.append(
                        [str(child.relative_to(SITE)), "not listed in sidebar"]
                    )
    return {
        "mode": "built",
        "docs_pages": len(docs),
        "learn_pages": len(lessons),
        "rendered_internal_links": links,
        "assets": len(assets),
        "editorial_dates": len(docs),
        "errors": errors,
    }


def http_check(docs, base, compare):
    context = ssl.create_default_context()
    # Respect an explicitly configured system CA bundle without disabling TLS checks.
    queries = {
        "AI access and sign-in": "/docs/models-and-usage/ai-access",
        "Gmail": "/docs/vestry-intelligence/gmail",
        "Messages on Mac": "/docs/vestry-intelligence/messages",
        "PDF documents": "/docs/vestry-intelligence/pdf",
        "Spreadsheets": "/docs/vestry-intelligence/spreadsheets",
        "Approval modes": "/docs/vestry-intelligence/approval-modes",
        "Analysis files": "/docs/vestry-intelligence/analysis-files",
        "Notifications": "/docs/account-and-app/notifications",
        "Projected monthly spending": "/docs/ledger/accounts/account-details",
        "Plan and usage": "/docs/models-and-usage/plan-usage",
        "Life-cycle consumption": "/docs/vestry-intelligence/skills",
        "Organization history": "/docs/vestry-intelligence/memory",
        "Your first financial review": "/docs/getting-started/first-review",
        "Data and history lifecycles": "/docs/reference/data-and-history",
        "Keyboard shortcuts": "/docs/reference/keyboard-shortcuts",
        "Search Vestry and the documentation": "/docs/reference/search",
        "Feedback and support": "/docs/account-and-app/feedback-and-support",
        "Troubleshoot AI features": "/docs/models-and-usage/troubleshooting",
        "Web research and public links": "/docs/vestry-intelligence/web-research",
        "Compare financial metrics": "/docs/reference/financial-metric-scopes",
        "Review a completed month": "/docs/getting-started/month-end-review",
        "Review statements and reconcile records": "/docs/vestry-intelligence/statement-review",
        "Explore a category budget": "/docs/ledger/budgeting/category-forecasts",
        "Set up your workspace": "/docs/getting-started/setup",
    }
    paths = list(docs)
    lessons = learn_documents()
    paths += list(lessons)
    paths += ["/llms.mdx" + route + "/content.md" for route in docs]
    paths += ["/og" + route + "/image.webp" for route in docs]
    paths += ["/", "/llms.txt", "/llms-full.txt", "/beta"]
    paths += ["/api/search?query=" + quote(query) for query in queries]
    missing = [
        "/not-a-vestry-page",
        "/docs/not-a-vestry-page",
        "/learn/not-a-vestry-lesson",
        "/llms.mdx/docs/not-a-vestry-page/content.md",
        "/llms.mdx/docs/vestry-intelligence/approval-modes/not-content.md",
        "/og/docs/vestry-intelligence/approval-modes/not-image.webp",
    ]
    paths += missing
    assets = set()
    for route in docs | lessons:
        path = BUILD / route.lstrip("/") / "index.html"
        if path.is_file():
            assets.update(Page(path.read_text()).assets)
    paths += sorted(assets)

    def fetch(path):
        try:
            request = Request(
                base.rstrip("/") + path,
                headers={"User-Agent": "Vestry-Docs-Validation"},
            )
            with urlopen(request, timeout=45, context=context) as response:
                body = response.read()
                return (
                    path,
                    {
                        "status": response.status,
                        "type": response.headers.get("Content-Type", ""),
                        "url": response.geturl(),
                        "sha256": sha256(body).hexdigest(),
                    },
                    body,
                )
        except HTTPError as error:
            return path, {"status": error.code, "url": error.geturl()}, error.read()
        except Exception as error:
            return path, {"error": str(error)}, b""

    with ThreadPoolExecutor(max_workers=6) as pool:
        fetched = list(pool.map(fetch, dict.fromkeys(paths)))
    rows = {path: row for path, row, _ in fetched}
    bodies = {path: body for path, _, body in fetched}
    errors = []
    for path, row, body in fetched:
        expected = 404 if path in missing else 200
        if row.get("status") != expected:
            errors.append([path, f"expected {expected}", row])
        elif expected == 200:
            if urlsplit(row["url"]).netloc != urlsplit(base).netloc:
                errors.append([path, "redirected to a different host", row["url"]])
            if path.startswith("/llms.mdx") and (
                not body.startswith(b"# ") or "text/markdown" not in row.get("type", "")
            ):
                errors.append([path, "invalid Markdown export"])
            if path.startswith("/og/") and (
                body[:4] != b"RIFF" or body[8:12] != b"WEBP"
            ):
                errors.append([path, "invalid WebP preview image"])
    for route, doc in docs.items():
        path = "/llms.mdx" + route + "/content.md"
        if not bodies[path].decode(errors="replace").startswith("# " + doc["title"]):
            errors.append([path, "wrong exported document"])
    for route in lessons:
        if b"vestry-learn-body" not in bodies[route]:
            errors.append([route, "missing rendered Learn lesson"])
    for query, target in queries.items():
        path = "/api/search?query=" + quote(query)
        try:
            payload = json.loads(bodies[path])
            if not isinstance(payload, list) or target not in bodies[path].decode():
                errors.append([path, "expected search target missing", target])
        except (ValueError, UnicodeDecodeError):
            errors.append([path, "invalid search JSON"])
    for route in docs:
        if (
            route.encode() not in bodies["/llms.txt"]
            or route.encode() not in bodies["/llms-full.txt"]
        ):
            errors.append([route, "missing from LLM index/full export"])
    if not rows["/"].get("url", "").rstrip("/").endswith("/docs"):
        errors.append(["/", "root did not redirect to Docs"])
    if compare:
        reference = json.loads(Path(compare).read_text())["responses"]
        for path, row in rows.items():
            if (path.startswith("/llms") or path in assets) and row.get(
                "sha256"
            ) != reference.get(path, {}).get("sha256"):
                errors.append([path, "content differs from validated local build"])
    return {
        "mode": "http",
        "base": base,
        "docs_pages": len(docs),
        "learn_pages": len(lessons),
        "markdown_exports": len(docs),
        "preview_images": len(docs),
        "search_queries": len(queries),
        "assets": len(assets),
        "negative_status_checks": len(missing),
        "requests": len(fetched),
        "errors": errors,
        "responses": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url")
    parser.add_argument(
        "--compare", help="Compare export/asset hashes with an earlier HTTP report"
    )
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    docs = documents()
    result = (
        http_check(docs, args.base_url, args.compare)
        if args.base_url
        else static_check(docs)
    )
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n")
    print(
        json.dumps(
            {key: value for key, value in result.items() if key != "responses"},
            indent=2,
        )
    )
    raise SystemExit(bool(result["errors"]))


if __name__ == "__main__":
    main()
