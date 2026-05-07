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
BASE_URL = "https://voterlist.co.in/uttarkashi/"
BASE_DOWNLOAD_DIR = r"P:\Data Collection\2025\Uttarakhand\uttarkashi"
ROLL_TYPE = "2"
MAX_WORKERS = 3  # Start with 1 for testing, increase after it works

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
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = os.path.join(LOGS_DIR, f"{constituency_name}_{timestamp}_PID{process_id}.log")
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setLevel(logging.INFO)
    
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    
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
        
        # Wait a moment for image to fully load
        time.sleep(0.5)
        
        img_bytes = captcha_img.screenshot()
        res = ocr.classification(img_bytes)
        
        # Clean the result - remove spaces and non-alphanumeric characters
        cleaned = ''.join(c for c in res if c.isalnum()).strip()
        
        logger.info(f"Raw OCR result: '{res}' -> Cleaned: '{cleaned}'")
        return cleaned
    except Exception as e:
        logger.warning(f"Captcha solving failed: {str(e)}")
        return ""

def monitor_progress(page, logger):
    """Monitor download progress and wait for completion"""
    last_text = ""
    logger.info("Monitoring download progress...")
    
    # Wait a moment for progress to start
    time.sleep(2)
    
    # Monitor for up to 5 minutes (generous timeout for large downloads)
    max_wait = 300  # 5 minutes
    start_time = time.time()
    
    while time.time() - start_time < max_wait:
        try:
            # Check if overlay is still visible
            if not page.locator("#wzProgressOverlay").is_visible():
                logger.info("Progress overlay disappeared")
                break
                
            # Get progress text
            try:
                current_text = page.locator("#rkMiniLog").inner_text(timeout=2000)
                if current_text != last_text:
                    elapsed = int(time.time() - start_time)
                    logger.info(f"[{elapsed}s] Progress: {current_text}")
                    last_text = current_text
            except:
                pass
            
            # Check for completion
            try:
                heading = page.locator("#progress-heading").inner_text(timeout=2000)
                if "Complete" in heading or "complete" in heading.lower():
                    logger.info("✅ Download marked as complete!")
                    time.sleep(2)  # Wait a bit more to ensure files are saved
                    break
            except:
                pass
            
            time.sleep(1)  # Check every second
            
        except Exception as e:
            logger.warning(f"Error monitoring progress: {str(e)}")
            time.sleep(1)
    
    elapsed = int(time.time() - start_time)
    if elapsed >= max_wait:
        logger.warning(f"Progress monitoring timed out after {max_wait}s")
    else:
        logger.info(f"Progress monitoring completed in {elapsed}s")

def force_close_overlays(page, logger):
    """Force close any blocking overlays"""
    try:
        page.evaluate("""() => {
            const wzOverlay = document.querySelector('#wzProgressOverlay');
            const rkOverlay = document.querySelector('#rkModalOverlay');
            const rkModal = document.querySelector('#rkModal');
            if (wzOverlay) wzOverlay.style.display = 'none';
            if (rkOverlay) rkOverlay.style.display = 'none';
            if (rkModal) rkModal.style.display = 'none';
        }""")
        logger.info("Force-closed overlays via JavaScript")
    except Exception as e:
        logger.warning(f"Could not force close overlays: {str(e)}")

