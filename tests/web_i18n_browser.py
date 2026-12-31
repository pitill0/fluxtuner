# SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
"""Real Chromium acceptance checks; run separately from the default pytest suite."""

import io
import json
import os
import re
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import wave
from contextlib import closing, contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import httpx
from playwright.sync_api import Error, TimeoutError, expect, sync_playwright

LOCALES = (
    "en",
    "es",
    "ca",
    "fr",
    "de",
    "zh-CN",
    "zh-TW",
    "ko",
    "ja",
    "gl",
    "eu",
    "it",
    "pl",
    "ru",
)
SELECTOR = "[data-language-select]"
USER = "[data-auth-user]"
MENU = "[data-nav-toggle]"
HEADER = "[data-app-header]"


def wait_for_predicate(page, expression, *, arg=None, timeout=30000):
    """Poll a test predicate without wait_for_function's string compilation.

    Keep the page CSP intact; evaluate each predicate via the browser test API.
    Only a document transition is retryable. Other evaluation errors propagate.
    """
    deadline = time.monotonic() + timeout / 1000
    while time.monotonic() < deadline:
        try:
            result = page.evaluate(expression, arg)
        except Error as exc:
            if "Execution context was destroyed" not in str(exc):
                raise
            result = False
        if time.monotonic() >= deadline:
            break
        if result:
            return
        page.wait_for_timeout(min(25, max(0, (deadline - time.monotonic()) * 1000)))
    raise TimeoutError("Test predicate did not become true before its timeout")


