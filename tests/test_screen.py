"""The dashboard in a real browser engine, with a stand-in backend."""
import os

import pytest
from playwright.sync_api import expect, sync_playwright

from conftest import ROOT

TOUCHSCREEN = [(1024, 600), (800, 480)]


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def open_page(browser):
    contexts, errors = [], []

    def make(host, width, height):
        context = browser.new_context(viewport={"width": width, "height": height}, has_touch=True)
        contexts.append(context)
        page = context.new_page()
        page.posts, page.searches = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def answer(route):
            url = route.request.url
            if "/api/" in url:
                path = url.split("/api/")[1]
                if route.request.method == "POST":
                    page.posts.append(path)
                if path.startswith("spotify/search"):
                    page.searches.append(path.split("q=")[1])
                if path == "spotify":
                    return route.fulfill(json={"configured": True, "authorized": True, "online": False})
                if path == "lights":
                    return route.fulfill(json={"rooms": [], "updated": 1, "error": None})
                if path.startswith("heating"):
                    return route.fulfill(json={"mode": "off", "on": False, "schedule": [], "confirmed": None,
                                               "boost_left": 0, "relay_online": False})
                return route.fulfill(json={"items": [], "ok": True})
            if url.split("?")[0].endswith(host + "/"):
                return route.fulfill(path=os.path.join(ROOT, "index.html"))
            return route.fulfill(status=404, body="")

        page.route("**/*", answer)
        page.goto("http://%s/?view=music" % host)
        return page

    yield make
    for context in contexts:
        context.close()
    assert errors == []


@pytest.mark.parametrize("width,height", TOUCHSCREEN)
def test_touchscreen_keyboard_types_and_closes(open_page, width, height):
    page = open_page("localhost", width, height)
    page.tap("#tabSearch")
    keyboard = page.locator(".osk")
    expect(keyboard).to_be_visible()
    for key in ["a", "b", "space", "c"]:
        keyboard.get_by_role("button", name=key, exact=True).tap()
    expect(page.locator("#q")).to_have_value("ab c")
    page.wait_for_timeout(700)
    assert page.searches == ["ab%20c"]
    keyboard.get_by_role("button", name="Done").tap()
    expect(keyboard).to_be_hidden()


@pytest.mark.parametrize("width,height", [(412, 800), (1280, 720)])
def test_no_keyboard_on_phone_or_pc(open_page, width, height):
    page = open_page("puca.local", width, height)
    page.tap("#tabSearch")
    expect(page.locator("#q")).to_be_focused()
    expect(page.locator(".osk")).to_have_count(0)


@pytest.mark.parametrize("width,height", TOUCHSCREEN + [(412, 800)])
def test_restart_button_is_on_screen_and_works(open_page, width, height):
    page = open_page("puca.local", width, height)
    button = page.locator("#plRestart")
    expect(button).to_be_in_viewport()
    button.tap()
    expect(page.locator("#mMsg")).to_have_text("Restarting…")
    assert page.posts == ["spotify/restart"]