def handle_wizard(page, ocr, logger):
    logger.info("Starting wizard process...")
    
    # Wait for wizard to be fully visible
    page.locator("#rkModal").wait_for(state="visible", timeout=10000)
    time.sleep(1.5)  # Give it a moment to fully render
    
    # Select year 2025 - human-like
    logger.info("Selecting year 2025...")
    time.sleep(0.5)
    page.locator(".rk-year-tab[data-year='2025']").click()
    logger.info("Selected year 2025")
    time.sleep(1.5)  # Wait like a human would
    
    # Handle Roll type selection
    roll_dropdown = page.locator("#wzRoll")
    roll_ok = False
    for attempt in range(5):
        time.sleep(0.8)  # Human pause before interacting
        if not roll_dropdown.is_disabled():
            logger.info(f"Selecting roll type (attempt {attempt + 1})...")
            roll_dropdown.click()
            time.sleep(0.5)
            roll_dropdown.select_option(ROLL_TYPE)
            time.sleep(0.5)
            roll_ok = True
            logger.info(f"Roll type selected successfully (attempt {attempt + 1})")
            break
        retry = page.locator(".retry-roll")
        if retry.is_visible():
            retry.click()
            logger.warning(f"Retrying roll selection (attempt {attempt + 1})")
        time.sleep(2)
    
    if not roll_ok:
        logger.error("Failed to select roll type")
        return False

    time.sleep(1)  # Pause before language selection
    
    # Handle Language selection with more retries
    lang_dropdown = page.locator("#wzLang")
    lang_ok = False
    for attempt in range(15):
        try:
            time.sleep(0.8)  # Human pause
            if not lang_dropdown.is_disabled():
                # Check if Hindi option is available
                hin_option = lang_dropdown.locator("option[value='HIN']")
                if hin_option.count() > 0:
                    logger.info(f"Selecting language (attempt {attempt + 1})...")
                    lang_dropdown.click()
                    time.sleep(0.5)
                    lang_dropdown.select_option("HIN")
                    time.sleep(0.3)
                    # Trigger change event
                    lang_dropdown.dispatch_event("change")
                    lang_ok = True
                    logger.info(f"Language set to Hindi (attempt {attempt + 1})")
                    break
        except Exception as e:
            logger.warning(f"Language selection attempt {attempt + 1} error: {str(e)}")
        
        # Try to click retry button
        retry_lang = page.locator("a.retry-lang")
        if retry_lang.is_visible():
            try:
                retry_lang.click()
                logger.warning(f"Clicked retry language button (attempt {attempt + 1})")
            except:
                pass
        
        time.sleep(2)
    
    if not lang_ok:
        logger.error("Failed to load language options after 15 attempts")
        return False

    time.sleep(1.5)  # Pause before captcha section
    
    # Wait for captcha section to be fully loaded
    try:
        page.locator("#wzCaptchaSection").wait_for(state="visible", timeout=10000)
        logger.info("Captcha section visible")
        time.sleep(1.5)
    except Exception as e:
        logger.error(f"Captcha section not visible: {str(e)}")
        return False

    # Captcha solving loop - now returns "refresh" signal on failure
    for attempt in range(5):  # Reduced attempts before page refresh
        logger.info(f"Captcha attempt {attempt + 1}/5")
        
        captcha_val = solve_captcha(page, ocr, logger)
        logger.info(f"Solved captcha: '{captcha_val}' (length: {len(captcha_val)})")
        
        if len(captcha_val) == 6:
            try:
                input_field = page.locator("#wzCaptchaInput")
                
                # Human-like interaction with input field
                time.sleep(0.5)  # Pause before clicking
                input_field.click()
                time.sleep(0.3)
                input_field.fill("")
                time.sleep(0.5)  # Pause after clearing
                
                # Type each character with human-like delay (250-350ms per character)
                logger.info("Typing captcha with human-like delays...")
                for i, char in enumerate(captcha_val):
                    input_field.type(char, delay=300)  # 300ms per character
                    time.sleep(0.08)  # Small pause between characters
                    logger.info(f"  Typed character {i+1}/6: '{char}'")
                
                logger.info(f"✅ Finished typing captcha: {captcha_val}")
                
                # Wait longer for automatic captcha validation to complete
                logger.info("Waiting for automatic captcha validation to complete...")
                time.sleep(5)  # Increased from 4 to 5 seconds - give server time to validate
                
                start_btn = page.locator("#wzStartDownload")
                
                # Wait for button to stop showing "Validating..." (up to 30 seconds)
                validation_timeout = 60  # Increased from 20 to 30 seconds
                validation_start = time.time()
                validation_complete = False
                
                while time.time() - validation_start < validation_timeout:
                    try:
                        button_text = start_btn.inner_text(timeout=1000)
                        is_enabled = start_btn.is_enabled()
                        elapsed = int(time.time() - validation_start)
                        logger.info(f"[{elapsed}s] Button state: '{button_text}' (Enabled: {is_enabled})")
                        
                        # If button is enabled and NOT validating anymore
                        if is_enabled and "validating" not in button_text.lower():
                            logger.info(f"✅ Captcha validated successfully after {elapsed} seconds!")
                            validation_complete = True
                            break
                        
                        # If still validating, wait longer
                        if "validating" in button_text.lower():
                            logger.info(f"Still validating... (waited {elapsed}s)")
                            time.sleep(2)  # Increased from 1.5 to 2 seconds
                        else:
                            # Button might be disabled or show different text
                            time.sleep(1)
                    except Exception as e:
                        logger.warning(f"Error checking button state: {str(e)}")
                        time.sleep(1)
                
                # Final check before clicking
                button_text = start_btn.inner_text()
                is_enabled = start_btn.is_enabled()
                logger.info(f"Final button state - Text: '{button_text}', Enabled: {is_enabled}")
                
                if validation_complete and is_enabled and "validating" not in button_text.lower():
                    # Human pause before clicking
                    time.sleep(0.8)
                    # Click to start download
                    logger.info("Clicking download button...")
                    start_btn.click(force=True)
                    logger.info(f"✅ Clicked download button with captcha: {captcha_val}")
                    
                    # Wait for progress overlay to appear
                    time.sleep(4)
                    if page.locator("#wzProgressOverlay").is_visible():
                        logger.info("✅ Progress overlay appeared - download initiated successfully!")
                        return True
                    else:
                        logger.warning("Progress overlay did not appear after clicking")
                        return "refresh"
                
                elif "validating" in button_text.lower():
                    logger.warning(f"Button still stuck in 'Validating' state after {validation_timeout}s")
                    logger.warning("This likely means the captcha was incorrect or server is very slow")
                    # Try refreshing captcha instead of page for this case
                    logger.info("Refreshing captcha to try again...")
                    time.sleep(0.5)
                    refresh_btn = page.locator("#wzRefreshCaptcha")
                    refresh_btn.click(force=True, timeout=5000)
                    time.sleep(2.5)
                    continue  # Try next captcha attempt
                
                else:
                    logger.warning(f"Button not ready - Text: '{button_text}', Enabled: {is_enabled}")
                    logger.warning("Captcha may have been rejected")
                    # Try refreshing captcha
                    logger.info("Refreshing captcha to try again...")
                    time.sleep(0.5)
                    refresh_btn = page.locator("#wzRefreshCaptcha")
                    refresh_btn.click(force=True, timeout=5000)
                    time.sleep(2.5)
                    continue
            
            except Exception as e:
                logger.warning(f"Error during captcha submission: {str(e)}")
                logger.exception("Full error:")
        
        # If captcha was wrong length, refresh and try again
        else:
            logger.warning(f"Captcha wrong length ({len(captcha_val)}), refreshing...")
        
        # Try to refresh captcha for next attempt within same wizard session
        try:
            time.sleep(0.5)
            refresh_btn = page.locator("#wzRefreshCaptcha")
            refresh_btn.click(force=True, timeout=5000)
            logger.info("Refreshed captcha for next attempt")
            time.sleep(2.5)
        except Exception as e:
            logger.warning(f"Could not refresh captcha: {str(e)}")
            force_close_overlays(page, logger)
            time.sleep(1)
    
    logger.warning("Failed all 5 captcha attempts in this wizard session - requesting page refresh")
    return "refresh"