def wait_for_server(url, process):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Development server exited")
        try:
            if httpx.get(f"{url}/api/health", timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    raise RuntimeError("Development server did not become ready")


def set_mobile_menu(page, opened):
    """Use semantic menu state rather than transient layout geometry."""
    assert page.evaluate('matchMedia("(max-width: 58rem)").matches')
    toggle = page.locator(MENU)
    expect(toggle).to_be_visible()

    desired = str(opened).lower()
    current = toggle.get_attribute("aria-expanded")
    assert current in ("true", "false"), current

    if current != desired:
        toggle.click()

    expect(toggle).to_have_attribute("aria-expanded", desired)
    expect(page.locator(HEADER)).to_have_attribute("data-mobile-menu-open", desired)

    selector = page.locator(SELECTOR)
    if opened:
        expect(selector).to_be_visible()
    else:
        expect(selector).not_to_be_visible()


def select_language(page, language, authenticated):
    selector = page.locator(SELECTOR)
    if authenticated:
        set_mobile_menu(page, True)
    expect(selector).to_be_visible()
    assert selector.evaluate("node => parseFloat(getComputedStyle(node).fontSize)") >= 16
    selector.select_option(language)
    expect(page.locator("html")).to_have_attribute("lang", language)
    expect(selector).to_have_value(language)
    if authenticated:
        set_mobile_menu(page, False)


def geometry(page, authenticated):
    header = page.locator(HEADER).bounding_box()
    assert header is not None
    assert header["height"] <= 120, header
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if not authenticated:
        return None
    menu = page.locator(MENU).bounding_box()
    theme = page.locator("[data-theme-toggle]").bounding_box()
    assert menu is not None and theme is not None
    assert abs(menu["y"] + menu["height"] / 2 - theme["y"] - theme["height"] / 2) <= 3
    assert 0 <= header["x"] + header["width"] - menu["x"] - menu["width"] <= 20
    return menu["x"], menu["y"]


def check_mobile(page, authenticated):
    if authenticated:
        expect(page.locator(USER)).to_be_visible()
    else:
        expect(page.locator(USER)).not_to_be_visible()
    for width in (320, 375, 600):
        page.set_viewport_size({"width": width, "height": 740})
        positions = []
        for language in LOCALES:
            select_language(page, language, authenticated)
            positions.append(geometry(page, authenticated))
        if authenticated:
            first = positions[0]
            assert first is not None
            assert all(
                point is not None
                and max(abs(a - b) for a, b in zip(first, point, strict=True)) <= 2
                for point in positions
            ), positions
        print(f"PASS: {width}px, authenticated={authenticated}, {len(LOCALES)} locales")


def check_dashboard_geometry(page):
    """Cover desktop widths immediately above the sidebar breakpoint."""
    widths = (929, 930, 935, 940, 948, 960, 1024, 1280)
    page.set_viewport_size({"width": 1024, "height": 800})
    expect(page.locator("[data-dashboard-panel]")).to_be_visible()
    expect(page.locator("[data-dashboard-user-metrics] .dashboard-metric")).to_have_count(4)
    expect(page.locator("[data-dashboard-admin-metrics] .dashboard-metric")).to_have_count(6)

    for language in LOCALES:
        selector = page.locator(SELECTOR)
        expect(selector).to_be_visible()
        selector.select_option(language)
        expect(page.locator("html")).to_have_attribute("lang", language)
        for width in widths:
            page.set_viewport_size({"width": width, "height": 800})
            overflow = page.evaluate("""() => {
                const panel = document.querySelector(".dashboard-panel");
                const box = panel.getBoundingClientRect();
                const nodes = [...panel.querySelectorAll(
                    ".dashboard-grid,.dashboard-sections,.dashboard-card,"
                    + ".dashboard-metric,.panel-heading"
                )].filter(node => node.getClientRects().length);
                return {
                    page: document.documentElement.scrollWidth - innerWidth,
                    panel: Math.round(Math.max(
                        0, ...nodes.map(node =>
                            node.getBoundingClientRect().right - box.right)
                    )),
                    internal: Math.max(
                        0, ...nodes.map(node => node.scrollWidth - node.clientWidth)
                    ),
                };
            }""")
            assert max(overflow.values()) <= 1, (language, width, overflow)

    print(f"PASS: dashboard geometry, {len(widths) * len(LOCALES)} cases")


def check_viewport_transitions(page):
    """Exercise desktop-to-mobile transitions without visibility races."""
    cases = (
        (1280, 375, "es"),
        (1024, 320, "ru"),
        (929, 600, "de"),
        (940, 375, "en"),
    )

    for _ in range(5):
        for desktop, mobile, language in cases:
            page.set_viewport_size({"width": desktop, "height": 800})
            expect(page.locator(SELECTOR)).to_be_visible()
            page.set_viewport_size({"width": mobile, "height": 740})
            select_language(page, language, True)

    print(f"PASS: {len(cases) * 5} desktop-to-mobile transitions")


def check_cached_switches(page):
    page.locator(MENU).click()
    selector = page.locator(SELECTOR)
    expect(selector).to_be_visible()
    expect(page.locator("[data-dashboard-user-metrics] .dashboard-metric")).to_have_count(4)
    requests = []

    def record(request):
        if "/locales/" in request.url:
            requests.append(request)

    page.on("request", record)
    try:
        for language in (*LOCALES[1:], "en"):
            selector.select_option(language)
            expect(page.locator("html")).to_have_attribute("lang", language)
    finally:
        page.remove_listener("request", record)
    assert not requests, [request.url for request in requests]
    page.locator(MENU).click()
    print(f"PASS: {len(LOCALES)} cached language switches without network requests")


def check_catalog_warmup(browser, url):
    """Warm catalogs independently of the DOM translation bootstrap."""
    cases = (
        ("es-ES", None, "es"),
        ("ru-RU", None, "ru"),
        ("en-US", "ru", "ru"),
        ("en-US", None, "en"),
        ("zh-Hant-HK", None, "zh-TW"),
    )

    for preference, saved, selected in cases:
        context = browser.new_context(locale=preference)
        try:
            if saved:
                context.add_init_script(f"localStorage.setItem('fluxtuner.language', '{saved}')")

            page = context.new_page()
            requests = []
            responses = []
            errors = []

            page.on("pageerror", lambda error, errors=errors: errors.append(str(error)))
            page.on(
                "request",
                lambda request, requests=requests: (
                    requests.append(request.url) if "/locales/" in request.url else None
                ),
            )
            page.on(
                "response",
                lambda response, responses=responses: (
                    responses.append(response.url)
                    if "/locales/" in response.url and response.ok
                    else None
                ),
            )

            page.route("**/app.js", lambda route: route.abort())
            page.route("**/js/i18n-early.js", lambda route: route.abort())

            expected = {"en.json", f"{selected}.json"}

            page.goto(url)

            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if {item.rsplit("/", 1)[-1] for item in responses} == expected:
                    break
                page.wait_for_timeout(50)

            actual = [item.rsplit("/", 1)[-1] for item in requests]

            assert set(actual) == expected, (preference, saved, actual)
            assert len(actual) == len(expected), actual
            assert {item.rsplit("/", 1)[-1] for item in responses} == expected, responses

            expect(page.locator("html")).to_have_attribute("lang", "en")
            expect(page.locator("[data-login-submit]")).to_have_text("Login")

            assert not errors, errors
            assert all("/static/build/" in item for item in requests), requests

            print(f"PASS: independent warmup, {preference}, saved={saved}")
        finally:
            context.close()


def check_early_and_fallback(browser, url):
    # Block only the application entry point: the independent bootstrap must
    # still translate the actual HTML with the preferred catalog.
    context = browser.new_context(locale="es-ES")
    try:
        page = context.new_page()
        page.route("**/app.js", lambda route: route.abort())
        page.route("**/locales/en.json", lambda route: route.abort())
        page.goto(url)
        expect(page.locator("html")).to_have_attribute("lang", "es")
        expect(page.locator("[data-login-submit]")).not_to_have_text("Login")
    finally:
        context.close()
    context = browser.new_context(locale="es-ES")
    try:
        page = context.new_page()
        page.route("**/locales/es.json", lambda route: route.abort())
        page.goto(url)
        expect(page.locator("html")).to_have_attribute("lang", "en")
        expect(page.locator(SELECTOR)).to_have_value("en")
    finally:
        context.close()
    print("PASS: independent early bootstrap, missing English and missing preferred catalog")


def check_catalog_retry(browser, url, *, recover_on_online=False):
    context = browser.new_context(locale="es-ES")
    failure_limit = 2 if recover_on_online else 1
    try:
        page = context.new_page()
        page.add_init_script(
            """(() => {
            const original = window.fetch.bind(window);
            window.auditSpanishRequests = 0;
            window.auditSpanishFailures = 0;
            window.fetch = (input, options) => {
                if (new URL(input instanceof Request ? input.url : input, location.href)
                    .pathname.endsWith('/locales/es.json')) {
                    window.auditSpanishRequests += 1;
                    if (window.auditSpanishRequests <= AUDIT_FAILURE_LIMIT) {
                        window.auditSpanishFailures += 1;
                        return Promise.reject(new Error('Synthetic transient catalog failure'));
                    }
                }
                return original(input, options);
            };
        })();""".replace("AUDIT_FAILURE_LIMIT", str(failure_limit))
        )
        page.goto(url)
        assert page.evaluate("typeof window.auditSpanishRequests") == "number", (
            "Catalog fault injector was not installed"
        )
        wait_for_predicate(
            page,
            "limit => window.auditSpanishFailures === limit",
            arg=failure_limit,
            timeout=10000,
        )
        if recover_on_online:
            expect(page.locator("html")).to_have_attribute("lang", "en")
            page.evaluate("""() => {
                window.dispatchEvent(new Event('online'));
                window.dispatchEvent(new Event('online'));
            }""")
        expect(page.locator("html")).to_have_attribute("lang", "es", timeout=10000)
        expect(page.locator(SELECTOR)).to_have_value("es")
        counters = page.evaluate("""() => ({
            attempts: window.auditSpanishRequests, failures: window.auditSpanishFailures
        })""")
        print(f"Catalog retry counters: {counters}", flush=True)
        assert counters == {"attempts": failure_limit + 1, "failures": failure_limit}, counters
        assert page.evaluate("localStorage.getItem('fluxtuner.language')") is None
        if recover_on_online:
            print(
                "PASS: preferred catalog recovers on connectivity event after timer retry",
                flush=True,
            )
        else:
            print("PASS: transient preferred catalog failure recovers automatically", flush=True)
    finally:
        context.close()


def run_resilience_browser(url):
    with sync_playwright() as playwright:
        executable = os.environ.get("FLUXTUNER_TEST_CHROMIUM")
        browser = playwright.chromium.launch(executable_path=executable)
        try:
            check_csp_enforcement(browser, url)
            check_catalog_retry(browser, url)
            check_catalog_retry(browser, url, recover_on_online=True)
        finally:
            browser.close()


def check_portability_errors(page):
    page.set_viewport_size({"width": 375, "height": 740})
    select_language(page, "es", True)
    page.locator(MENU).click()
    page.locator('[data-nav-group-toggle="actions"]').click()
    page.locator("[data-nav-manage-subscriptions]").click()
    expect(page.locator("[data-subscriptions-dialog]")).to_be_visible()
    field = page.locator("[data-subscriptions-url]")
    message = page.locator("[data-subscriptions-message]")
    field.fill("ftp://example.invalid/list.m3u")
    page.locator("[data-subscriptions-add]").click()
    expect(message).to_have_text("Se requiere una URL HTTP o HTTPS válida.")
    page.locator("[data-subscriptions-close]").click()
    expect(page.locator("[data-subscriptions-dialog]")).not_to_be_visible()

    page.locator(MENU).click()
    page.locator('[data-nav-group-toggle="actions"]').click()
    page.locator("[data-nav-station-import]").click()
    expect(page.locator("[data-station-import-url]")).to_be_visible()

    def unreachable(route):
        route.fulfill(
            status=502,
            json={"detail": "Could not retrieve the remote collection."},
        )

    endpoint = "**/api/stations/import/remote*"
    page.route(endpoint, unreachable)
    try:
        page.locator("[data-station-import-url]").fill("https://example.invalid/list.m3u")
        page.locator("[data-station-import-preview-button]").click()
        expect(page.locator("[data-station-import-message]")).to_have_text(
            "No se ha podido obtener la colección remota."
        )
    finally:
        page.unroute(endpoint, unreachable)
    page.locator("[data-station-import-cancel]").click()
    assert page.locator("[data-player-bar]").get_attribute("aria-live") is None
    expect(page.locator("[data-player-status]")).to_have_attribute("aria-live", "polite")
    print("PASS: translated subscription and import errors; live region scoped to status")


def check_csp_enforcement(browser, url):
    """Verify strict CSP enforcement without weakening media playback."""
    context = browser.new_context(locale="en-US")
    violations = []
    errors = []
    external_requests = []

    try:
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))

        def record_violation(_source, event):
            violations.append(event)

        page.expose_binding("auditRecordViolation", record_violation)

        external_url = "https://csp-control.invalid/audit.svg"

        def external_image(route):
            external_requests.append(route.request.url)
            route.fulfill(
                status=200,
                content_type="image/svg+xml",
                body=('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"/>'),
            )

        page.route(external_url, external_image)

        response = page.goto(url)
        assert response is not None
        assert response.ok

        policy = response.headers["content-security-policy"]
        directives = {
            part.strip().split()[0]: part.strip().split()[1:]
            for part in policy.split(";")
            if part.strip()
        }

        assert directives["script-src"] == ["'self'"]
        assert directives["style-src"] == ["'self'"]
        assert directives["img-src"] == ["'self'"]
        assert directives["font-src"] == ["'self'"]
        assert directives["media-src"] == ["'self'", "blob:", "http:", "https:"]

        expect(page.locator("[data-login-submit]")).to_be_enabled()

        page.evaluate("""() => {
            document.addEventListener(
                "securitypolicyviolation",
                event => {
                    void window.auditRecordViolation({
                        directive: event.effectiveDirective,
                        blocked: event.blockedURI,
                        disposition: event.disposition
                    });
                }
            );
        }""")

        page.evaluate("""async () => {
            await window.auditRecordViolation({
                directive: "binding-probe"
            });
        }""")

        assert violations == [{"directive": "binding-probe"}], violations
        violations.clear()

        result = page.evaluate(
            """async external => {
            const svg = '<svg xmlns="http://www.w3.org/2000/svg" '
                + 'width="16" height="16"/>';

            function imageResult(src) {
                return new Promise(resolve => {
                    const image = new Image();

                    const timer = setTimeout(
                        () => finish(false, true),
                        5000
                    );

                    function finish(loaded, timedOut = false) {
                        clearTimeout(timer);

                        const result = {
                            loaded,
                            timedOut,
                            width: image.naturalWidth
                        };

                        image.onload = null;
                        image.onerror = null;
                        image.remove();

                        resolve(result);
                    }

                    image.onload = () => finish(true);
                    image.onerror = () => finish(false);

                    document.body.append(image);
                    image.src = src;
                });
            }

            const style = document.createElement("style");
            style.textContent =
                "#audit-style-block { opacity: 0.123 }";
            document.head.append(style);

            const block = document.createElement("div");
            block.id = "audit-style-block";
            document.body.append(block);

            const attribute = document.createElement("div");
            attribute.setAttribute("style", "opacity: 0.456");
            document.body.append(attribute);

            const cssom = document.createElement("div");
            cssom.style.opacity = "0.789";
            cssom.style.setProperty("--audit-distance", "-120px");
            document.body.append(cssom);

            const objectUrl = URL.createObjectURL(
                new Blob([svg], {type: "image/svg+xml"})
            );

            try {
                const images = await Promise.all([
                    imageResult(external),
                    imageResult(
                        "data:image/svg+xml," + encodeURIComponent(svg)
                    ),
                    imageResult(objectUrl),
                    imageResult("/static/brand-icon.webp"),
                    imageResult("/static/icons/icon-192.png"),
                    imageResult("/static/icons/icon-512.png"),
                    imageResult("/static/app-icon.png")
                ]);

                return {
                    block: getComputedStyle(block).opacity,
                    attribute: getComputedStyle(attribute).opacity,
                    cssom: getComputedStyle(cssom).opacity,
                    property: getComputedStyle(cssom)
                        .getPropertyValue("--audit-distance").trim(),
                    images
                };
            } finally {
                URL.revokeObjectURL(objectUrl);
                style.remove();
                block.remove();
                attribute.remove();
                cssom.remove();
            }
        }""",
            external_url,
        )

        assert result["block"] == "1", result
        assert result["attribute"] == "1", result
        assert result["cssom"] == "0.789", result
        assert result["property"] == "-120px", result

        images = result["images"]

        assert not any(item["timedOut"] for item in images), images

        assert all(not item["loaded"] and item["width"] == 0 for item in images[:3]), images

        assert all(item["loaded"] and item["width"] > 0 for item in images[3:]), images

        deadline = time.monotonic() + 5

        while len(violations) < 5 and time.monotonic() < deadline:
            page.wait_for_timeout(25)

        assert len(violations) == 5, violations

        styles = [item for item in violations if item["directive"].startswith("style-src")]

        blocked_images = [item for item in violations if item["directive"] == "img-src"]

        assert len(styles) == 2, styles
        assert len(blocked_images) == 3, blocked_images

        assert all(item["disposition"] == "enforce" for item in violations), violations

        for prefix in ("https://csp-control.invalid", "data", "blob"):
            assert any(item["blocked"].startswith(prefix) for item in blocked_images), (
                blocked_images
            )

        assert not external_requests, external_requests
        assert not errors, errors

        print(
            "PASS: strict CSP enforcement, five intentional blocks, "
            "local images and CSSOM preserved"
        )

    finally:
        context.close()


