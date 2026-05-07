#!/usr/bin/env python3
import os
import sys
import subprocess
import time
import re
from pathlib import Path

# =========================
# ENV SETUP (WINDOWS)
# =========================
VENV_DIR = ".venv"

def create_and_activate_env():
    python_bin = os.path.join(VENV_DIR, "Scripts", "python.exe")
    if not os.path.exists(VENV_DIR):
        print("🔧 Creating virtual environment...")
        subprocess.check_call([sys.executable, "-m", "venv", VENV_DIR])
        subprocess.check_call([python_bin, "-m", "pip", "install", "--upgrade", "pip"])
        subprocess.check_call([python_bin, "-m", "pip", "install", "onnxruntime", "--extra-index-url", "https://aiinfra.pkgs.visualstudio.com/PublicPackages/_packaging/ORT-Nightly/pypi/simple/"])
        subprocess.check_call([python_bin, "-m", "pip", "install", "playwright", "pytest-playwright", "ddddocr", "Pillow"])
        subprocess.check_call([python_bin, "-m", "playwright", "install", "chromium"])

    if sys.executable.lower() != os.path.abspath(python_bin).lower():
        subprocess.run([python_bin] + sys.argv)
        sys.exit()

create_and_activate_env()

# =========================
# IMPORTS & FIXES
# =========================
from playwright.sync_api import sync_playwright, expect
from PIL import Image

if not hasattr(Image, 'ANTIALIAS'):
    Image.ANTIALIAS = Image.LANCZOS

import ddddocr  

# =========================
# CONFIG
# =========================
BASE_URL = "https://voterlist.co.in/uttarkashi/"
BASE_DOWNLOAD_DIR = r"P:\Data Collection\uttarkashi" #Name accordingly
ROLL_TYPE = "2" #0-> Supplement Roll, 1-> Draft Roll, 2-> Final Roll 
os.makedirs(BASE_DOWNLOAD_DIR, exist_ok=True)

ocr = ddddocr.DdddOcr()
current_ac_dir = BASE_DOWNLOAD_DIR
# Global queue to track the names of the parts currently being downloaded
current_batch_names = []

# =========================
# HELPERS
# =========================

def clean_file_name(name):
    """Cleans names to be valid Windows filenames."""
    name = name.replace('\n', ' ').replace('\r', ' ').replace('\t', ' ')
    # Remove Hindi/Unicode for safety in filenames if desired, 
    # but Windows supports Unicode. We'll just strip illegal chars.
    name = re.sub(r'[\\/*?:"<>|]', "", name)
    return re.sub(r'\s+', " ", name).strip()

def solve_captcha(page):
    try:
        captcha_img = page.locator("#wzCaptchaImg")
        captcha_img.wait_for(state="visible", timeout=5000)
        img_bytes = captcha_img.screenshot()
        res = ocr.classification(img_bytes)
        return res.strip()
    except:
        return ""

def monitor_progress(page):
    last_text = ""
    while page.locator("#wzProgressOverlay").is_visible():
        try:
            current_text = page.locator("#rkMiniLog").inner_text()
            if current_text != last_text:
                print(f"📊 Progress: {current_text}")
                last_text = current_text
            if "Complete" in page.locator("#progress-heading").inner_text():
                break
            time.sleep(0.5)
        except:
            break

def handle_wizard(page):
    page.locator(".rk-year-tab[data-year='2025']").click()
    roll_dropdown = page.locator("#wzRoll")
    
    roll_ok = False
    for _ in range(5):
        if not roll_dropdown.is_disabled():
            roll_dropdown.select_option(ROLL_TYPE)
            roll_ok = True; break
        retry = page.locator(".retry-roll")
        if retry.is_visible(): retry.click()
        time.sleep(1)
    if not roll_ok: return False

    lang_dropdown = page.locator("#wzLang")
    lang_ok = False
    for _ in range(5):
        if not lang_dropdown.is_disabled() and lang_dropdown.locator("option[value='HIN']").count() > 0:
            lang_ok = True; break
        retry_lang = page.locator("a.retry-lang")
        if retry_lang.is_visible(): retry_lang.click()
        time.sleep(1)
    if not lang_ok: return False

    lang_dropdown.select_option("HIN")
    lang_dropdown.dispatch_event("change")
    page.locator("#wzCaptchaSection").wait_for(state="visible")

    for attempt in range(15):
        captcha_val = solve_captcha(page)
        if len(captcha_val) == 6:
            input_field = page.locator("#wzCaptchaInput")
            input_field.fill("")
            input_field.type(captcha_val, delay=50)
            start_btn = page.locator("#wzStartDownload")
            
            if start_btn.is_enabled(timeout=2000):
                start_btn.click()
                time.sleep(3)
                if page.locator("#wzProgressOverlay").is_visible():
                    return True
        page.locator("#wzRefreshCaptcha").click()
        time.sleep(1.5)
    return False

# =========================
# MAIN FLOW
# =========================

def run():
    global current_ac_dir, current_batch_names
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

        def handle_download(download):
            global current_batch_names
            # Pick the first name in the queue
            if current_batch_names:
                friendly_name = current_batch_names.pop(0)
                # Ensure it ends with .pdf
                final_name = f"{friendly_name}.pdf"
            else:
                final_name = download.suggested_filename
            
            save_path = os.path.join(current_ac_dir, clean_file_name(final_name))
            print(f"💾 Saving as: {final_name}")
            download.save_as(save_path)

        page.on("download", handle_download)
        page.goto(BASE_URL)
        page.wait_for_selector(".ac-grid a")

        ac_links = page.locator(".ac-grid a")
        ac_data = [{"url": ac_links.nth(i).get_attribute("href"), 
                   "name": clean_file_name(ac_links.nth(i).inner_text())} 
                   for i in range(ac_links.count())]

        for data in ac_data:
            current_ac_dir = os.path.join(BASE_DOWNLOAD_DIR, data["name"])
            os.makedirs(current_ac_dir, exist_ok=True)
            
            print(f"\n➡️ Constituency: {data['name']}")
            page.goto(data["url"])
            page.wait_for_selector(".ac-part-list input[type='checkbox']")
            
            checkboxes = page.locator(".ac-part-list input[type='checkbox']")
            total = checkboxes.count()

            for i in range(0, total, 10):
                # Clear queue for the new batch
                current_batch_names = []
                
                # Uncheck all
                page.evaluate("() => document.querySelectorAll('.ac-part-list input:checked').forEach(el => el.checked = false)")
                
                limit = min(i + 10, total)
                print(f"☑️ Selecting Parts {i+1} to {limit}...")
                
                for j in range(i, limit):
                    cb = checkboxes.nth(j)
                    cb.check()
                    # Capture the label text (usually the text of the parent or sibling element)
                    # We use evaluate to get the label text specifically associated with the checkbox ID
                    part_label = page.evaluate(f"""() => {{
                        const input = document.querySelectorAll('.ac-part-list input')[{j}];
                        return input.parentElement.innerText.trim();
                    }}""")
                    current_batch_names.append(clean_file_name(part_label))

                page.locator("#proceedBtn").click()

                if handle_wizard(page):
                    monitor_progress(page)
                
                try:
                    page.locator("#wzCancelDownload").click()
                    page.locator("#wzProgressOverlay").wait_for(state="hidden")
                except: pass

        browser.close()

if __name__ == "__main__":
    run()