# =========================
# WORKER FUNCTION
# =========================

def process_constituency(ac_data):
    """Process a single constituency - this runs in a separate process"""
    os.environ['ORT_LOGGING_LEVEL'] = '3'
    warnings.filterwarnings('ignore', category=Warning)
    
    pid = os.getpid()
    logger = setup_logger(ac_data["name"], pid)
    
    ocr = ddddocr.DdddOcr()
    current_batch_names = []
    
    ac_dir = os.path.join(BASE_DOWNLOAD_DIR, ac_data["name"])
    os.makedirs(ac_dir, exist_ok=True)
    
    logger.info(f"{'='*60}")
    logger.info(f"Starting Constituency: {ac_data['name']}")
    logger.info(f"{'='*60}")
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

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
                
                # Retry mechanism for page refresh
                max_page_retries = 3
                page_retry_count = 0
                batch_success = False
                
                while page_retry_count < max_page_retries and not batch_success:
                    try:
                        # Uncheck all
                        page.evaluate("() => document.querySelectorAll('.ac-part-list input:checked').forEach(el => el.checked = false)")
                        
                        limit = min(i + 10, total)
                        logger.info(f"Selecting Parts {i+1} to {limit} (Page attempt {page_retry_count + 1}/{max_page_retries})...")
                        
                        # Clear and rebuild batch names
                        current_batch_names = []
                        for j in range(i, limit):
                            time.sleep(0.3)  # Human-like delay between selections
                            cb = checkboxes.nth(j)
                            cb.check()
                            part_label = page.evaluate(f"""() => {{
                                const input = document.querySelectorAll('.ac-part-list input')[{j}];
                                return input.parentElement.innerText.trim();
                            }}""")
                            current_batch_names.append(clean_file_name(part_label))
                            logger.info(f"  ✓ Selected part {j-i+1}/{limit-i}: {part_label}")

                        logger.info(f"All {limit-i} parts selected, proceeding...")
                        time.sleep(1)  # Pause before clicking proceed
                        page.locator("#proceedBtn").click()
                        time.sleep(2.5)  # Wait for modal to open (increased from 2)

                        wizard_result = handle_wizard(page, ocr, logger)
                        
                        if wizard_result == True:
                            # Success - monitor and close
                            monitor_progress(page, logger)
                            try:
                                # Wait longer before trying to close wizard
                                logger.info("Download complete, waiting before closing wizard...")
                                time.sleep(5)  # Give it time to finalize
                                
                                # Check if cancel button is available
                                cancel_btn = page.locator("#wzCancelDownload")
                                if cancel_btn.is_visible(timeout=3000):
                                    cancel_btn.click()
                                    logger.info("Clicked cancel button")
                                    page.locator("#wzProgressOverlay").wait_for(state="hidden", timeout=15000)
                                    logger.info("✅ Batch completed, returning to selection")
                                else:
                                    logger.info("Cancel button not visible, force closing...")
                                    force_close_overlays(page, logger)
                                
                                time.sleep(3)  # Wait before next batch
                                batch_success = True
                            except Exception as e:
                                logger.warning(f"Error closing wizard: {str(e)}")
                                logger.info("Waiting a bit more before force closing...")
                                time.sleep(3)
                                force_close_overlays(page, logger)
                                time.sleep(3)
                                batch_success = True  # Still consider it success if download completed
                        
                        elif wizard_result == "refresh":
                            # Need to refresh page and retry
                            logger.warning(f"⟳ Wizard requested page refresh (attempt {page_retry_count + 1})")
                            
                            # Wait a bit before closing overlays
                            time.sleep(2)
                            force_close_overlays(page, logger)
                            time.sleep(2)
                            
                            # Reload the page
                            logger.info(f"🔄 Refreshing page and retrying batch {i+1}-{limit}...")
                            page.reload()
                            page.wait_for_selector(".ac-part-list input[type='checkbox']", timeout=30000)
                            
                            # Re-get checkboxes after reload
                            checkboxes = page.locator(".ac-part-list input[type='checkbox']")
                            time.sleep(3)  # Wait for page to fully load
                            
                            page_retry_count += 1
                        
                        else:
                            # False - complete failure
                            logger.error(f"❌ Wizard handling completely failed for batch {i+1}-{limit}")
                            time.sleep(2)
                            force_close_overlays(page, logger)
                            page_retry_count += 1
                            
                            if page_retry_count < max_page_retries:
                                logger.info(f"🔄 Refreshing page and retrying batch {i+1}-{limit}...")
                                time.sleep(2)
                                page.reload()
                                page.wait_for_selector(".ac-part-list input[type='checkbox']", timeout=30000)
                                checkboxes = page.locator(".ac-part-list input[type='checkbox']")
                                time.sleep(3)
                    
                    except Exception as e:
                        logger.error(f"Error in batch processing: {str(e)}")
                        time.sleep(2)
                        force_close_overlays(page, logger)
                        page_retry_count += 1
                        
                        if page_retry_count < max_page_retries:
                            logger.info(f"🔄 Refreshing page after error and retrying batch {i+1}-{limit}...")
                            time.sleep(2)
                            page.reload()
                            page.wait_for_selector(".ac-part-list input[type='checkbox']", timeout=30000)
                            checkboxes = page.locator(".ac-part-list input[type='checkbox']")
                            time.sleep(3)
                
                if not batch_success:
                    logger.error(f"❌ Batch {i+1}-{limit} failed after {max_page_retries} page refresh attempts")
                    # Continue to next batch instead of failing entire constituency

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