def hold_navigation_loader(page, endpoint):
    if endpoint:
        # Gate delivery of the first real HTTP response to the application.
        # No Playwright Route or unresolved protocol command is retained.
        page.add_init_script(
            """(() => {
                const target = TARGET_ENDPOINT;
                const originalFetch = window.fetch.bind(window);
                let unlock;
                const gate = new Promise(resolve => { unlock = resolve; });
                const audit = window.auditNavigationGate = {
                    claimed: false, ready: false, delivered: false,
                    status: null, release: unlock,
                };
                window.fetch = async (...args) => {
                    const input = args[0];
                    const url = new URL(input instanceof Request ? input.url : input, location.href);
                    const matches = url.origin === location.origin &&
                        url.pathname + url.search === target;
                    if (!matches || audit.claimed) return originalFetch(...args);
                    audit.claimed = true;
                    const response = await originalFetch(...args);
                    // Finish the actual body transfer before gating delivery.
                    // The original Response remains intact for the application.
                    await response.clone().arrayBuffer();
                    audit.status = response.status;
                    audit.ready = true;
                    await gate;
                    setTimeout(() => { audit.delivered = true; }, 0);
                    return response;
                };
            })();""".replace("TARGET_ENDPOINT", json.dumps(endpoint))
        )

    def release():
        if not endpoint:
            return
        print("STEP: opening browser-side response gate", flush=True)
        page.evaluate("() => window.auditNavigationGate.release()")
        wait_for_predicate(page, "() => window.auditNavigationGate.delivered", timeout=10000)
        print("STEP: real response delivered to application", flush=True)

    return release


def assert_voluntary_destination(page, url, destination):
    expect(page).to_have_url(f"{url}/?view={destination}")
    expect(page.locator(MENU)).to_have_attribute("aria-expanded", "false")
    expect(page.locator(SELECTOR)).not_to_be_visible()
    if destination == "account":
        expect(page.locator("[data-account-panel]")).to_be_visible()
    else:
        expect(page.locator("[data-search-panel]")).to_be_visible()
        expect(page.locator("[data-results-title]")).to_have_text(destination.capitalize())
        expect(page.locator("[data-result-count]")).to_have_text(re.compile(r"[\d,]+ results?"))


def click_mobile_destination(page, destination):
    button = page.locator(f"[data-nav-{destination}]")
    if not button.is_visible():
        group = button.locator("xpath=ancestor::*[@data-nav-group-content]")
        group_id = group.get_attribute("id")
        page.locator(f'[aria-controls="{group_id}"]').click()
    button.click()


def verify_restored_menu(page, url, view, panel):
    selector = page.locator(SELECTOR)
    toggle = page.locator(MENU)
    dashboard = "[data-dashboard-panel]"
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(page.locator(HEADER)).to_have_attribute("data-mobile-menu-open", "true")
    expect(selector).to_be_visible()
    selector.select_option("es")
    expect(page.locator("html")).to_have_attribute("lang", "es")
    expect(selector).to_have_value("es")

    page.locator("[data-nav-dashboard]").click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(selector).not_to_be_visible()
    expect(page.locator(dashboard)).to_be_visible()
    expect(page).to_have_url(f"{url}/")
    expect(page.locator("[data-dashboard-user-metrics] .dashboard-metric")).to_have_count(4)

    if view == "account":
        set_mobile_menu(page, True)
        page.go_back()
        expect(page.locator(panel)).to_be_visible()
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(selector).not_to_be_visible()
        set_mobile_menu(page, True)
        page.go_forward()
        expect(page.locator(dashboard)).to_be_visible()
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(selector).not_to_be_visible()
        print("PASS: browser back/forward closes mobile menu")

    select_language(page, "en", True)
    print(f"PASS: initial navigation preserves mobile menu: {view}")


def check_navigation_case(browser, url, route, next_view):
    view, panel, endpoint, marker, completed_text = route
    print(f"START: navigation {view} -> {next_view or 'menu'}", flush=True)
    context = browser.new_context(
        locale="en-US",
        viewport={"width": 390 if next_view else 320, "height": 844},
        is_mobile=True,
        has_touch=True,
    )
    errors = []
    dashboard_requests = []
    page = None
    try:
        result = context.request.post(
            f"{url}/api/auth/login",
            data={"username": "audit", "password": "disposable browser test password"},
        )
        assert result.ok, (result.status, result.text())
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))

        def record_dashboard(request):
            if request.url == f"{url}/api/dashboard":
                dashboard_requests.append(request.url)

        page.on("request", record_dashboard)
        release = hold_navigation_loader(page, endpoint)
        destination = f"{url}/" if view == "dashboard" else f"{url}/?view={view}"
        if endpoint:
            with page.expect_request(lambda request: request.url == f"{url}{endpoint}"):
                page.goto(destination)
        else:
            page.goto(destination)
        expect(page.locator(USER)).to_be_visible()
        expect(page.locator(panel)).to_be_visible()
        expect(page).to_have_url(destination)
        if endpoint:
            wait_for_predicate(page, "() => window.auditNavigationGate.ready", timeout=10000)
            status = page.evaluate("() => window.auditNavigationGate.status")
            assert 200 <= status < 300, (view, next_view, status)
            assert not page.evaluate("() => window.auditNavigationGate.delivered")
            print(f"STEP: real response held: {endpoint}, HTTP {status}", flush=True)

        set_mobile_menu(page, True)
        if next_view:
            click_mobile_destination(page, next_view)
            assert_voluntary_destination(page, url, next_view)
        if endpoint:
            assert not page.evaluate("() => window.auditNavigationGate.delivered")
        print(f"STEP: releasing {view} -> {next_view}", flush=True)
        release()
        print(
            f"STEP: initial dashboard requests: {view} -> {next_view}: {len(dashboard_requests)}",
            flush=True,
        )
        assert len(dashboard_requests) == (1 if view == "dashboard" else 0), dashboard_requests
        if next_view:
            assert_voluntary_destination(page, url, next_view)
            page.go_back()
            expect(page).to_have_url(destination)
            expect(page.locator(panel)).to_be_visible()
            if marker:
                expect(page.locator(marker)).to_have_text(completed_text)
            page.go_forward()
            assert_voluntary_destination(page, url, next_view)
            print(f"PASS: voluntary {next_view} wins over pending {view}")
        else:
            if marker:
                expect(page.locator(marker)).to_have_text(completed_text)
            expect(page.locator(panel)).to_be_visible()
            expect(page).to_have_url(destination)
            verify_restored_menu(page, url, view, panel)
        assert not errors, errors
    finally:
        print(f"STEP: cleanup {view} -> {next_view}", flush=True)
        if page is not None and not page.is_closed():
            print("STEP: closing page", flush=True)
            page.close()
        print("STEP: closing context", flush=True)
        context.close()
        print(f"END: navigation {view} -> {next_view or 'menu'}", flush=True)


def check_initial_navigation_menu(browser, url):
    """Hold the selected loader and verify N1, N2 and N2c without networkidle."""
    dashboard = "[data-dashboard-panel]"
    search = "[data-search-panel]"
    account = "[data-account-panel]"
    admin = "[data-admin-panel]"
    count = "[data-result-count]"
    title = "[data-results-title]"
    result_text = re.compile(r"[\d,]+ results?")
    routes = (
        (
            "dashboard",
            dashboard,
            "/api/dashboard",
            "[data-dashboard-message]",
            re.compile(r"Dashboard updated\."),
        ),
        ("explore", search, None, title, re.compile("Search stations")),
        ("favorites", search, "/api/favorites", count, result_text),
        ("playlists", search, "/api/playlists", count, re.compile(r"[\d,]+ playlists?")),
        ("history", search, "/api/history?limit=25", count, result_text),
        ("stations", search, "/api/stations/custom", count, result_text),
        (
            "catalogs",
            search,
            "/api/stations/subscriptions",
            count,
            re.compile(r"[\d,]+ catalogs?"),
        ),
        ("account", account, None, None, None),
        (
            "admin",
            admin,
            "/api/health",
            "[data-admin-message]",
            re.compile(r"[\d,]+ accounts? listed\."),
        ),
    )
    for route in routes:
        check_navigation_case(browser, url, route, None)
    for route, next_view in (
        (routes[0], "history"),
        (routes[4], "favorites"),
        (routes[3], "account"),
    ):
        check_navigation_case(browser, url, route, next_view)


