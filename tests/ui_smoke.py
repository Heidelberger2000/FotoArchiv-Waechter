"""Optional Chromium end-to-end smoke test (requires playwright and chromium)."""
import os
import threading
import time
import uvicorn
from playwright.sync_api import sync_playwright
from test_app import ArchiveTests
from app import create_app

def main():
    fixture=ArchiveTests()
    fixture.setUp()
    server=uvicorn.Server(uvicorn.Config(create_app(fixture.photos,fixture.data,fixture.password,fixture.q,True),host="127.0.0.1",port=18765,log_level="error",access_log=False))
    thread=threading.Thread(target=server.run,daemon=True);thread.start()
    try:
        for i in range(100):
            if server.started:break
            time.sleep(.05)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"),headless=True,args=["--no-sandbox"])
            context=browser.new_context(viewport={"width":1440,"height":960},color_scheme="light")
            page=context.new_page()
            errors=[]
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.goto("http://127.0.0.1:18765/")
            page.wait_for_selector("#loginForm")
            page.set_viewport_size({"width":390,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
            page.set_viewport_size({"width":1440,"height":960})
            page.get_by_label("Benutzername").fill("foto")
            page.get_by_label("Passwort",exact=True).fill(fixture.password)
            page.get_by_role("button",name="Anmelden",exact=True).click()
            page.wait_for_url("http://127.0.0.1:18765/")
            page.get_by_role("button",name="Scan starten").click()
            page.wait_for_function("document.getElementById('metricExact').textContent === '2'",timeout=15000)
            page.wait_for_selector(".member img")
            page.locator("#themeToggle").click()
            page.wait_for_function("document.documentElement.dataset.theme === 'dark'")
            page.locator("#themeToggle").click()
            page.wait_for_function("document.documentElement.dataset.theme === 'light'")
            page.locator("#navToggle").click()
            assert not page.locator("#archiveNavigation").is_visible()
            page.locator("#navToggle").click()
            assert page.locator("#archiveNavigation").is_visible()
            for width in (320,390,768,1440):
                page.set_viewport_size({"width":width,"height":960})
                assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"),width
            page.screenshot(path="../ui-test.png",full_page=True)
            page.get_by_role("button",name="Ähnliche Fotos").click()
            page.wait_for_selector(".member.keeper")
            page.get_by_role("button",name="Vergleichen",exact=True).first.click()
            page.wait_for_selector("dialog[open] .compare-table")
            page.locator("#closeModal").click()
            page.get_by_role("button",name="In Quarantäne").first.click()
            page.get_by_role("button",name="Datei verschieben").click()
            page.wait_for_function("document.getElementById('toast').textContent.includes('verschoben')")
            page.locator('[data-tab="moves"]').click()
            page.get_by_role("button",name="Wiederherstellen",exact=True).first.click()
            page.get_by_role("dialog").get_by_role("button",name="Wiederherstellen",exact=True).click()
            page.wait_for_function("document.getElementById('toast').textContent.includes('wiederhergestellt')")
            page.set_viewport_size({"width":390,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
            page.screenshot(path="../ui-mobile-test.png",full_page=True)
            page.locator("#adminLink").click()
            page.wait_for_selector("#section-users:not(.hidden)")
            for width in (320,390,768,1440):
                page.set_viewport_size({"width":width,"height":960})
                assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"),width
            page.locator('[data-section="targets"]').click()
            page.wait_for_selector("#selectedFolders .selected-item")
            page.locator('[data-section="mode"]').click()
            page.wait_for_selector("#section-mode:not(.hidden)")
            assert not errors,errors
            browser.close()
        print("Chromium UI smoke test OK")
    finally:
        server.should_exit=True
        thread.join(timeout=3)
        fixture.tearDown()

if __name__=="__main__":main()
