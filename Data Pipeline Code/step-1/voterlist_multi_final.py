#!/usr/bin/env python3
import os
import sys
import subprocess
import time
import re
import logging
from pathlib import Path
from multiprocessing import Pool, cpu_count
from datetime import datetime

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
from playwright.sync_api import sync_playwright
from PIL import Image
import warnings

if not hasattr(Image, 'ANTIALIAS'):
    Image.ANTIALIAS = Image.LANCZOS

import ddddocr

# Suppress ONNX Runtime warnings
os.environ['ORT_LOGGING_LEVEL'] = '3'
warnings.filterwarnings('ignore', category=Warning)

# =========================
# CONFIG
# =========================
BASE_URL = "https://voterlist.co.in/chamoli/"
BASE_DOWNLOAD_DIR = r"P:\Data Collection\2025\Uttarakhand\chamoli"
ROLL_TYPE = "2"
MAX_WORKERS = 3  # Number of parallel downloads (adjust based on your system)

os.makedirs(BASE_DOWNLOAD_DIR, exist_ok=True)

# Create logs directory
LOGS_DIR = os.path.join(BASE_DOWNLOAD_DIR, "logs")
os.makedirs(LOGS_DIR, exist_ok=True)

# =========================
# LOGGING SETUP
# =========================

def setup_logger(constituency_name, process_id):
    """Setup a separate logger for each worker process"""
    logger = logging.getLogger(f"Worker-{process_id}")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    
    # Create file handler for this specific constituency
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = os.path.join(LOGS_DIR, f"{constituency_name}_{timestamp}_PID{process_id}.log")
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setLevel(logging.INFO)
    
    # Create console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    
    # Create formatters
    file_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    console_formatter = logging.Formatter(
        '%(asctime)s [PID %(process)d] [%(name)s] %(message)s',
        datefmt='%H:%M:%S'
    )
    
    file_handler.setFormatter(file_formatter)
    console_handler.setFormatter(console_formatter)
    
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    
    return logger

