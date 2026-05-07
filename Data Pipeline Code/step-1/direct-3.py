#!/usr/bin/env python3
import os
import sys
import subprocess
import time
import re
import logging
from pathlib import Path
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
# CONFIG - CHANGE THESE AS NEEDED
# =========================
BASE_URL = "https://voters.eci.gov.in/download-eroll"
BASE_DOWNLOAD_DIR = r"P:\Data Collection\2025\Uttarakhand\Uttarkashi"
STATE_CODE = "S28"  # Uttarakhand
STATE_NAME = "Uttarakhand"
YEAR = "2025"
ROLL_TYPE = "S28-2025-FIR"  # Final Roll - 2025
# Options: "S28-2025-SUPP-4" (Supplement-4), "S28-2025-DR" (Draft Roll), "S28-2025-FIR" (Final Roll)

# Manual list of assembly constituencies to process
# Format: (name, start_part, end_part) or just name for all parts
# Examples:
#   "21 - Dehradun Cantonment" - downloads all parts
#   ("21 - Dehradun Cantonment", 1, 50) - downloads parts 1 to 50
#   ("22 - Mussoorie", 25, None) - downloads from part 25 to end
AC_LIST = [
    ("2 - Yamunotri", 1, None) # Example: download parts 1-10 only
]

# =========================
# SINGLE AC MODE SUPPORT (for parallel wrapper)
# =========================
if 'SINGLE_AC_MODE' in os.environ:
    single_ac = os.environ['SINGLE_AC_MODE']
    AC_LIST = [single_ac]
    print(f"Running in SINGLE-AC mode for: {single_ac}")

os.makedirs(BASE_DOWNLOAD_DIR, exist_ok=True)

# Create logs directory
LOGS_DIR = os.path.join(BASE_DOWNLOAD_DIR, "logs")
os.makedirs(LOGS_DIR, exist_ok=True)

# =========================
# LOGGING SETUP
# =========================

def setup_logger(constituency_name):
    """Setup logger for the process"""
    logger = logging.getLogger(f"Downloader")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = os.path.join(LOGS_DIR, f"{constituency_name}_{timestamp}.log")
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setLevel(logging.INFO)
    
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    
    file_formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    console_formatter = logging.Formatter(
        '%(asctime)s - %(message)s',
        datefmt='%H:%M:%S'
    )
    
    file_handler.setFormatter(file_formatter)
    console_handler.setFormatter(console_formatter)
    
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    
    return logger

# =========================
# HELPERS
# =========================

def parse_ac_config(ac_item):
    """Parse AC configuration to extract name and part range"""
    if isinstance(ac_item, str):
        # Just a name, download all parts
        return ac_item, None, None
    elif isinstance(ac_item, tuple):
        # (name, start, end)
        name = ac_item[0]
        start = ac_item[1] if len(ac_item) > 1 else None
        end = ac_item[2] if len(ac_item) > 2 else None
        return name, start, end
    else:
        raise ValueError(f"Invalid AC config: {ac_item}")

def clean_file_name(name):
    """Cleans names to be valid Windows filenames."""
    name = name.replace('\n', ' ').replace('\r', ' ').replace('\t', ' ')
    name = re.sub(r'[\\/*?:"<>|]', "", name)
    return re.sub(r'\s+', " ", name).strip()

def solve_captcha(page, ocr, logger):
    try:
        # Find captcha image by looking for base64 image
        captcha_img = page.locator("img[src^='data:image']")
        captcha_img.wait_for(state="visible", timeout=5000)
        img_bytes = captcha_img.screenshot()
        res = ocr.classification(img_bytes)
        return res.strip()
    except Exception as e:
        logger.warning(f"Captcha solving failed: {str(e)}")
        return ""