def check_missing_entity_navigation(browser, url):
    context = browser.new_context(
        locale="en-US",
        viewport={"width": 390, "height": 844},
        is_mobile=True,
        has_touch=True,
    )
    page = None
    try:
        login = context.request.post(
            f"{url}/api/auth/login",
            data={"username": "audit", "password": "disposable browser test password"},
        )
        assert login.ok
        created = context.request.post(
            f"{url}/api/playlists",
            data={"name": "Empty"},
            headers={"X-FluxTuner-CSRF": login.json()["csrf_token"]},
        )
        assert created.ok, created.text()
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        for kind, entity, parent, translated in (
            ("playlist", "NoExiste", "playlists", "La lista de reproducción no está disponible."),
            ("catalog", "999", "catalogs", "El catálogo no está disponible."),
        ):
            page.goto(f"{url}/?view={kind}&{kind}={entity}")
            expect(page).to_have_url(f"{url}/?view={parent}")
            notice = page.locator(f"[data-missing-entity='{kind}']")
            expect(notice).to_be_visible()
            expect(notice).to_have_attribute("role", "status")
            select_language(page, "es", True)
            expect(notice).to_have_text(translated)
            select_language(page, "en", True)
            page.evaluate(
                "window.auditNotice = document.querySelector('[data-missing-entity-notice]')"
            )
            set_mobile_menu(page, True)
            page.locator("[data-nav-dashboard]").click()
            expect(page.locator("[data-dashboard-panel]")).to_be_visible()
            expect(notice).to_have_count(0)
            expect(page.locator("[data-missing-entity-notice]")).to_have_text("")
            assert page.evaluate(
                "window.auditNotice === document.querySelector('[data-missing-entity-notice]')"
            )
            print(f"PASS: missing {kind} recovers to {parent} with translated notice", flush=True)
        page.goto(f"{url}/?view=playlist&playlist=Empty")
        expect(page.locator("[data-result-count]")).to_have_text(re.compile(r"0 results?"))
        expect(page).to_have_url(f"{url}/?view=playlist&playlist=Empty")
        expect(page.locator("[data-missing-entity]")).to_have_count(0)
        assert not errors, errors
        print("PASS: existing empty playlist retains its deep link", flush=True)
    finally:
        if page is not None and not page.is_closed():
            page.close()
        context.close()


def check_playlist_name_recovery(browser, url, data_dir):
    from contextlib import closing

    from fluxtuner.core import db

    context = browser.new_context(
        locale="en-US", viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
    )
    try:
        login = context.request.post(
            f"{url}/api/auth/login",
            data={"username": "audit", "password": "disposable browser test password"},
        )
        assert login.ok, login.text()
        headers = {"X-FluxTuner-CSRF": login.json()["csrf_token"]}
        recipient = context.request.post(
            f"{url}/api/admin/users",
            data={
                "username": "closure-recipient",
                "password": "disposable closure test password",
                "display_name": "Closure Recipient",
                "is_admin": False,
                "is_active": True,
            },
            headers=headers,
        )
        assert recipient.ok, recipient.text()
        with closing(db.connect(Path(data_dir) / "fluxtuner.db")) as conn, conn:
            user = db.get_user_by_username(conn, "audit")
            profile = db.ensure_default_profile(conn, user_id=user["id"])
            for name in ("a/b", "..", "..."):
                assert db.create_playlist_record(conn, name, profile_id=profile)
            station = {"name": "Legacy closure FM", "url": "https://example.com/closure"}
            assert db.add_favorite_record(conn, station, profile_id=profile)
            assert db.add_station_to_playlist_record(conn, "a/b", station, profile_id=profile)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(f"{url}/?view=playlists")
        form = page.locator("[data-create-playlist-form]")
        expect(form).to_be_visible()
        select_language(page, "es", True)
        form.locator('input[name="playlist"]').fill("invalid/name")
        form.locator('button[type="submit"]').click()
        expect(page.locator("[data-player-status]")).to_have_text(
            "Los nombres de las listas no pueden contener barras (/) ni estar formados solo por puntos."
        )
        select_language(page, "en", True)
        expect(page.locator("[data-player-status]")).to_have_text(
            "Playlist names cannot contain slashes or consist only of dots."
        )
        sent_before = context.request.get(f"{url}/api/recommendations?direction=sent").json()
        page.locator('[data-share-playlist="a/b"]').click()
        compose = page.locator("[data-recommendations-compose]")
        expect(compose).to_be_visible()
        compose.locator("[data-recommendations-recipient]").fill("closure-recipient")
        with page.expect_response(
            lambda response: (
                response.url == f"{url}/api/recommendations" and response.request.method == "POST"
            )
        ) as sent:
            compose.locator('button[type="submit"]').click()
        assert sent.value.status == 422
        expect(page.locator("[data-recommendations-message]")).to_have_text(
            "Playlist names cannot contain slashes or consist only of dots."
        )
        assert (
            context.request.get(f"{url}/api/recommendations?direction=sent").json() == sent_before
        )
        page.locator("[data-recommendations-close]").click()
        page.goto(f"{url}/?view=favorites")
        card = page.locator("[data-station-card]").filter(has_text="Legacy closure FM")
        card.locator("[data-add-to-playlist]").click()
        dialog = page.locator("[data-playlist-dialog]")
        expect(dialog).to_be_visible()
        dialog.locator('[name="playlist"]').select_option("...")
        with page.expect_response(
            lambda response: (
                response.url == f"{url}/api/playlists/.../stations"
                and response.request.method == "POST"
            )
        ) as added:
            dialog.locator('button[type="submit"]').click()
        assert added.value.ok, added.value.text()
        assert added.value.json()["added"] is True
        expect(dialog).to_be_hidden()
        page.goto(f"{url}/?view=playlists")
        print(
            "PASS: closure recommendation rejection and legacy dot playlist update in browser",
            flush=True,
        )
        page.on("dialog", lambda dialog: dialog.accept())
        for name in ("a/b", ".."):
            button = page.locator(f'[data-delete-playlist="{name}"]')
            expect(button).to_be_visible()
            with page.expect_response(
                lambda response: (
                    response.url == f"{url}/api/playlists" and response.request.method == "DELETE"
                )
            ) as deletion:
                button.click()
            assert deletion.value.ok
            assert deletion.value.json()["removed"] is True
            expect(button).to_have_count(0)
        assert not errors, errors
        print(
            "PASS: unroutable playlist names rejected and legacy playlists deleted in browser",
            flush=True,
        )
    finally:
        context.close()


def check_cross_tab_session(browser, url):
    context = browser.new_context(locale="en-US", viewport={"width": 1280, "height": 900})
    try:
        admin = context.request.post(
            f"{url}/api/auth/login",
            data={"username": "audit", "password": "disposable browser test password"},
        )
        assert admin.ok, admin.text()
        created = context.request.post(
            f"{url}/api/admin/users",
            data={
                "username": "session-bob",
                "password": "disposable cross tab test password",
                "display_name": "Session Bob",
                "is_admin": False,
                "is_active": True,
            },
            headers={"X-FluxTuner-CSRF": admin.json()["csrf_token"]},
        )
        assert created.ok, created.text()
        a, b = context.new_page(), context.new_page()
        errors = []
        for page in (a, b):
            page.on("pageerror", lambda error: errors.append(str(error)))
        a.goto(f"{url}/?view=admin")
        expect(a.locator("[data-admin-panel]")).to_be_visible()
        expect(a.locator("[data-auth-username]")).to_have_text("audit")
        b.goto(url)
        expect(b.locator("[data-auth-username]")).to_have_text("audit")
        expect(b.locator("[data-dashboard-panel]")).to_be_visible()
        a.evaluate("window.auditSessionDocument = 'before-logout'")
        b.locator("[data-logout]").click()
        wait_for_predicate(a, "() => window.auditSessionDocument !== 'before-logout'")
        for page in (a, b):
            expect(page.locator(USER)).to_be_hidden()
            expect(page.locator("[data-login-form]")).to_be_visible()
            expect(page.locator("[data-login-submit]")).to_be_enabled()
        expect(a).to_have_url(f"{url}/")
        expect(a.locator("[data-admin-panel]")).to_be_hidden()
        form = b.locator("[data-login-form]")
        form.locator('[name="username"]').fill("session-bob")
        form.locator('[name="password"]').fill("disposable cross tab test password")
        a.evaluate("window.auditSessionDocument = 'before-login'")
        b.locator("[data-login-submit]").click()
        wait_for_predicate(a, "() => window.auditSessionDocument !== 'before-login'")
        expect(b.locator("[data-recovery-codes-close]")).to_be_visible()
        b.locator("[data-recovery-codes-close]").click()
        for page in (a, b):
            expect(page.locator("[data-auth-username]")).to_have_text("Session Bob")
            expect(page.locator("[data-admin-panel]")).to_be_hidden()
            expect(page.locator("[data-nav-admin]")).to_be_hidden()
            expect(page.locator("[data-dashboard-panel]")).to_be_visible()
        # Tab A must already have the new CSRF token without a manual reload.
        a.bring_to_front()
        click_mobile_destination(a, "playlists")
        playlist_form = a.locator("[data-create-playlist-form]")
        expect(playlist_form).to_be_visible()
        playlist_form.locator('input[name="playlist"]').fill("Cross tab playlist")
        with a.expect_response(
            lambda response: (
                response.url == f"{url}/api/playlists" and response.request.method == "POST"
            )
        ) as creation:
            playlist_form.locator('button[type="submit"]').click()
        assert creation.value.ok, creation.value.text()
        assert creation.value.json()["created"] is True
        expect(a).to_have_url(f"{url}/?view=playlists")
        # The server session can also change without any browser storage event.
        me = context.request.get(f"{url}/api/auth/me")
        assert me.ok and me.json()["user"]["username"] == "session-bob"
        # Mark the document before expiring the session: a background authenticated
        # 401 may legitimately reload it before the visibility event is dispatched.
        a.evaluate("window.auditSessionDocument = 'before-visibility-check'")
        logout = context.request.post(
            f"{url}/api/auth/logout",
            headers={"X-FluxTuner-CSRF": me.json()["csrf_token"]},
        )
        assert logout.ok, logout.text()
        try:
            a.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        except Exception as error:  # the API-first path already reloaded the document
            if "Execution context was destroyed" not in str(error):
                raise
        wait_for_predicate(a, "() => window.auditSessionDocument !== 'before-visibility-check'")
        expect(a.locator(USER)).to_be_hidden()
        expect(a.locator("[data-login-form]")).to_be_visible()
        expect(a).to_have_url(f"{url}/")
        assert not errors, errors
        print("PASS: cross-tab session changes and visibility revalidation", flush=True)
    finally:
        context.close()


