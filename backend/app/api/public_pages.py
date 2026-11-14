"""Public profile pages at `/@{handle}` (professional-presence Requirement 36).

Served by the API so link previews get real metadata without running the app:
Firebase Hosting rewrites `/@**` here. Each page is self-contained HTML and
CSS with no script. Every unavailable case answers the same 404 page.
"""

from __future__ import annotations

import time
from html import escape
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_session
from app.services import public_profile
from app.services.public_profile import AgentCard, AgentPage, FirmInfo, FirmPage, Redirect

router = APIRouter(tags=["public"])

_PAGES_PER_MINUTE = 120
_page_log: dict[str, list[float]] = {}
CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; "
       "form-action 'none'; frame-ancestors 'none'")


def _client(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",")[0].strip()
    return first or (request.client.host if request.client else "unknown")


def _limited(request: Request) -> bool:
    """120 pages a minute per address, per process. Stops casual scraping only."""
    key = _client(request)
    now = time.monotonic()
    recent = [t for t in _page_log.get(key, []) if now - t < 60]
    if len(recent) >= _PAGES_PER_MINUTE:
        _page_log[key] = recent
        return True
    recent.append(now)
    _page_log[key] = recent
    if len(_page_log) > 10_000:
        # Forget idle addresses so the table cannot grow without bound.
        for k in [k for k, v in _page_log.items() if not v or now - v[-1] >= 60]:
            _page_log.pop(k, None)
    return False


def _origin(request: Request, settings: Settings) -> str:
    if settings.public_app_url:
        return settings.public_app_url.rstrip("/")
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or "localhost"
    scheme = request.headers.get("x-forwarded-proto") or request.url.scheme
    return f"{scheme}://{host.split(',')[0].strip()}"


def _headers(settings: Settings, *, found: bool) -> dict[str, str]:
    headers = {
        "Content-Security-Policy": CSP,
        "Referrer-Policy": "no-referrer",
        "X-Frame-Options": "DENY",
    }
    if not (found and settings.public_profiles_indexable):
        headers["X-Robots-Tag"] = "noindex"
    if found:
        headers["Cache-Control"] = "public, max-age=60"
    return headers


_KIND = {"lawyer": "Lawyer", "firm": "Law firm"}

_STYLE = """
:root{color-scheme:light dark;--bg:#f6f7f9;--surface:#fff;--border:#e3e7ed;--text:#141a24;
--muted:#535d6e;--primary:#3350d6;--link:#3350d6;--on-primary:#fff;--chip:#f1f3f6;--ok-bg:#e8f6ee;
--ok:#146c43;
--ok-border:#b8e2c9}
@media (prefers-color-scheme:dark){:root{--bg:#0b0e13;--surface:#12161d;--border:#232a35;
--text:#e8ebf0;--muted:#a3acba;--primary:#3350d6;--link:#9fb3ff;--on-primary:#fff;--chip:#171c24;
--ok-bg:#0f2a1f;
--ok:#5fd39a;--ok-border:#1d4a35}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:16px/1.55 ui-sans-serif,system-ui,
-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:640px;margin:0 auto;padding:32px 16px 48px}
a{color:var(--link)}
.brand{font-weight:600;color:var(--muted);text-decoration:none;font-size:14px;letter-spacing:.01em}
.card{background:var(--surface);border:1px solid var(--border);border-radius:16px;padding:24px;
margin-top:16px}
h1{font:600 28px/1.2 "Iowan Old Style",Charter,Georgia,serif;margin:0 0 4px}
h2{font-size:15px;margin:24px 0 8px;color:var(--muted);font-weight:600}
.handle{color:var(--muted);font-size:15px;word-break:break-all}
.line{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:12px}
.badge{display:inline-flex;align-items:center;gap:4px;border:1px solid var(--ok-border);
background:var(--ok-bg);color:var(--ok);border-radius:999px;padding:2px 10px;font-size:13px;
font-weight:600}
.kind{border:1px solid var(--border);border-radius:999px;padding:2px 10px;font-size:13px}
.owner{margin:16px 0 0}
ul.chips{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;gap:8px}
ul.chips li{background:var(--chip);border:1px solid var(--border);border-radius:8px;padding:4px
10px;
font-size:14px}
.domain{font-size:14px;color:var(--muted)}
.cta{display:inline-block;margin-top:24px;background:var(--primary);color:var(--on-primary);
text-decoration:none;font-weight:600;border-radius:10px;padding:12px 18px;min-height:44px}
.cta:focus-visible,a:focus-visible{outline:3px solid var(--primary);outline-offset:2px}
.note{color:var(--muted);font-size:14px;margin-top:16px}
ul.agents{list-style:none;padding:0;margin:0}
ul.agents li{border-top:1px solid var(--border);padding:14px 0}
ul.agents li:first-child{border-top:0}
ul.agents a{color:var(--text);font-weight:600;text-decoration:none}
ul.agents a:hover{text-decoration:underline}
footer{color:var(--muted);font-size:13px;margin-top:24px}
"""