def setup_initial_selections(page, logger):
    """Setup state, year, and roll type selections (no district)"""
    try:
        logger.info("Setting up initial selections...")
        
        # Select State
        page.locator('select[name="stateCode"]').select_option(STATE_CODE)
        logger.info(f"Selected state: {STATE_NAME}")
        time.sleep(1)
        
        # Select Year
        page.locator('select[name="revyear"]').select_option(YEAR)
        logger.info(f"Selected year: {YEAR}")
        time.sleep(1)
        
        # Select Roll Type
        page.locator('select[name="roleType"]').select_option(ROLL_TYPE)
        logger.info(f"Selected roll type: {ROLL_TYPE}")
        time.sleep(2)
        
        return True
    except Exception as e:
        logger.error(f"Failed to setup selections: {str(e)}")
        return False

def select_constituency(page, ac_name, logger):
    """Select a specific assembly constituency from the dropdown"""
    try:
        logger.info(f"Selecting constituency: {ac_name}")
        
        # Wait for dropdown container to be ready
        page.wait_for_selector('.css-b62m3t-container', timeout=10000)
        
        # Click on the dropdown to expand it
        dropdown = page.locator('.css-b62m3t-container .css-13cymwt-control')
        dropdown.click()
        logger.info("Clicked dropdown")
        time.sleep(2)
        
        # Wait for menu to appear
        page.wait_for_selector('div[id*="react-select"][id*="-option-"]', timeout=10000)
        logger.info("Dropdown menu appeared")
        
        # Find and click the matching option
        clicked = page.evaluate(f"""(acName) => {{
            console.log('Looking for AC:', acName);
            
            // Try multiple selectors
            const selectors = [
                'div[id*="react-select"][id*="-option-"]',
                'div[class*="option"]',
                'div[role="option"]'
            ];
            
            for (let selector of selectors) {{
                const options = document.querySelectorAll(selector);
                console.log('Found options with selector', selector, ':', options.length);
                
                for (let opt of options) {{
                    const text = opt.textContent.trim();
                    console.log('Option text:', text);
                    
                    if (text === acName) {{
                        console.log('Found match! Clicking...');
                        opt.click();
                        return true;
                    }}
                }}
            }}
            
            return false;
        }}""", ac_name)
        
        if not clicked:
            logger.error(f"Could not find option for: {ac_name}")
            # Take screenshot for debugging
            page.screenshot(path=os.path.join(LOGS_DIR, f"dropdown_error_{ac_name.replace(' ', '_')}.png"))
            return False
        
        logger.info(f"Successfully selected constituency: {ac_name}")
        time.sleep(2)
        
        # Verify selection by checking hidden input
        try:
            hidden_value = page.locator('input[name="constituency"]').get_attribute('value')
            logger.info(f"Hidden input value: {hidden_value}")
        except:
            pass
        
        return True
    except Exception as e:
        logger.error(f"Failed to select constituency {ac_name}: {str(e)}")
        logger.exception("Full error:")
        return False

def get_part_number_from_row(row, logger):
    """Extract part number from a table row"""
    try:
        # Try to find the part number in the row
        # Usually it's in the second column after S.No
        cells = row.locator('td').all()
        if len(cells) >= 2:
            part_text = cells[1].inner_text().strip()
            # Extract numeric part
            match = re.search(r'\d+', part_text)
            if match:
                return int(match.group())
    except Exception as e:
        logger.debug(f"Error extracting part number: {str(e)}")
    return None

def select_parts_in_range(page, start_part, end_part, logger):
    """Select only parts within the specified range"""
    try:
        logger.info(f"Selecting parts in range: {start_part} to {end_part if end_part else 'END'}")
        
        part_rows = page.locator('table.contenttable-eroll tbody tr').all()
        selected_count = 0
        
        for row in part_rows:
            try:
                checkbox = row.locator('input[type="checkbox"]')
                if checkbox.count() == 0:
                    continue
                
                # Get part number from row
                part_num = get_part_number_from_row(row, logger)
                
                if part_num is None:
                    logger.debug("Could not extract part number from row, skipping")
                    continue
                
                # Check if part is in range
                should_select = False
                if start_part is not None and end_part is not None:
                    should_select = start_part <= part_num <= end_part
                elif start_part is not None:
                    should_select = part_num >= start_part
                elif end_part is not None:
                    should_select = part_num <= end_part
                else:
                    should_select = True  # No range specified, select all
                
                if should_select:
                    if not checkbox.is_checked():
                        checkbox.check()
                        selected_count += 1
                        logger.debug(f"Selected part {part_num}")
                else:
                    if checkbox.is_checked():
                        checkbox.uncheck()
                        logger.debug(f"Deselected part {part_num}")
                
            except Exception as e:
                logger.debug(f"Error processing row: {str(e)}")
                continue
        
        logger.info(f"Selected {selected_count} parts in current batch")
        return selected_count
        
    except Exception as e:
        logger.error(f"Error selecting parts in range: {str(e)}")
        return 0