def setup_main_logger():
    """Setup logger for main process"""
    logger = logging.getLogger("MainProcess")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = os.path.join(LOGS_DIR, f"main_process_{timestamp}.log")
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setLevel(logging.INFO)
    
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    
    formatter = logging.Formatter(
        '%(asctime)s - [MAIN] - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)
    
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    
    return logger

# =========================
# HELPERS
# =========================

def clean_file_name(name):
    """Cleans names to be valid Windows filenames."""
    name = name.replace('\n', ' ').replace('\r', ' ').replace('\t', ' ')
    name = re.sub(r'[\\/*?:"<>|]', "", name)
    return re.sub(r'\s+', " ", name).strip()

def solve_captcha(page, ocr, logger):
    try:
        captcha_img = page.locator("#wzCaptchaImg")
        captcha_img.wait_for(state="visible", timeout=5000)
        img_bytes = captcha_img.screenshot()
        res = ocr.classification(img_bytes)
        return res.strip()
    except Exception as e:
        logger.warning(f"Captcha solving failed: {str(e)}")
        return ""

def monitor_progress(page, logger):
    last_text = ""
    while page.locator("#wzProgressOverlay").is_visible():
        try:
            current_text = page.locator("#rkMiniLog").inner_text()
            if current_text != last_text:
                logger.info(f"Progress: {current_text}")
                last_text = current_text
            if "Complete" in page.locator("#progress-heading").inner_text():
                logger.info("Download complete!")
                break
            time.sleep(0.5)
        except:
            break

def handle_wizard(page, ocr, logger):
    logger.info("Starting wizard process...")
    page.locator(".rk-year-tab[data-year='2025']").click()
    roll_dropdown = page.locator("#wzRoll")
    
    roll_ok = False
    for attempt in range(5):
        if not roll_dropdown.is_disabled():
            roll_dropdown.select_option(ROLL_TYPE)
            roll_ok = True
            logger.info("Roll type selected successfully")
            break
        retry = page.locator(".retry-roll")
        if retry.is_visible():
            retry.click()
            logger.warning(f"Retrying roll selection (attempt {attempt + 1})")
        time.sleep(1)
    if not roll_ok:
        logger.error("Failed to select roll type")
        return False

    lang_dropdown = page.locator("#wzLang")
    lang_ok = False
    for attempt in range(5):
        if not lang_dropdown.is_disabled() and lang_dropdown.locator("option[value='HIN']").count() > 0:
            lang_ok = True
            break
        retry_lang = page.locator("a.retry-lang")
        if retry_lang.is_visible():
            retry_lang.click()
            logger.warning(f"Retrying language selection (attempt {attempt + 1})")
        time.sleep(1)
    if not lang_ok:
        logger.error("Failed to load language options")
        return False

    lang_dropdown.select_option("HIN")
    lang_dropdown.dispatch_event("change")
    logger.info("Language set to Hindi")
    page.locator("#wzCaptchaSection").wait_for(state="visible")

    for attempt in range(15):
        captcha_val = solve_captcha(page, ocr, logger)
        if len(captcha_val) == 6:
            input_field = page.locator("#wzCaptchaInput")
            input_field.fill("")
            input_field.type(captcha_val, delay=50)
            start_btn = page.locator("#wzStartDownload")
            
            if start_btn.is_enabled(timeout=2000):
                start_btn.click()
                logger.info(f"Download started with captcha: {captcha_val}")
                time.sleep(3)
                if page.locator("#wzProgressOverlay").is_visible():
                    return True
        page.locator("#wzRefreshCaptcha").click()
        time.sleep(1.5)
    
    logger.error("Failed to solve captcha after 15 attempts")
    return False

# =========================
# WORKER FUNCTION
# =========================

def process_constituency(ac_data):
    """Process a single constituency - this runs in a separate process"""
    # Suppress ONNX warnings for this process
    os.environ['ORT_LOGGING_LEVEL'] = '3'
    warnings.filterwarnings('ignore', category=Warning)
    
    pid = os.getpid()
    logger = setup_logger(ac_data["name"], pid)
    
    ocr = ddddocr.DdddOcr()  # Create OCR instance per process
    current_batch_names = []
    
    ac_dir = os.path.join(BASE_DOWNLOAD_DIR, ac_data["name"])
    os.makedirs(ac_dir, exist_ok=True)
    
    logger.info(f"={'='*60}")
    logger.info(f"Starting Constituency: {ac_data['name']}")
    logger.info(f"={'='*60}")
    
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            args=[
                "--disable-blink-features=AutomationControlled", 
                "--start-maximized"
            ]
        )
        context = browser.new_context(
            accept_downloads=True,
            ignore_https_errors=True,  # <--- CRITICAL: Allows connection to the IP with bad cert
            viewport={"width": 1920, "height": 1080},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        def handle_download(download):
            nonlocal current_batch_names
            if current_batch_names:
                friendly_name = current_batch_names.pop(0)
                final_name = f"{friendly_name}.pdf"
            else:
                final_name = download.suggested_filename
            
            save_path = os.path.join(ac_dir, clean_file_name(final_name))
            logger.info(f"Saving file: {final_name}")
            download.save_as(save_path)

        page.on("download", handle_download)
        
        try:
            logger.info(f"Navigating to: {ac_data['url']}")
            page.goto(ac_data["url"])
            page.wait_for_selector(".ac-part-list input[type='checkbox']", timeout=30000)
            
            checkboxes = page.locator(".ac-part-list input[type='checkbox']")
            total = checkboxes.count()
            
            logger.info(f"Found {total} parts")

            for i in range(0, total, 10):
                current_batch_names = []
                
                # Uncheck all
                page.evaluate("() => document.querySelectorAll('.ac-part-list input:checked').forEach(el => el.checked = false)")
                
                limit = min(i + 10, total)
                logger.info(f"Selecting Parts {i+1} to {limit}...")
                
                for j in range(i, limit):
                    cb = checkboxes.nth(j)
                    cb.check()
                    part_label = page.evaluate(f"""() => {{
                        const input = document.querySelectorAll('.ac-part-list input')[{j}];
                        return input.parentElement.innerText.trim();
                    }}""")
                    current_batch_names.append(clean_file_name(part_label))

                page.locator("#proceedBtn").click()

                if handle_wizard(page, ocr, logger):
                    monitor_progress(page, logger)
                else:
                    logger.error(f"Wizard handling failed for batch {i+1}-{limit}")
                
                try:
                    page.locator("#wzCancelDownload").click()
                    page.locator("#wzProgressOverlay").wait_for(state="hidden")
                    logger.info("Batch completed, returning to selection")
                except Exception as e:
                    logger.warning(f"Error closing wizard: {str(e)}")

            logger.info("="*60)
            logger.info(f"✅ COMPLETED: {ac_data['name']}")
            logger.info("="*60)
            return {"status": "success", "name": ac_data['name']}
            
        except Exception as e:
            logger.error("="*60)
            logger.error(f"❌ ERROR: {str(e)}")
            logger.error("="*60)
            logger.exception("Full traceback:")
            return {"status": "error", "name": ac_data['name'], "error": str(e)}
        finally:
            browser.close()
            logger.info(f"Browser closed")
    
    return ac_data['name']

# =========================
# MAIN FLOW
# =========================

def run():
    main_logger = setup_main_logger()
    main_logger.info("="*70)
    main_logger.info("🚀 Starting multiprocessing voter list downloader")
    main_logger.info("="*70)
    main_logger.info(f"Base URL: {BASE_URL}")
    main_logger.info(f"Download Directory: {BASE_DOWNLOAD_DIR}")
    main_logger.info(f"Logs Directory: {LOGS_DIR}")
    main_logger.info(f"Max Workers: {MAX_WORKERS}")
    
    # First, collect all constituency data
    main_logger.info("Collecting constituency information...")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_page()
        page.goto(BASE_URL)
        page.wait_for_selector(".ac-grid a")

        ac_links = page.locator(".ac-grid a")
        ac_data = []
        for i in range(ac_links.count()):
            ac_data.append({
                "url": ac_links.nth(i).get_attribute("href"), 
                "name": clean_file_name(ac_links.nth(i).inner_text())
            })
            main_logger.info(f"  Found: {ac_data[-1]['name']}")
        
        browser.close()
    
    main_logger.info("="*70)
    main_logger.info(f"📊 Found {len(ac_data)} constituencies")
    main_logger.info(f"🔧 Using {MAX_WORKERS} parallel workers")
    main_logger.info("="*70)
    
    start_time = time.time()
    
    # Process constituencies in parallel
    with Pool(processes=MAX_WORKERS) as pool:
        results = pool.map(process_constituency, ac_data)
    
    end_time = time.time()
    duration = end_time - start_time
    
    # Summary
    main_logger.info("="*70)
    main_logger.info("✨ All constituencies processed!")
    main_logger.info("="*70)
    
    success_count = sum(1 for r in results if isinstance(r, dict) and r.get("status") == "success")
    error_count = len(results) - success_count
    
    main_logger.info(f"✅ Successful: {success_count}")
    main_logger.info(f"❌ Failed: {error_count}")
    main_logger.info(f"⏱️  Total time: {duration/60:.2f} minutes")
    main_logger.info(f"📁 Files saved to: {BASE_DOWNLOAD_DIR}")
    main_logger.info(f"📋 Logs saved to: {LOGS_DIR}")
    
    if error_count > 0:
        main_logger.warning("Failed constituencies:")
        for r in results:
            if isinstance(r, dict) and r.get("status") == "error":
                main_logger.warning(f"  - {r['name']}: {r.get('error', 'Unknown error')}")
    
    main_logger.info("="*70)

if __name__ == "__main__":
    run()