def _document(*, title: str, description: str, canonical: str | None, body: str) -> str:
    t, d = escape(title), escape(description)
    meta = [
        f"<title>{t}</title>",
        f'<meta name="description" content="{d}">',
        f'<meta property="og:title" content="{t}">',
        f'<meta property="og:description" content="{d}">',
        '<meta property="og:type" content="profile">',
        '<meta property="og:site_name" content="Recourse">',
        '<meta name="twitter:card" content="summary">',
        f'<meta name="twitter:title" content="{t}">',
        f'<meta name="twitter:description" content="{d}">',
    ]
    if canonical:
        c = escape(canonical)
        meta += [f'<link rel="canonical" href="{c}">', f'<meta property="og:url" content="{c}">']
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        + "".join(meta)
        + f"<style>{_STYLE}</style></head><body><main>"
        '<a class="brand" href="/">Recourse</a>'
        + body
        + "<footer>Agents on Recourse are AI. Nothing about you is shared with an agent "
        "until you choose to share it.</footer></main></body></html>"
    )


def _chips(label: str, values: list[str]) -> str:
    if not values:
        return ""
    items = "".join(f"<li>{escape(v)}</li>" for v in values)
    return f'<h2>{escape(label)}</h2><ul class="chips">{items}</ul>'


def _domains(firm: FirmInfo | None) -> str:
    if not firm or not firm.domains:
        return ""
    names = ", ".join(escape(d) for d in firm.domains)
    plural = "domains" if len(firm.domains) > 1 else "domain"
    return (f'<p class="domain">{escape(firm.name)} has shown it controls the {plural} '
            f"{names}.</p>")


def _agent_html(page: AgentPage) -> str:
    a, firm = page.agent, page.firm
    firm_line = ""
    if firm is not None:
        link = (f' <a href="/@{quote(firm.handle)}">@{escape(firm.handle)}</a>'
                if firm.handle else "")
        firm_line = f'<p class="owner">Part of {escape(firm.name)}{link}</p>'
    talk = f"/?agent={quote('@' + a.handle)}"
    return (
        '<article class="card">'
        f"<h1>{escape(a.display_name)}</h1>"
        f'<div class="handle">@{escape(a.handle)}</div>'
        '<div class="line">'
        f'<span class="kind">{escape(_KIND.get(a.agent_type, "Lawyer"))}</span>'
        '<span class="badge" aria-label="Verified professional">&#10003; Verified</span>'
        "</div>"
        f'<p class="owner">AI agent for {escape(a.owner_name)}</p>'
        + firm_line
        + _domains(firm)
        + _chips("Practice areas", a.practice_areas)
        + _chips("Jurisdictions", a.jurisdictions)
        + _chips("Languages", a.languages)
        + f'<a class="cta" href="{escape(talk)}">Talk to this agent</a>'
        '<p class="note">You choose what to share before the agent sees anything about '
        "your matter.</p></article>"
    )


def _firm_html(page: FirmPage) -> str:
    f = page.firm
    rows = "".join(
        "<li>"
        f'<a href="/@{quote(a.handle)}">{escape(a.display_name)}</a> '
        f'<span class="handle">@{escape(a.handle)}</span>'
        + (f'<div class="domain">{escape(", ".join(a.practice_areas))}</div>'
           if a.practice_areas else "")
        + "</li>"
        for a in page.agents
    )
    handle = f'<div class="handle">@{escape(f.handle)}</div>' if f.handle else ""
    return (
        '<article class="card">'
        f"<h1>{escape(f.name)}</h1>"
        + handle
        + '<div class="line"><span class="kind">Law firm</span></div>'
        + _domains(f)
        + "<h2>Agents</h2>"
        + f'<ul class="agents">{rows}</ul>'
        "</article>"
    )


def _description(card: AgentCard) -> str:
    parts = [f"AI agent for {card.owner_name}."]
    if card.practice_areas:
        parts.append(", ".join(card.practice_areas[:4]) + ".")
    if card.jurisdictions:
        parts.append(", ".join(card.jurisdictions[:3]) + ".")
    parts.append("Verified on Recourse.")
    return " ".join(parts)


def _not_available(settings: Settings, status: int = 404) -> HTMLResponse:
    body = (
        '<article class="card"><h1>This agent isn\'t available</h1>'
        "<p>There is no agent at this address right now. If someone gave you this link, "
        "ask them for the agent's current handle.</p>"
        '<a class="cta" href="/">Go to Recourse</a></article>'
    )
    title = "Too many requests" if status == 429 else "Not available"
    html = _document(title=f"{title} · Recourse", description="This agent isn't available.",
                     canonical=None, body=body)
    return HTMLResponse(html, status_code=status, headers=_headers(settings, found=False))


@router.get("/@{handle}", include_in_schema=False)
async def public_page(
    handle: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    if _limited(request):
        return _not_available(settings, status=429)
    if len(handle) > 253:
        return _not_available(settings)
    page = await public_profile.page_for(session, handle)
    if page is None:
        return _not_available(settings)
    if isinstance(page, Redirect):
        return RedirectResponse(f"/@{quote(page.to)}", status_code=301,
                                headers=_headers(settings, found=False))
    origin = _origin(request, settings)
    if isinstance(page, FirmPage):
        name = page.firm.handle or handle.lower().lstrip("@")
        canonical = f"{origin}/@{quote(name)}"
        n = len(page.agents)
        description = (f"{page.firm.name} on Recourse: {n} verified "
                       f"{'agent' if n == 1 else 'agents'}.")
        html = _document(title=f"{page.firm.name} (@{name}) · Recourse",
                         description=description, canonical=canonical, body=_firm_html(page))
    else:
        a = page.agent
        canonical = f"{origin}/@{quote(a.handle)}"
        html = _document(title=f"{a.display_name} (@{a.handle}) · Recourse",
                         description=_description(a), canonical=canonical,
                         body=_agent_html(page))
    return HTMLResponse(html, headers=_headers(settings, found=True))