def wait_for_download_completion(page, logger):
    """Wait for batch download to complete by monitoring the status overlay"""
    try:
        logger.info("Waiting for downloads to complete...")
        
        # Wait for the status overlay to appear
        page.wait_for_selector('h5:has-text("Status Progress")', timeout=10000)
        logger.info("Status Progress overlay appeared")
        
        max_wait = 300  # 5 minutes max wait
        start_time = time.time()
        last_status = ""
        
        while time.time() - start_time < max_wait:
            try:
                # Check if overlay still exists
                overlay_visible = page.locator('h5:has-text("Status Progress")').is_visible()
                
                if not overlay_visible:
                    logger.info("Status overlay disappeared - downloads complete!")
                    return True
                
                # Get current status
                status_div = page.locator('div:has-text("✅ Success:")').first
                if status_div.is_visible():
                    status_text = status_div.inner_text()
                    
                    if status_text != last_status:
                        logger.info(f"Download status: {status_text}")
                        last_status = status_text
                    
                    # Parse status to check completion
                    # Format: "✅ Success: X / Y\n❌ Error: A / Y"
                    # When Error shows Y/Y, it means complete
                    if "Error:" in status_text and "/" in status_text:
                        parts = status_text.split('\n')
                        for part in parts:
                            if 'Error:' in part:
                                error_part = part.split('Error:')[1].strip()
                                if '/' in error_part:
                                    completed, total = error_part.split('/')
                                    completed = completed.strip()
                                    total = total.strip()
                                    if completed == total:
                                        logger.info(f"All files processed ({completed}/{total}), waiting for overlay to close...")
                                        # Wait a bit more for overlay to auto-close
                                        time.sleep(3)
                                        return True
                
                time.sleep(2)
                
            except Exception as e:
                logger.debug(f"Error checking status: {str(e)}")
                time.sleep(2)
        
        logger.warning("Download wait timeout reached")
        return False
        
    except Exception as e:
        logger.error(f"Error waiting for downloads: {str(e)}")
        return False

def wait_for_page_ready(page, logger, timeout=30):
    """Wait for page to be fully loaded and ready for interaction"""
    try:
        logger.info("Waiting for page to be ready...")
        
        # Wait for spinner to disappear
        spinner = page.locator('div.globalSpinnerDiv')
        try:
            if spinner.is_visible():
                spinner.wait_for(state="hidden", timeout=timeout * 1000)
        except:
            pass
        
        # Wait for table to be visible
        page.wait_for_selector('table.contenttable-eroll', timeout=timeout * 1000)
        
        # Additional short wait for any animations
        time.sleep(1)
        
        logger.info("Page is ready")
        return True
    except Exception as e:
        logger.error(f"Page ready check failed: {str(e)}")
        return False

