from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_e2e_offline_pwa_chat_git_arena_and_admin_copilot(tmp_path: Path):
    """
    Launch live uvicorn serving the built React SPA and drive it via headless Chromium.
    Asserts ZERO external network requests (100% offline guarantee).
    """
    from playwright.sync_api import sync_playwright

    data_dir = tmp_path / "e2e_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env["DATA_DIR"] = str(data_dir)
    env["DATABASE_URL"] = ""
    env["SECRET_KEY"] = "e2e-test-secret-key-at-least-32-chars"
    env["INITIAL_ADMIN_PASSWORD"] = "Admin@123456"

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.backend.main:app", "--host", "127.0.0.1", "--port", str(port)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        # Wait until /health responds
        ready = False
        for _ in range(40):
            try:
                r = httpx.get(f"{base_url}/health", timeout=1.0)
                if r.status_code == 200:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(0.25)
        assert ready, "Server did not become ready in time"

        external_urls: list[str] = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()

            def on_request(req):
                u = req.url
                if not (u.startswith(base_url) or u.startswith("data:") or u.startswith("blob:")):
                    external_urls.append(u)

            page.on("request", on_request)
            page.goto(base_url, wait_until="networkidle")

            # 1. Login as seeded admin
            page.locator("input[type='text']").fill("admin")
            page.locator("input[type='password']").fill("Admin@123456")
            page.locator("button[type='submit']").click()

            # 2. Mandatory initial password change
            page.get_by_text("تغییر رمز اولیه ادمین الزامی است").wait_for(timeout=10000)
            pw_inputs = page.locator("input[type='password']")
            pw_inputs.nth(0).fill("Admin@123456")
            pw_inputs.nth(1).fill("NewAdminPass@99")
            page.locator("button[type='submit']").click()

            # 3. Chat interface loaded -> send a prompt & observe streamed response
            textarea = page.locator("textarea").first
            textarea.wait_for(timeout=10000)
            textarea.fill("سلام، یک تست آفلاین انجام بده")
            textarea.press("Enter")
            page.get_by_text("hamta-offline-pro").first.wait_for(timeout=15000)

            # 4. Toggle RTL / LTR
            lang_btn = page.locator("button[title='FA/EN']")
            lang_btn.click()
            assert page.evaluate("document.documentElement.dir") == "ltr"
            lang_btn.click()
            assert page.evaluate("document.documentElement.dir") == "rtl"

            # 5. Open Conversation Git modal
            page.locator("button[title*='گیت گفتگو'], button[title*='Conversation Git']").click()
            page.get_by_text("Fork").first.wait_for(timeout=5000)
            page.locator("button").filter(has=page.locator("svg.lucide-x")).click()

            # 6. Switch to Arena tab
            page.get_by_text("آرنا مدل‌ها").click()
            page.get_by_text("جدول رتبه‌بندی Elo").wait_for(timeout=5000)

            # 7. Switch to Admin Panel & test Admin Copilot
            page.get_by_text("پنل مدیریت").click()
            page.get_by_text("دستیار هوشمند ادمین (Copilot)").click()
            page.locator("input[placeholder*='دستور']").fill("سهمیه سطح ۲ را ۲۵ کن")
            page.get_by_text("پیش‌نمایش تغییرات").click()
            page.get_by_text("تایید و اعمال نهایی").wait_for(timeout=5000)

            browser.close()

        assert external_urls == [], f"External network requests detected: {external_urls}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
