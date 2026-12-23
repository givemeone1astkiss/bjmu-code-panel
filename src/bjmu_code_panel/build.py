"""Build the self-contained browser page from the packaged frontend."""

import base64
from pathlib import Path

from .panel_paths import PACKAGE

WEB = PACKAGE / "web"
STYLES = (
    "base",
    "components",
    "responsive",
    "material",
    "compact",
    "matrix",
    "owners",
    "telemetry",
    "cluster",
    "projects",
    "assets",
    "documents",
)
SCRIPTS = (
    "icons",
    "data",
    "projects",
    "reports",
    "app",
    "detail",
    "live",
    "owners",
    "overview",
    "cluster",
    "resources",
    "assets",
    "documents",
    "events",
)


def render(port: int) -> str:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    font = base64.b64encode((WEB / "fonts/inter.woff2").read_bytes()).decode("ascii")
    css = (
        "@font-face{font-family:Inter;font-style:normal;font-weight:100 900;"
        f"font-display:swap;src:url(data:font/woff2;base64,{font}) format('woff2')}}\n"
    )
    css += "\n".join(
        (WEB / "styles" / f"{name}.css").read_text(encoding="utf-8") for name in STYLES
    )
    html = html.replace("<!--CSS-->", css)
    for name in SCRIPTS:
        placeholder = f"<!--{name.upper()}-->"
        if html.count(placeholder) != 1:
            raise ValueError(f"Missing or duplicate script placeholder for {name}")
        html = html.replace(
            placeholder, (WEB / "scripts" / f"{name}.js").read_text(encoding="utf-8")
        )
    return html.replace("<!--PORT-->", str(port))


def build(port: int, target: Path) -> None:
    page = render(port)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".tmp")
    temp.write_text(page, encoding="utf-8")
    temp.replace(target)