def click_next_batch(page, logger):
    """Click the next button to move to the next batch of parts"""
    try:
        logger.info("Clicking next batch button...")
        
        # Wait for any loading spinner to disappear first
        try:
            spinner = page.locator('div.globalSpinnerDiv')
            if spinner.is_visible():
                logger.info("Waiting for loading spinner to disappear...")
                spinner.wait_for(state="hidden", timeout=60000)
                logger.info("Loading spinner disappeared")
                time.sleep(1)
        except Exception as e:
            logger.debug(f"No spinner found or already hidden: {str(e)}")
        
        # Find the next button
        next_button = page.locator('button.control-btn:text-is(">")')
        
        if next_button.count() == 0:
            logger.warning("Next batch button not found")
            return False
        
        # Use the last one (usually there are two navigation controls)
        target_button = next_button.last
        
        # Check if button is enabled
        if not target_button.is_enabled():
            logger.info("Next button is disabled - no more batches")
            return False
        
        # Wait for button to be clickable (not obscured)
        target_button.wait_for(state="visible", timeout=10000)
        
        # Try multiple click strategies
        try:
            # Strategy 1: Regular click with force option
            target_button.click(force=True, timeout=10000)
            logger.info("Clicked next batch button (force click)")
            time.sleep(2)
            return True
        except Exception as e1:
            logger.debug(f"Force click failed: {str(e1)}, trying JavaScript click...")
            
            try:
                # Strategy 2: JavaScript click
                page.evaluate("""
                    () => {
                        const buttons = document.querySelectorAll('button.control-btn');
                        for (let btn of buttons) {
                            if (btn.textContent.trim() === '>') {
                                btn.click();
                                return true;
                            }
                        }
                        return false;
                    }
                """)
                logger.info("Clicked next batch button (JavaScript)")
                time.sleep(2)
                return True
            except Exception as e2:
                logger.error(f"All click strategies failed: {str(e2)}")
                return False
            
    except Exception as e:
        logger.error(f"Error clicking next batch: {str(e)}")
        return False

def parse_and_rename_file(original_filename, logger):
    """
    Parse filename and generate new name in format S28-YY-X.pdf
    Example: 2025-EROLLGEN-S28-21-FinalRoll-Revision1-HIN-1-WI.pdf -> S28-21-1.pdf
    """
    try:
        # Remove .pdf extension
        name_without_ext = original_filename.replace('.pdf', '')
        
        # Split by hyphen
        parts = name_without_ext.split('-')
        
        # Find S28 index
        s28_idx = -1
        for i, part in enumerate(parts):
            if part == 'S28':
                s28_idx = i
                break
        
        if s28_idx == -1:
            logger.warning(f"Could not find S28 in filename: {original_filename}")
            return original_filename
        
        # Get YY (part after S28)
        if s28_idx + 1 < len(parts):
            yy = parts[s28_idx + 1]
        else:
            logger.warning(f"Could not extract YY from filename: {original_filename}")
            return original_filename
        
        # Find X (part before WI)
        wi_idx = -1
        for i, part in enumerate(parts):
            if part == 'WI':
                wi_idx = i
                break
        
        if wi_idx == -1 or wi_idx == 0:
            logger.warning(f"Could not find WI in filename: {original_filename}")
            return original_filename
        
        x = parts[wi_idx - 1]
        
        # Generate new filename
        new_filename = f"S28-{yy}-{x}.pdf"
        logger.info(f"Renamed: {original_filename} -> {new_filename}")
        
        return new_filename
        
    except Exception as e:
        logger.error(f"Error parsing filename {original_filename}: {str(e)}")
        return original_filename

def get_download_status(page, logger):
    """
    Parse the Status Progress overlay to determine which files succeeded/failed
    Returns: dict with success_count, error_count, total
    """
    try:
        status_div = page.locator('div:has-text("✅ Success:")').first
        if not status_div.is_visible():
            return None
        
        status_text = status_div.inner_text()
        logger.debug(f"Status text: {status_text}")
        
        # Parse: "✅ Success: X / Y\n❌ Error: A / Y"
        success_count = 0
        error_count = 0
        total = 0
        
        lines = status_text.split('\n')
        for line in lines:
            if '✅ Success:' in line:
                parts = line.split(':')[1].strip().split('/')
                success_count = int(parts[0].strip())
                total = int(parts[1].strip())
            elif '❌ Error:' in line:
                parts = line.split(':')[1].strip().split('/')
                error_count = int(parts[0].strip())
        
        return {
            'success_count': success_count,
            'error_count': error_count,
            'total': total
        }
    except Exception as e:
        logger.warning(f"Could not parse download status: {str(e)}")
        return None