def run_session_sync_browser(url):
    with sync_playwright() as playwright:
        executable = os.environ.get("FLUXTUNER_TEST_CHROMIUM")
        browser = playwright.chromium.launch(executable_path=executable)
        try:
            context = browser.new_context()
            try:
                result = context.request.post(
                    f"{url}/api/setup/create-admin",
                    data={"username": "audit", "password": "disposable browser test password"},
                )
                assert result.ok, (result.status, result.text())
            finally:
                context.close()
            check_catalog_retry(browser, url, recover_on_online=True)
            check_cross_tab_session(browser, url)
        finally:
            browser.close()


def run_navigation_browser(url, data_dir, *, playlist_names_only=False):
    """Run only navigation acceptance on a disposable server."""
    with sync_playwright() as playwright:
        executable = os.environ.get("FLUXTUNER_TEST_CHROMIUM")
        browser = playwright.chromium.launch(executable_path=executable)
        try:
            context = browser.new_context()
            try:
                result = context.request.post(
                    f"{url}/api/setup/create-admin",
                    data={"username": "audit", "password": "disposable browser test password"},
                )
                assert result.ok, (result.status, result.text())
            finally:
                context.close()
            if not playlist_names_only:
                check_initial_navigation_menu(browser, url)
                check_missing_entity_navigation(browser, url)
            check_playlist_name_recovery(browser, url, data_dir)
        finally:
            browser.close()


def check_independent_discovery(page):
    """Exercise the real selector and authenticated API against the bundled catalog."""
    if page.evaluate('matchMedia("(max-width: 58rem)").matches'):
        set_mobile_menu(page, True)
    click_mobile_destination(page, "search")
    form = page.locator("[data-search-form]")
    expect(form).to_be_visible()
    selector = form.locator('[name="source"]')
    expect(selector).to_have_value("radio-browser")
    selector.select_option("independent")
    form.locator('[name="q"]').fill("9128")
    with page.expect_response(lambda response: "/api/search?" in response.url) as received:
        form.locator('button[type="submit"]').click()
    response = received.value
    assert response.status == 200 and "source=independent" in response.url
    payload = response.json()
    assert payload["provider_status"]["independent"] == "ok", payload
    assert payload["count"] == 1, payload
    expect(page.locator("[data-results]")).to_contain_text("9128")
    expect(page.locator("[data-station-card]")).to_contain_text("Found in: Independent radio")
    expect(page.locator("[data-result-count]")).to_have_text("1 result")
    selector.select_option("local")
    expect(page.locator("[data-results]")).not_to_contain_text("9128")
    selector.select_option("radio-browser")
    print("PASS: authenticated Independent radio search and selector reset", flush=True)


def check_community_discovery(page):
    """Use a real browser against an externally registered synthetic provider."""
    from discovery_probe_provider import LABEL, NAME, SOURCE

    form = page.locator("[data-search-form]")
    selector = form.locator('[name="source"]')
    expect(selector.locator(f'option[value="{SOURCE}"]')).to_have_text(LABEL)
    selector.select_option(SOURCE)
    form.locator('[name="q"]').fill("partial")
    with page.expect_response(lambda response: "/api/search?" in response.url) as received:
        form.locator('button[type="submit"]').click()
    payload = received.value.json()
    assert payload["provider_status"][SOURCE] == "partial_error", payload
    assert payload["count"] == 1, payload
    expect(page.locator("[data-station-card]")).to_contain_text(NAME)
    expect(page.locator("[data-station-card]")).to_contain_text(f"Found in: {LABEL}")
    assert payload["filtered_by_provider"] == {SOURCE: 1}, payload
    warnings = page.locator("[data-search-provider-warning]")
    expect(warnings).to_have_count(2)
    for index in range(2):
        expect(warnings.nth(index)).to_contain_text(LABEL)
        expect(warnings.nth(index)).to_have_attribute("role", "status")
    expect(warnings.nth(1)).to_contain_text("Unsupported or invalid results filtered")
    form.locator('[name="q"]').fill("filtered")
    with page.expect_response(lambda response: "/api/search?" in response.url) as received:
        form.locator('button[type="submit"]').click()
    payload = received.value.json()
    assert payload["provider_status"][SOURCE] == "ok", payload
    assert payload["filtered_by_provider"] == {SOURCE: 1}, payload
    expect(warnings).to_have_count(1)
    expect(warnings).to_contain_text("Unsupported or invalid results filtered")
    selector.select_option("local")
    expect(page.locator("[data-results]")).not_to_contain_text(NAME)
    print("PASS: authenticated synthetic provider and partial warning", flush=True)


def check_description_review(page, url):
    """Use actual authenticated API state and explicit DOM actions, without mocking writes."""
    request = page.context.request
    me = request.get(f"{url}/api/auth/me")
    assert me.ok, me.text()
    headers = {"X-FluxTuner-CSRF": me.json()["csrf_token"]}
    stream = "https://review.example.org/live"
    observed = "Mallory echo <img src=x>"
    response = request.post(
        f"{url}/api/favorites", data={"name": "Unknown station", "url": stream}, headers=headers
    )
    assert response.ok, response.text()
    response = request.post(
        f"{url}/api/history",
        data={"name": observed, "url": stream, "homepage": "https://evil.example/login"},
        headers=headers,
    )
    assert response.ok, response.text()
    catalog = request.get(f"{url}/api/search?source=independent&q=9128")
    assert catalog.ok and catalog.json()["count"] == 1, catalog.text()
    verified = catalog.json()["stations"][0]
    response = request.post(
        f"{url}/api/favorites",
        data={"name": "Unknown station", "url": verified["url"]},
        headers=headers,
    )
    assert response.ok, response.text()
    page.goto(url)
    banner = page.locator("[data-dashboard-description-review]")
    expect(banner).to_be_visible()
    expect(banner).to_have_text(
        "Favorites needing personal description review (including catalog stations): 2"
    )
    expect(banner).to_have_attribute("role", "status")
    select_language(page, "es", True)
    expect(banner).to_have_text(
        "Favoritos con descripción personal pendiente de revisar (incluidas las emisoras del catálogo): 2"
    )
    select_language(page, "en", True)
    page.locator('[data-dashboard-action="favorites"]').click()
    expect(page.locator("[data-description-review]")).to_have_text(
        "Favorites needing personal description review (including catalog stations): 2"
    )

    # Scope to the active Favorites results; the dashboard may retain its own cards.
    def favorite_card(stream_url):
        action = page.locator(f"[data-restore-description*={json.dumps(stream_url)}]")
        match = page.locator("[data-results] [data-station-card]").filter(has=action)
        expect(match).to_have_count(1)
        payload = json.loads(
            match.locator("[data-restore-description]").get_attribute("data-restore-description")
        )
        assert stream_url in (payload.get("url"), payload.get("url_resolved")), payload
        return match

    card = favorite_card(stream)
    expect(card.locator("h3")).to_have_text(observed)
    expect(card.locator("[data-history-display-warning]")).to_contain_text("Unverified name")
    expect(card.locator("h3 img")).to_have_count(0)
    expect(card.locator("[data-toggle-publication]")).to_be_disabled()
    assert "unverified_history_name" not in card.locator("[data-play-station]").get_attribute(
        "data-play-station"
    )
    playback = json.loads(card.locator("[data-play-station]").get_attribute("data-play-station"))
    for _ in range(2):
        response = request.post(f"{url}/api/history", data=playback, headers=headers)
        assert response.ok, response.text()
    data = request.get(f"{url}/api/favorites").json()
    unresolved = next(s for s in data["stations"] if s["url"] == stream)
    assert unresolved["unverified_history_name"] == observed and unresolved["description_missing"]
    assert not unresolved["published"] and not unresolved["homepage"]
    page.goto(url)
    expect(banner).to_be_visible()
    page.locator('[data-dashboard-action="favorites"]').click()
    card = favorite_card(stream)
    card.locator("[data-restore-description]").click()
    dialog = page.locator("[data-custom-station-dialog]")
    expect(dialog).to_be_visible()
    expect(dialog.locator('[name="url"]')).to_have_value(stream)
    expect(dialog.locator('[name="url"]')).to_have_js_property("readOnly", True)
    expect(dialog.locator('[name="name"]')).to_have_value("")
    expect(dialog.locator('[name="homepage"]')).to_have_value("")
    expect(dialog.locator("[data-history-name-value]")).to_have_text(observed)
    expect(dialog.locator("[data-history-name-value] img")).to_have_count(0)
    expect(dialog.locator("[data-history-name-suggestion]")).to_contain_text("Unverified name")
    dialog.locator("[data-use-history-name]").click()
    expect(dialog.locator('[name="name"]')).to_have_value(observed)
    assert request.get(f"{url}/api/favorites").json()["description_review_count"] == 2
    dialog.locator("[data-custom-station-cancel]").click()
    expect(dialog).not_to_be_visible()
    expect(dialog.locator("[data-history-name-value]")).to_have_text("")
    card.locator("[data-restore-description]").click()
    expect(dialog.locator('[name="name"]')).to_have_value("")
    dialog.locator("[data-use-history-name]").click()
    dialog.locator('[name="name"]').fill("Reviewed by owner")
    with page.expect_response(
        lambda response: "/description" in response.url and response.request.method == "PUT"
    ) as saved:
        dialog.locator('button[type="submit"]').click()
    assert saved.value.ok and saved.value.json()["changed"]
    expect(dialog).not_to_be_visible()
    expect(page.locator("[data-description-review]")).to_have_text(
        "Favorites needing personal description review (including catalog stations): 1"
    )
    expect(card.locator("h3")).to_have_text("Reviewed by owner")
    data = request.get(f"{url}/api/favorites").json()
    restored = next(s for s in data["stations"] if s["url"] == stream)
    assert (
        not restored["published"]
        and "unverified_history_name" not in restored
        and not restored["homepage"]
    )
    card = favorite_card(verified["url"])
    card.locator("[data-restore-description]").click()
    expect(dialog.locator("[data-canonical-name-note]")).to_be_visible()
    expect(card.locator("h3")).to_have_text(verified["name"])
    expect(dialog.locator('[name="name"]')).to_have_value("")
    expect(dialog.locator("[data-history-name-suggestion]")).not_to_be_visible()
    dialog.locator('[name="name"]').fill("Owner description")
    with page.expect_response(
        lambda response: "/description" in response.url and response.request.method == "PUT"
    ) as saved:
        dialog.locator('button[type="submit"]').click()
    assert saved.value.ok and saved.value.json()["changed"]
    expect(dialog).not_to_be_visible()
    expect(page.locator("[data-description-review]")).to_have_count(0)
    expect(card.locator("h3")).to_have_text(verified["name"])
    card.locator("[data-restore-description]").click()
    expect(dialog.locator('[name="name"]')).to_have_value("Owner description")
    dialog.locator("[data-custom-station-cancel]").click()
    page.goto(url)
    expect(page.locator("[data-dashboard-panel]")).to_be_visible()
    expect(banner).not_to_be_visible()
    print(
        "PASS: description review count, explicit history suggestion, cancel, save and canonical name in Chromium",
        flush=True,
    )