# =========================
# MAIN PROCESS FUNCTION
# =========================

def process_constituency(ac_name, start_part, end_part, page, ocr, logger, download_handlers):
    """Process a single constituency with optional part range"""
    
    ac_dir = os.path.join(BASE_DOWNLOAD_DIR, clean_file_name(ac_name))
    os.makedirs(ac_dir, exist_ok=True)
    
    logger.info(f"{'='*60}")
    logger.info(f"Starting Constituency: {ac_name}")
    if start_part or end_part:
        logger.info(f"Part Range: {start_part if start_part else 'START'} to {end_part if end_part else 'END'}")
    else:
        logger.info(f"Part Range: ALL PARTS")
    logger.info(f"{'='*60}")

    # Remove any existing download handlers to prevent duplicate saves
    for handler in download_handlers:
        try:
            page.remove_listener("download", handler)
        except:
            pass
    download_handlers.clear()
    
    # Simple download handler - rename based on actual filename
    def handle_download(download):
        """Handle individual file downloads with renaming"""
        try:
            original_filename = download.suggested_filename
            logger.info(f"Downloading: {original_filename}")
            
            # Parse and generate new filename
            new_filename = parse_and_rename_file(original_filename, logger)
            
            save_path = os.path.join(ac_dir, new_filename)
            download.save_as(save_path)
            logger.info(f"✅ File saved as: {new_filename}")
            
        except Exception as e:
            logger.error(f"Error handling download: {str(e)}")

    page.on("download", handle_download)
    download_handlers.append(handle_download)
    
    try:
        logger.info(f"Navigating to: {BASE_URL}")
        page.goto(BASE_URL, timeout=60000)
        time.sleep(3)
        
        # Setup state, year, roll type (no district)
        if not setup_initial_selections(page, logger):
            raise Exception("Failed to setup initial selections")
        
        # Select constituency
        if not select_constituency(page, ac_name, logger):
            raise Exception(f"Failed to select constituency: {ac_name}")
        
        # Wait for table to load
        page.wait_for_selector('table.contenttable-eroll', timeout=30000)
        logger.info("Parts table loaded")
        
        # Count total parts
        total_checkboxes = page.locator('table.contenttable-eroll input[type="checkbox"]').count() - 1  # Subtract 1 for selectAll
        logger.info(f"Total parts available: {total_checkboxes}")
        
        # Process in batches
        batch_number = 1
        max_retries = 3
        total_success = 0
        total_errors = 0
        
        while True:
            logger.info(f"{'='*50}")
            logger.info(f"Processing Batch {batch_number}")
            logger.info(f"{'='*50}")
            
            # Wait for page to be ready before processing
            if not wait_for_page_ready(page, logger):
                logger.error("Page not ready, retrying batch...")
                time.sleep(5)
                continue
            
            # Select parts based on range
            if start_part or end_part:
                selected_count = select_parts_in_range(page, start_part, end_part, logger)
                if selected_count == 0:
                    logger.info("No parts in range for this batch, moving to next batch")
                    
                    # Check if there's more batches
                    next_buttons = page.locator('button.control-btn:has-text(">")')
                    if next_buttons.count() > 0 and next_buttons.last.is_enabled():
                        if click_next_batch(page, logger):
                            time.sleep(3)
                            batch_number += 1
                            continue
                    else:
                        logger.info("No more batches available")
                        break
            else:
                # Select all parts in batch
                select_all = page.locator('#selectAll')
                if not select_all.is_checked():
                    select_all.check()
                    logger.info("Selected all parts in current view")
                    time.sleep(1)
                
                # Count selected
                part_rows = page.locator('table.contenttable-eroll tbody tr').all()
                selected_count = 0
                for row in part_rows:
                    try:
                        checkbox = row.locator('input[type="checkbox"]')
                        if checkbox.count() > 0 and checkbox.is_checked():
                            selected_count += 1
                    except:
                        pass
            
            if selected_count == 0:
                logger.warning("No parts selected in current batch")
                break
            
            logger.info(f"Batch contains {selected_count} selected parts")
            
            # Solve captcha and download with retry logic
            captcha_solved = False
            max_attempts = 20
            
            for attempt in range(max_attempts):
                captcha_val = solve_captcha(page, ocr, logger)
                
                if len(captcha_val) == 6:
                    # Enter captcha
                    captcha_input = page.locator('input[name="captcha"]')
                    captcha_input.fill("")
                    captcha_input.type(captcha_val, delay=50)
                    logger.info(f"Entered captcha: {captcha_val}")
                    
                    # Click download button
                    download_btn = page.locator('button.submit:has-text("Download Selected PDFs")')
                    download_btn.click()
                    logger.info("Clicked download button")
                    
                    # Wait a bit to see if download starts
                    time.sleep(3)
                    
                    # Check if status overlay appeared (means captcha was correct)
                    if page.locator('h5:has-text("Status Progress")').is_visible():
                        logger.info("Captcha accepted! Downloads starting...")
                        captcha_solved = True
                        break
                    else:
                        logger.warning(f"Captcha rejected (attempt {attempt + 1})")
                else:
                    logger.warning(f"Invalid captcha length: {len(captcha_val)} (attempt {attempt + 1})")
                
                # Refresh captcha
                try:
                    refresh_btn = page.locator('img[alt="refresh"]')
                    refresh_btn.click()
                    logger.debug("Refreshed captcha")
                    time.sleep(1.5)
                except Exception as e:
                    logger.error(f"Could not refresh captcha: {str(e)}")
                    break
            
            if not captcha_solved:
                logger.error(f"Failed to solve captcha for batch {batch_number}")
                logger.info("Will retry this batch after a pause...")
                time.sleep(10)
                continue
            
            # Wait for downloads to complete
            if not wait_for_download_completion(page, logger):
                logger.error(f"Download completion timeout for batch {batch_number}")
                logger.info("Attempting to continue to next batch despite timeout...")
            else:
                logger.info(f"Batch {batch_number} download phase completed")
            
            # Get download status
            time.sleep(2)
            status = get_download_status(page, logger)
            
            if status:
                logger.info(f"📊 Batch {batch_number} Status:")
                logger.info(f"   ✅ Success: {status['success_count']}/{status['total']}")
                logger.info(f"   ❌ Error: {status['error_count']}/{status['total']}")
                
                total_success += status['success_count']
                total_errors += status['error_count']
                
                if status['error_count'] > 0:
                    logger.warning(f"⚠️  {status['error_count']} file(s) failed to download in this batch")
            
            # Wait for page to be ready again before checking for next button
            time.sleep(3)
            wait_for_page_ready(page, logger)
            
            # Check if there's a next button (more batches available)
            next_buttons = page.locator('button.control-btn:has-text(">")')
            
            if next_buttons.count() == 0:
                logger.info("No next button found - all batches completed")
                break
            
            if not next_buttons.last.is_enabled():
                logger.info("Next button is disabled - all batches completed")
                break
            
            # Try clicking next batch with retry logic
            retry_count = 0
            next_clicked = False
            
            while retry_count < max_retries and not next_clicked:
                logger.info(f"Attempting to click next batch (attempt {retry_count + 1}/{max_retries})...")
                
                if click_next_batch(page, logger):
                    next_clicked = True
                    logger.info("Successfully moved to next batch")
                    break
                else:
                    retry_count += 1
                    if retry_count < max_retries:
                        logger.warning(f"Failed to click next, retrying in 5 seconds... ({retry_count}/{max_retries})")
                        time.sleep(5)
            
            if not next_clicked:
                logger.error("Could not click next batch button after multiple attempts")
                logger.error("You may need to manually continue from this point")
                logger.error(f"Last successful batch: {batch_number}")
                break
            
            # Wait for new batch to load
            time.sleep(3)
            
            # Uncheck select all from previous batch if still checked
            try:
                select_all = page.locator('#selectAll')
                if select_all.is_checked():
                    select_all.uncheck()
                    time.sleep(0.5)
            except:
                pass
            
            batch_number += 1
        
        logger.info("="*60)
        logger.info(f"✅ COMPLETED: {ac_name}")
        logger.info(f"Total batches processed: {batch_number}")
        logger.info(f"Total successful downloads: {total_success}")
        logger.info(f"Total failed downloads: {total_errors}")
        logger.info("="*60)
        
        return {
            "status": "success",
            "name": ac_name,
            "last_batch": batch_number,
            "total_success": total_success,
            "total_errors": total_errors
        }
        
    except Exception as e:
        logger.error("="*60)
        logger.error(f"❌ ERROR: {str(e)}")
        logger.error("="*60)
        logger.exception("Full traceback:")
        return {
            "status": "error",
            "name": ac_name,
            "error": str(e)
        }

# =========================
# MAIN FLOW
# =========================

def run():
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = os.path.join(LOGS_DIR, f"main_process_{timestamp}.log")
    
    logger = logging.getLogger("Main")
    logger.setLevel(logging.INFO)
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    console_handler = logging.StreamHandler(sys.stdout)
    
    formatter = logging.Formatter(
        '%(asctime)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)
    
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    
    logger.info("="*70)
    logger.info("🚀 Starting ECI voter list downloader")
    logger.info("="*70)
    logger.info(f"Base URL: {BASE_URL}")
    logger.info(f"State: {STATE_NAME} ({STATE_CODE})")
    logger.info(f"Year: {YEAR}")
    logger.info(f"Roll Type: {ROLL_TYPE}")
    logger.info(f"Download Directory: {BASE_DOWNLOAD_DIR}")
    logger.info(f"Logs Directory: {LOGS_DIR}")
    logger.info(f"Constituencies to process: {len(AC_LIST)}")
    for ac_item in AC_LIST:
        ac_name, start_part, end_part = parse_ac_config(ac_item)
        range_info = ""
        if start_part or end_part:
            range_info = f" (Parts: {start_part if start_part else 'START'} to {end_part if end_part else 'END'})"
        logger.info(f"  - {ac_name}{range_info}")
    
    logger.info("="*70)
    
    start_time = time.time()
    results = []
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()
        
        ocr = ddddocr.DdddOcr()
        
        # Track download handlers to properly remove them between constituencies
        download_handlers = []
        
        # Process each constituency sequentially
        for ac_item in AC_LIST:
            ac_name, start_part, end_part = parse_ac_config(ac_item)
            ac_logger = setup_logger(clean_file_name(ac_name))
            result = process_constituency(ac_name, start_part, end_part, page, ocr, ac_logger, download_handlers)
            results.append(result)
            
            # Small delay between constituencies
            time.sleep(3)
        
        browser.close()
    
    end_time = time.time()
    duration = end_time - start_time
    
    # Summary
    logger.info("="*70)
    logger.info("✨ All constituencies processed!")
    logger.info("="*70)
    
    success_count = sum(1 for r in results if isinstance(r, dict) and r.get("status") == "success")
    error_count = len(results) - success_count
    
    logger.info(f"✅ Successful: {success_count}")
    logger.info(f"❌ Failed: {error_count}")
    logger.info(f"⏱️  Total time: {duration/60:.2f} minutes")
    logger.info(f"📁 Files saved to: {BASE_DOWNLOAD_DIR}")
    logger.info(f"📋 Logs saved to: {LOGS_DIR}")
    
    if error_count > 0:
        logger.warning("Failed constituencies:")
        for r in results:
            if isinstance(r, dict) and r.get("status") == "error":
                logger.warning(f"  - {r['name']}: {r.get('error', 'Unknown error')}")
    
    logger.info("="*70)

if __name__ == "__main__":
    run()