@contextmanager
def recovery_stream(port=0, observations=None):
    """Serve actual PCM audio locally, never intercept the media request."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(struct.pack("<hh", 1000, -1000) * 120000)
    payload = buffer.getvalue()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if observations is not None:
                observations.append(
                    (self.path, self.headers.get("Cookie"), self.headers.get("Referer"))
                )
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            with suppress(BrokenPipeError, ConnectionResetError):
                self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join(timeout=5)


def recovery_playback_snapshot(data_dir):
    with closing(sqlite3.connect(Path(data_dir) / "fluxtuner.db")) as conn:
        return {
            "history": sorted(conn.execute("SELECT * FROM history_entries").fetchall()),
            "public": sorted(
                conn.execute("SELECT * FROM web_public_play_contributions").fetchall()
            ),
            "daily": sorted(conn.execute("SELECT * FROM station_daily_plays").fetchall()),
        }


def wait_for_recovery_audio(page, stream_url):
    wait_for_predicate(
        page,
        """url => { const a = document.querySelector('audio');
        return a && a.currentSrc === url && !a.paused && a.currentTime > 1 && a.readyState >= 2; }""",
        arg=stream_url,
        timeout=20000,
    )


def check_recovery_preview_playback(page, form, data_dir, one, two):
    before = recovery_playback_snapshot(data_dir)
    posts = []

    def observe(request):
        if request.method == "POST" and request.url.endswith("/api/history"):
            posts.append(request.post_data)

    page.on("request", observe)
    try:
        first = form.locator(".description-recovery-entry", has_text=one)
        second = form.locator(".description-recovery-entry", has_text=two)
        first.locator("[data-recovery-name]").fill("Draft during listening")
        first.locator("[data-listen-recovery]").click()
        wait_for_recovery_audio(page, one)
        toggle = page.locator("[data-player-toggle]")
        toggle.click()
        expect(page.locator("[data-player-bar]")).to_have_attribute("data-state", "paused")
        toggle.click()
        wait_for_recovery_audio(page, one)
        second.locator("[data-listen-recovery]").click()
        wait_for_recovery_audio(page, two)
        expect(first.locator("[data-recovery-name]")).to_have_value("Draft during listening")
        page.locator("[data-player-stop]").click()
        assert not posts, posts
        assert recovery_playback_snapshot(data_dir) == before
        first.locator("[data-recovery-name]").fill("")
    finally:
        page.remove_listener("request", observe)
    print("PASS: real recovery audio, pause/resume, no history or public contribution", flush=True)


def check_bulk_description_recovery(page, url, data_dir, stream_url):
    """Exercise the real batch API and private review UI on a mobile viewport."""
    request = page.context.request
    me = request.get(f"{url}/api/auth/me")
    assert me.ok, me.text()
    headers = {"X-FluxTuner-CSRF": me.json()["csrf_token"]}
    one = f"{stream_url}/one.wav"
    two = f"{stream_url}/two.wav"
    observed = "Review <img src=x> FM"
    for key in (one, two):
        response = request.post(
            f"{url}/api/favorites", data={"name": "Unknown station", "url": key}, headers=headers
        )
        assert response.ok, response.text()
    response = request.post(
        f"{url}/api/history",
        data={"name": observed, "url": one, "homepage": "https://private.example/login"},
        headers=headers,
    )
    assert response.ok, response.text()
    response = request.post(f"{url}/api/playlists", data={"name": "Bulk Mix"}, headers=headers)
    assert response.ok, response.text()
    for key in (one, two):
        response = request.post(
            f"{url}/api/playlists/Bulk%20Mix/stations",
            data={"name": "Unknown station", "url": key},
            headers=headers,
        )
        assert response.ok, response.text()
    page.goto(url)
    page.locator('[data-dashboard-action="favorites"]').click()
    panel = page.locator("[data-description-recovery]")
    opener = panel.locator("[data-open-description-recovery]")
    expect(opener).to_be_visible()
    opener.click()
    form = panel.locator("[data-description-recovery-form]")
    expect(form).to_be_visible()
    expect(form.locator("[data-recovery-name]")).to_have_count(2)
    expect(form.locator("[data-recovery-name]").nth(0)).to_have_value("")
    expect(form.locator("[data-recovery-name]").nth(1)).to_have_value("")
    expect(form).to_contain_text(observed)
    expect(form).to_contain_text("Unverified name from your playback history")
    expect(form.locator("img")).to_have_count(0)
    assert "private.example" not in form.inner_text()
    check_recovery_preview_playback(page, form, data_dir, one, two)
    select_language(page, "es", True)
    expect(opener).to_have_text("Revisar nombres de emisoras pendientes")
    select_language(page, "en", True)
    panel.locator("[data-fill-description-suggestions]").click()
    expect(form.locator("[data-recovery-name]").nth(0)).to_have_value("")
    form.locator("[data-fill-history-suggestions]").click()
    expect(form.locator("[data-recovery-name]").nth(0)).to_have_value(observed)
    form.locator("[data-exclude-recovery]").nth(0).click()
    form.locator("[data-fill-history-suggestions]").click()
    expect(form.locator("[data-recovery-name]").nth(0)).to_have_value("")
    form.get_by_role("button", name="Use suggested name for", exact=False).first.click()
    expect(form.locator("[data-recovery-name]").nth(0)).to_have_value(observed)
    page.once("dialog", lambda dialog: dialog.accept())
    expect(form.locator("[data-recovery-name]").nth(1)).to_have_value("")
    assert request.get(f"{url}/api/favorites").json()["description_review_count"] == 2
    form.get_by_role("button", name="Cancel", exact=True).click()
    expect(form).to_have_count(0)
    assert request.get(f"{url}/api/favorites").json()["description_review_count"] == 2
    opener.click()
    expect(form).to_be_visible()
    form.locator("[data-recovery-name]").nth(0).fill("Reviewed One")
    form.locator("[data-recovery-name]").nth(1).fill("Reviewed Two")
    with page.expect_response(
        lambda response: (
            response.url.endswith("/api/library/description-recovery")
            and response.request.method == "PUT"
        )
    ) as saved:
        form.locator("[data-save-description-recovery]").click()
    assert saved.value.ok, saved.value.text()
    result = saved.value.json()
    assert result["status"] == "ok"
    assert result["favorites_restored"] == 2
    assert result["playlist_entries_restored"] == 2
    assert len(result["results"]) == 2
    assert all(r["applied"] == {"favorites": 1, "playlist_entries": 1} for r in result["results"])
    expect(panel).to_contain_text("Names recovered: 2")
    expect(page.locator("[data-description-review]")).to_have_count(0)
    expect(page.locator("[data-results]")).to_contain_text("Reviewed One")
    expect(page.locator("[data-results]")).to_contain_text("Reviewed Two")
    data = request.get(f"{url}/api/favorites").json()
    assert all(not row["published"] and not row["homepage"] for row in data["stations"])
    playlist = request.get(f"{url}/api/playlists/Bulk%20Mix/stations").json()
    assert {row["name"] for row in playlist["stations"]} == {"Reviewed One", "Reviewed Two"}
    # Normal playback still records history after leaving preview mode.
    card = page.locator("[data-station-card]", has_text="Reviewed Two")
    with page.expect_response(
        lambda response: response.url.endswith("/api/history") and response.request.method == "POST"
    ) as recorded:
        card.locator("[data-play-station]").click()
    assert recorded.value.ok, recorded.value.text()
    wait_for_recovery_audio(page, two)
    page.locator("[data-player-stop]").click()
    history = request.get(f"{url}/api/history").json()["stations"]
    assert any(row["name"] == "Reviewed Two" and row["url"] == two for row in history)
    expect(page.locator("[data-open-description-recovery]")).to_be_hidden()
    panel.locator("[data-dismiss-recovery-summary]").click()
    expect(panel.locator("[data-recovery-summary]")).to_be_hidden()
    blocked_url = f"{stream_url}/blocked.wav?token=synthetic"
    assert request.post(
        f"{url}/api/favorites",
        data={"name": "Unknown station", "url": blocked_url},
        headers=headers,
    ).ok
    page.goto(url)
    page.locator('[data-dashboard-action="favorites"]').click()
    # The stream identity is stable across locale changes; translated titles are not.
    stream_link = page.locator(f'a[href="{blocked_url}"]')
    # The dashboard can retain another card for the same URL while hidden.
    # Scope to the actual library results and require a publication control.
    results = page.locator("#library-panel [data-results]")
    expect(results).to_be_visible()
    card = results.locator("[data-station-card]").filter(has=stream_link)
    card = card.filter(has=page.locator("[data-toggle-publication]"))
    expect(card).to_have_count(1)
    expect(card).to_be_visible()
    expect(card.locator("h3")).to_have_text("Unknown station")
    reason = card.locator("[data-publication-reasons]")
    button = card.locator("[data-toggle-publication]")
    expect(button).to_be_disabled()
    expect(reason).to_be_visible()
    expect(reason).to_contain_text("A station description is required before publication.")
    expect(reason).to_contain_text("This stream URL cannot be made public.")
    expect(reason).to_have_attribute("id", re.compile(r"^publication-reason-[1-9][0-9]*$"))
    reason_id = reason.get_attribute("id")
    assert reason_id
    expect(button).to_have_attribute("aria-describedby", reason_id)
    select_language(page, "es", True)
    expect(card).to_have_count(1)
    expect(card.locator("h3")).to_have_text("Emisora desconocida")
    expect(button).to_be_disabled()
    expect(reason).to_be_visible()
    expect(reason).to_contain_text("Se necesita una descripción de la emisora antes de publicarla.")
    expect(reason).to_contain_text("Esta URL de emisión no se puede hacer pública.")
    expect(reason).to_have_attribute("id", re.compile(r"^publication-reason-[1-9][0-9]*$"))
    reason_id = reason.get_attribute("id")
    assert reason_id
    expect(button).to_have_attribute("aria-describedby", reason_id)
    select_language(page, "en", True)
    expect(card.locator("h3")).to_have_text("Unknown station")
    expect(reason).to_contain_text("A station description is required before publication.")
    expect(reason).to_contain_text("This stream URL cannot be made public.")
    expect(button).to_be_disabled()
    # Completed preview must not survive sign-out.
    page.locator("[data-logout]").click()
    expect(page.locator("[data-login-form]")).to_be_visible()
    expect(page.locator("[data-description-recovery]")).to_have_count(0)
    print(
        "PASS: bulk legacy name recovery in Chromium; explicit review, XSS safety, playlists, logout",
        flush=True,
    )


def logout_with_featured_delay(page):
    """Hold the real HTTP request and require an inert loading state."""
    endpoint = "**/api/public/featured"
    featured = page.locator(".public-stats-featured")
    delay = int(os.environ.get("FLUXTUNER_TEST_FEATURED_DELAY", "800"))
    assert 0 <= delay <= 2000
    held = []

    def hold_featured(route):
        held.append(True)
        assert page.locator("[data-public-stats-content]").get_attribute("aria-busy") == "true"
        assert page.locator("[data-featured-save], [data-featured-browse]").count() == 0
        time.sleep(delay / 1000)
        route.continue_()

    # The previously rendered anonymous card exists but is hidden by auth UI.
    expect(featured.locator("[data-featured-save]")).to_have_count(1)
    expect(featured.locator("[data-featured-browse]")).to_have_count(1)
    page.route(endpoint, hold_featured)
    try:
        page.locator("[data-logout]").click()
        expect(page.locator("[data-login-form]")).to_be_visible()
        expect(page.locator("[data-login-submit]")).to_be_enabled()
        expect(featured.locator("[data-featured-save]")).to_be_enabled()
        expect(featured.locator("[data-featured-browse]")).to_be_enabled()
        expect(page.locator("[data-public-stats-content]")).not_to_have_attribute(
            "aria-busy", "true"
        )
        assert held == [True]
    finally:
        page.unroute(endpoint, hold_featured)


def check_featured_fallback(page, url):
    """Fresh server: public catalog suggestion, browse and explicit private save."""
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(url)
    expect(page.locator(USER)).to_be_visible()
    page.locator("[data-logout]").click()
    form = page.locator("[data-login-form]")
    expect(form).to_be_visible()
    expect(page.locator("[data-login-submit]")).to_be_enabled()
    featured = page.locator(".public-stats-featured")
    expect(featured.locator(".public-featured-source")).to_have_text("Independent radio")
    name = featured.locator(".public-featured-name").inner_text()
    assert name.strip()
    payload = page.request.get(f"{url}/api/public/featured").json()
    assert payload["source"] == "independent" and payload["station"] == {"name": name}
    expect(featured.locator("[data-featured-save]")).to_be_visible()
    page.set_viewport_size({"width": 375, "height": 740})
    select_language(page, "es", False)
    expect(featured.locator("[data-featured-browse]")).to_have_text("Explorar radio independiente")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    select_language(page, "en", False)
    featured.locator("[data-featured-browse]").click()
    expect(page.locator("[data-public-stats-message]")).to_have_text(
        "Sign in to explore Independent radio."
    )
    expect(form.locator('[name="username"]')).to_be_focused()
    form.locator('[name="username"]').fill("audit")
    form.locator('[name="password"]').fill("disposable browser test password")
    form.locator('button[type="submit"]').click()
    selector = page.locator('[data-search-form] [name="source"]')
    expect(selector).to_be_visible()
    expect(selector).to_have_value("independent")
    assert not page.evaluate("sessionStorage.getItem('fluxtuner.discovery.selection.v1')")
    page.set_viewport_size({"width": 1280, "height": 900})
    logout_with_featured_delay(page)
    featured.locator("[data-featured-save]").click()
    form.locator('[name="username"]').fill("audit")
    form.locator('[name="password"]').fill("disposable browser test password")
    with page.expect_response(
        lambda response: "/api/public/featured/redeem" in response.url
    ) as redeemed:
        form.locator('button[type="submit"]').click()
    assert redeemed.value.ok and redeemed.value.json() == {"added": True, "name": name}
    expect(page.locator("[data-results]")).to_contain_text(name)
    assert page.request.get(f"{url}/api/public/featured").json()["source"] == "independent"
    assert not page.evaluate("sessionStorage.getItem('fluxtuner.discovery.selection.v1')")
    logout_with_featured_delay(page)
    featured.locator("[data-featured-browse]").click()
    expect(page.locator("[data-public-stats-message]")).to_have_text(
        "Sign in to explore Independent radio."
    )
    assert not page.evaluate("sessionStorage.getItem('fluxtuner.discovery.selection.v1')")
    print(
        "PASS: public fallback, translated browse, login navigation and private redemption in Chromium",
        flush=True,
    )


def check_featured_availability_changed(page, url, restart):
    page.set_viewport_size({"width": 1280, "height": 900})
    page.locator("[data-logout]").click()
    browse = page.locator("[data-featured-browse]")
    expect(browse).to_be_visible()
    browse.click()
    expect(page.locator("[data-public-stats-message]")).to_have_text(
        "Sign in to explore Independent radio."
    )
    restart(True)
    assert page.request.get(f"{url}/api/public/featured").json()["browse_independent"] is False
    form = page.locator("[data-login-form]")
    form.locator('[name="username"]').fill("audit")
    form.locator('[name="password"]').fill("disposable browser test password")
    form.locator('button[type="submit"]').click()
    message = "Independent radio is no longer available."
    expect(page.locator("[data-dashboard-message]")).to_have_text(message)
    expect(page.locator("[data-dashboard-panel]")).to_be_visible()
    # Re-enable, then disable again after a successful live availability check.
    restart(False)
    page.locator("[data-logout]").click()
    expect(browse).to_be_visible()
    browse.click()
    form.locator('[name="username"]').fill("audit")
    form.locator('[name="password"]').fill("disposable browser test password")
    form.locator('button[type="submit"]').click()
    search = page.locator("[data-search-form]")
    selector = search.locator('[name="source"]')
    expect(selector).to_be_visible()
    expect(selector).to_have_value("independent")
    restart(True)
    search.locator('[name="q"]').fill("9128")
    with page.expect_response(lambda response: "/api/search?" in response.url) as received:
        search.locator('button[type="submit"]').click()
    assert received.value.status == 422
    expect(page.locator("[data-result-count]")).to_have_text(message)
    expect(page.locator("[data-results]")).to_contain_text(message)
    restart(False)
    assert page.request.get(f"{url}/api/public/featured").json()["browse_independent"] is True
    print("PASS: stale selector rejected after login and search across real restarts", flush=True)


def check_featured_disabled(page, url):
    page.locator("[data-logout]").click()
    expect(page.locator("[data-login-form]")).to_be_visible()
    payload = page.request.get(f"{url}/api/public/featured").json()
    assert payload["station"] is None and payload["browse_independent"] is False
    expect(
        page.locator(
            '[data-render-i18n="public.no_activity"], [data-render-i18n="public.featured_empty"]'
        )
    ).to_be_visible()
    expect(page.locator("[data-featured-browse]")).to_have_count(0)
    expect(page.locator("[data-featured-save]")).to_have_count(0)
    print("PASS: disabled independent fallback and browse hidden in Chromium", flush=True)


def run_independent_browser(url, restart=None, data_dir=None):
    with sync_playwright() as playwright:
        executable = os.environ.get("FLUXTUNER_TEST_CHROMIUM")
        browser = playwright.chromium.launch(executable_path=executable)
        context = browser.new_context(
            locale="en-US", viewport={"width": 375, "height": 740}, is_mobile=True, has_touch=True
        )
        try:
            page = context.new_page()
            page.goto(url)
            form = page.locator("[data-setup-form]")
            form.locator('[name="username"]').fill("audit")
            form.locator('[name="password"]').fill("disposable browser test password")
            form.locator('[name="confirm_password"]').fill("disposable browser test password")
            form.locator('button[type="submit"]').click()
            expect(page.locator(USER)).to_be_visible()
            page.locator("[data-recovery-codes-close]").click()
            expect(page.locator("[data-dashboard-panel]")).to_be_visible()
            if "--featured-changed-only" in sys.argv:
                assert restart is not None
                check_featured_availability_changed(page, url, restart)
                return
            if "--featured-disabled-only" in sys.argv:
                check_featured_disabled(page, url)
                return
            if "--featured-fallback-only" in sys.argv:
                check_featured_fallback(page, url)
                return
            if "--bulk-description-recovery-only" in sys.argv:
                assert data_dir is not None
                with recovery_stream() as stream_url:
                    check_bulk_description_recovery(page, url, data_dir, stream_url)
                return
            if "--description-review-only" in sys.argv:
                check_description_review(page, url)
                return
            check_independent_discovery(page)
            if "--community-probe" in sys.argv:
                check_community_discovery(page)
            page.set_viewport_size({"width": 1280, "height": 900})
            page.goto(url)
            expect(page.locator("[data-dashboard-panel]")).to_be_visible()
            check_independent_discovery(page)
            if "--community-probe" in sys.argv:
                check_community_discovery(page)
        finally:
            context.close()
            browser.close()


def run_browser(url, data_dir):
    with sync_playwright() as playwright:
        executable = os.environ.get("FLUXTUNER_TEST_CHROMIUM")
        browser = playwright.chromium.launch(executable_path=executable)
        try:
            check_csp_enforcement(browser, url)
            check_catalog_warmup(browser, url)
            check_early_and_fallback(browser, url)
            check_catalog_retry(browser, url)
            check_catalog_retry(browser, url, recover_on_online=True)
            for preference, locale in (
                ("de-DE", "de"),
                ("zh-Hans-TW", "zh-CN"),
                ("zh-Hant-CN", "zh-TW"),
                ("ko-KR", "ko"),
                ("ja-JP", "ja"),
                ("gl-ES", "gl"),
                ("eu-ES", "eu"),
                ("it-IT", "it"),
                ("pl-PL", "pl"),
                ("ru-RU", "ru"),
            ):
                localized = browser.new_context(locale=preference)
                try:
                    localized_page = localized.new_page()
                    localized_page.goto(url)
                    expect(localized_page.locator("html")).to_have_attribute("lang", locale)
                    expect(localized_page.locator(SELECTOR)).to_have_value(locale)
                finally:
                    localized.close()
            context = browser.new_context(
                locale="en-US",
                viewport={"width": 375, "height": 740},
                is_mobile=True,
                has_touch=True,
            )
            page = context.new_page()
            page.goto(url)
            check_mobile(page, False)
            select_language(page, "en", False)
            form = page.locator("[data-setup-form]")
            form.locator('[name="username"]').fill("audit")
            form.locator('[name="password"]').fill("disposable browser test password")
            form.locator('[name="confirm_password"]').fill("disposable browser test password")
            form.locator('button[type="submit"]').click()
            expect(page.locator(USER)).to_be_visible()
            page.locator("[data-recovery-codes-close]").click()
            expect(page.locator("[data-dashboard-panel]")).to_be_visible()
            set_mobile_menu(page, True)
            click_mobile_destination(page, "history")
            assert_voluntary_destination(page, url, "history")
            page.go_back()
            expect(page).to_have_url(f"{url}/")
            expect(page.locator("[data-dashboard-panel]")).to_be_visible()
            page.go_forward()
            assert_voluntary_destination(page, url, "history")
            page.go_back()
            expect(page.locator("[data-dashboard-panel]")).to_be_visible()
            print("PASS: first administrator navigation without reload", flush=True)
            check_independent_discovery(page)
            page.set_viewport_size({"width": 1280, "height": 900})
            page.goto(url)
            expect(page.locator("[data-dashboard-panel]")).to_be_visible()
            check_independent_discovery(page)
            page.set_viewport_size({"width": 375, "height": 740})
            page.goto(url)
            expect(page.locator("[data-dashboard-panel]")).to_be_visible()
            check_mobile(page, True)
            page.set_viewport_size({"width": 375, "height": 740})
            check_cached_switches(page)
            check_dashboard_geometry(page)
            page.set_viewport_size({"width": 375, "height": 740})
            check_portability_errors(page)
            check_viewport_transitions(page)
            select_language(page, "ca", True)
            page.reload()
            expect(page.locator("html")).to_have_attribute("lang", "ca")
            context.close()
            check_initial_navigation_menu(browser, url)
            check_missing_entity_navigation(browser, url)
            check_playlist_name_recovery(browser, url, data_dir)
            check_cross_tab_session(browser, url)
        finally:
            browser.close()


def main():
    with tempfile.TemporaryDirectory(prefix="fluxtuner-i18n-browser-") as directory:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        env = dict(os.environ)
        env.update(
            FLUXTUNER_DATA_DIR=directory,
            FLUXTUNER_WEB_SECURE_COOKIES="false",
            FLUXTUNER_WEB_VERSIONED_STATIC="1",
            FLUXTUNER_WEB_SETUP_TOKEN="",
        )
        if "--featured-disabled-only" in sys.argv:
            env["FLUXTUNER_DISCOVERY_DISABLED"] = "independent"
        server_args = ["-m", "fluxtuner.web.app"]
        if "--community-probe" in sys.argv:
            # Register only in the disposable server process, after its data directory is set.
            probe_dir = str(Path(__file__).resolve().parent)
            env["PYTHONPATH"] = os.pathsep.join(
                part for part in (probe_dir, env.get("PYTHONPATH", "")) if part
            )
            server_args = [
                "-c",
                "import runpy; from discovery_probe_provider import extended_sources; "
                "from fluxtuner.core import discovery_registry; "
                "discovery_registry.DISCOVERY_SOURCES = extended_sources(); "
                "runpy.run_module('fluxtuner.web.app', run_name='__main__')",
            ]
        with (Path(directory) / "server.log").open("w+") as log:

            def start_server():
                return subprocess.Popen(
                    [
                        sys.executable,
                        *server_args,
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(port),
                    ],
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )

            process = start_server()

            def restart(disabled):
                nonlocal process
                process.terminate()
                process.wait(timeout=10)
                if disabled:
                    env["FLUXTUNER_DISCOVERY_DISABLED"] = "independent"
                else:
                    env.pop("FLUXTUNER_DISCOVERY_DISABLED", None)
                process = start_server()
                wait_for_server(url, process)

            try:
                wait_for_server(url, process)
                if any(
                    flag in sys.argv
                    for flag in (
                        "--independent-only",
                        "--community-probe",
                        "--description-review-only",
                        "--bulk-description-recovery-only",
                        "--featured-fallback-only",
                        "--featured-disabled-only",
                        "--featured-changed-only",
                    )
                ):
                    run_independent_browser(url, restart, directory)
                elif "--navigation-only" in sys.argv:
                    run_navigation_browser(url, directory)
                elif "--playlist-names-only" in sys.argv:
                    run_navigation_browser(url, directory, playlist_names_only=True)
                elif "--session-sync-only" in sys.argv:
                    run_session_sync_browser(url)
                elif "--resilience-only" in sys.argv:
                    run_resilience_browser(url)
                else:
                    run_browser(url, directory)
            except Exception:
                log.seek(0)
                print(log.read())
                raise
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    main()
