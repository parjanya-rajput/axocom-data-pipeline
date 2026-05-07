#!/usr/bin/env python3
"""
ECI Voter Details Scraper - Updated Version
Reads EPIC numbers from CSV and fetches detailed voter information
"""

import csv
import time
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
import sys
from PIL import Image
import io

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(f'voter_scraper_{datetime.now().strftime("%Y%m%d_%H%M%S")}.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Fix console encoding for Windows
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except:
        pass

# DATABASE SETUP

def setup_database(db_path="voters_details.db"):
    """Create database tables"""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS voter_details (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            epic_number TEXT UNIQUE,
            first_name_english TEXT,
            first_name_local TEXT,
            last_name_english TEXT,
            last_name_local TEXT,
            age INTEGER,
            gender TEXT,
            relative_first_name_english TEXT,
            relative_first_name_local TEXT,
            relative_last_name_english TEXT,
            relative_last_name_local TEXT,
            state TEXT,
            parliamentary_constituency TEXT,
            assembly_constituency TEXT,
            polling_station TEXT,
            part_number_name TEXT,
            part_serial_number INTEGER,
            polling_date TEXT,
            fetch_status TEXT DEFAULT 'pending',
            fetch_attempts INTEGER DEFAULT 0,
            error_message TEXT,
            last_attempt TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute('''
        CREATE INDEX IF NOT EXISTS idx_epic ON voter_details(epic_number)
    ''')
    
    cursor.execute('''
        CREATE INDEX IF NOT EXISTS idx_status ON voter_details(fetch_status)
    ''')
    
    conn.commit()
    conn.close()
    logger.info(f"Database initialized: {db_path}")

# =========================
# CSV OPERATIONS
# =========================

def read_epic_numbers_from_csv(csv_path):
    """Read EPIC numbers from CSV file"""
    epic_numbers = []
    
    try:
        with open(csv_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            
            # Try to find EPIC column (case insensitive)
            epic_column = None
            for col in reader.fieldnames:
                if 'epic' in col.lower():
                    epic_column = col
                    break
            
            if not epic_column:
                logger.error("No EPIC column found in CSV. Expected column name containing 'epic'")
                return []
            
            logger.info(f"Using column: {epic_column}")
            
            for row in reader:
                epic = row.get(epic_column, '').strip()
                if epic and len(epic) == 10:  # Valid EPIC format
                    epic_numbers.append(epic.upper())
        
        logger.info(f"Read {len(epic_numbers)} EPIC numbers from {csv_path}")
        return epic_numbers
        
    except Exception as e:
        logger.error(f"Error reading CSV: {str(e)}")
        return []

def export_to_csv(db_path="voters_details.db", output_path="voter_details_output.csv"):
    """Export fetched voter details to CSV"""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    cursor.execute('''
        SELECT epic_number, first_name_english, first_name_local, 
               last_name_english, last_name_local, age, gender,
               relative_first_name_english, relative_first_name_local,
               relative_last_name_english, relative_last_name_local,
               state, parliamentary_constituency, assembly_constituency,
               polling_station, part_number_name, part_serial_number,
               polling_date, fetch_status
        FROM voter_details
        WHERE fetch_status = 'completed'
        ORDER BY state, assembly_constituency, part_number_name, part_serial_number
    ''')
    
    rows = cursor.fetchall()
    conn.close()
    
    if not rows:
        logger.warning("No completed records to export")
        return
    
    with open(output_path, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        writer.writerow([
            'EPIC_Number', 'First_Name_English', 'First_Name_Local',
            'Last_Name_English', 'Last_Name_Local', 'Age', 'Gender',
            'Relative_First_Name_English', 'Relative_First_Name_Local',
            'Relative_Last_Name_English', 'Relative_Last_Name_Local',
            'State', 'Parliamentary_Constituency', 'Assembly_Constituency',
            'Polling_Station', 'Part_Number_Name', 'Part_Serial_Number',
            'Polling_Date', 'Status'
        ])
        writer.writerows(rows)
    
    logger.info(f"Exported {len(rows)} records to {output_path}")

# =========================
# WEB SCRAPING
# =========================

if not hasattr(Image, 'ANTIALIAS'):
    Image.ANTIALIAS = Image.LANCZOS

def solve_captcha_ocr(image_bytes):
    """Solve captcha using ddddocr"""
    try:
        # Open and enhance image
        img = Image.open(io.BytesIO(image_bytes))
        
        # Resize if too small (captcha needs to be reasonably sized)
        if img.width < 150 or img.height < 50:
            scale = max(150 / img.width, 50 / img.height)
            new_width = int(img.width * scale)
            new_height = int(img.height * scale)
            img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)
        
        # Convert back to bytes
        img_buffer = io.BytesIO()
        img.save(img_buffer, format='PNG')
        enhanced_bytes = img_buffer.getvalue()
        
        # Solve using ddddocr
        import ddddocr
        ocr = ddddocr.DdddOcr()
        result = ocr.classification(enhanced_bytes)
        
        # Clean result - keep lowercase as required by captcha
        cleaned = result.strip().lower()
        # Remove non-alphanumeric
        import re
        cleaned = re.sub(r'[^a-z0-9]', '', cleaned)
        
        return cleaned
        
    except Exception as e:
        logger.error(f"OCR error: {str(e)}")
        return ""

def parse_details_table(page):
    """Parse the detailed voter information table"""
    try:
        # Wait for the details table
        page.wait_for_selector('table#more-data-table', timeout=5000)
        
        # Get all rows from the table
        rows = page.locator('table#more-data-table tr').all()
        
        details = {}
        
        # Parse each field from the table
        # The table has alternating rows: label row, English value, local value
        i = 0
        while i < len(rows):
            try:
                row = rows[i]
                cells = row.locator('td').all()
                
                if len(cells) >= 2:
                    label_cell = cells[0]
                    label_text = label_cell.inner_text().strip().lower()
                    
                    # First Name
                    if 'first name' in label_text and 'relative' not in label_text:
                        rowspan = label_cell.get_attribute('rowspan')
                        if rowspan and int(rowspan) == 2:
                            details['first_name_english'] = cells[1].inner_text().strip()
                            i += 1
                            if i < len(rows):
                                next_cells = rows[i].locator('td').all()
                                # Check if next row only has 1 cell (local language row)
                                if len(next_cells) == 1:
                                    details['first_name_local'] = next_cells[0].inner_text().strip()
                    
                    # Last Name
                    elif 'last name' in label_text and 'relative' not in label_text:
                        rowspan = label_cell.get_attribute('rowspan')
                        if rowspan and int(rowspan) == 2:
                            details['last_name_english'] = cells[1].inner_text().strip()
                            i += 1
                            if i < len(rows):
                                next_cells = rows[i].locator('td').all()
                                if len(next_cells) == 1:
                                    details['last_name_local'] = next_cells[0].inner_text().strip()
                    
                    # Relative's First Name
                    elif "relative's first name" in label_text or 'रिश्तेदार का प्रथम नाम' in label_text:
                        rowspan = label_cell.get_attribute('rowspan')
                        if rowspan and int(rowspan) == 2:
                            details['relative_first_name_english'] = cells[1].inner_text().strip()
                            i += 1
                            if i < len(rows):
                                next_cells = rows[i].locator('td').all()
                                if len(next_cells) == 1:
                                    details['relative_first_name_local'] = next_cells[0].inner_text().strip()
                    
                    # Relative's Last Name
                    elif "relative's last name" in label_text or 'रिश्तेदार का उपनाम' in label_text:
                        rowspan = label_cell.get_attribute('rowspan')
                        if rowspan and int(rowspan) == 2:
                            details['relative_last_name_english'] = cells[1].inner_text().strip()
                            i += 1
                            if i < len(rows):
                                next_cells = rows[i].locator('td').all()
                                if len(next_cells) == 1:
                                    details['relative_last_name_local'] = next_cells[0].inner_text().strip()
                    
                    # Age
                    elif 'age' in label_text and 'उम्र' in label_text:
                        try:
                            details['age'] = int(cells[1].inner_text().strip())
                        except:
                            details['age'] = 0
                    
                    # Gender
                    elif 'gender' in label_text and 'लिंग' in label_text:
                        details['gender'] = cells[1].inner_text().strip()
                    
                    # EPIC Number
                    elif 'epic' in label_text and 'ईपीआईसी' in label_text:
                        details['epic_number'] = cells[1].inner_text().strip()
                    
                    # State
                    elif 'state' in label_text and 'राज्य' in label_text:
                        details['state'] = cells[1].inner_text().strip()
                    
                    # Parliamentary Constituency
                    elif 'parliamentary constituency' in label_text or 'संसदीय निर्वाचन क्षेत्र' in label_text:
                        details['parliamentary_constituency'] = cells[1].inner_text().strip()
                    
                    # Assembly Constituency
                    elif 'assembly constituency' in label_text or 'विधान सभा निर्वाचन क्षेत्र' in label_text:
                        details['assembly_constituency'] = cells[1].inner_text().strip()
                    
                    # Polling Station
                    elif 'polling station' in label_text or 'मतदान केंद्र' in label_text:
                        details['polling_station'] = cells[1].inner_text().strip()
                    
                    # Part Number
                    elif 'part number' in label_text or 'भाग संख्या' in label_text:
                        details['part_number_name'] = cells[1].inner_text().strip()
                    
                    # Part Serial Number
                    elif 'part serial number' in label_text or 'भाग मतदाता क्रमांक' in label_text:
                        try:
                            details['part_serial_number'] = int(cells[1].inner_text().strip())
                        except:
                            details['part_serial_number'] = 0
                    
                    # Polling Date
                    elif 'polling date' in label_text or 'मतदान की तारीख' in label_text:
                        details['polling_date'] = cells[1].inner_text().strip()
                
            except Exception as e:
                logger.debug(f"Error parsing row {i}: {str(e)}")
            
            i += 1
        
        # Log parsed data
        logger.info(f"Parsed details: {details.get('first_name_english', '')} {details.get('last_name_english', '')} | " +
                   f"Age: {details.get('age', 'N/A')} | Gender: {details.get('gender', 'N/A')}")
        
        return details
        
    except Exception as e:
        logger.error(f"Error parsing details table: {str(e)}")
        logger.exception("Full error:")
        return None

def save_result(epic_number, details, status, error_msg, db_path):
    """Save result to database"""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    try:
        if details and status == 'completed':
            cursor.execute('''
                INSERT OR REPLACE INTO voter_details (
                    epic_number, first_name_english, first_name_local,
                    last_name_english, last_name_local, age, gender,
                    relative_first_name_english, relative_first_name_local,
                    relative_last_name_english, relative_last_name_local,
                    state, parliamentary_constituency, assembly_constituency,
                    polling_station, part_number_name, part_serial_number,
                    polling_date, fetch_status, fetch_attempts,
                    error_message, last_attempt
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                         COALESCE((SELECT fetch_attempts FROM voter_details WHERE epic_number = ?), 0) + 1,
                         ?, ?)
            ''', (
                epic_number,
                details.get('first_name_english', ''),
                details.get('first_name_local', ''),
                details.get('last_name_english', ''),
                details.get('last_name_local', ''),
                details.get('age', 0),
                details.get('gender', ''),
                details.get('relative_first_name_english', ''),
                details.get('relative_first_name_local', ''),
                details.get('relative_last_name_english', ''),
                details.get('relative_last_name_local', ''),
                details.get('state', ''),
                details.get('parliamentary_constituency', ''),
                details.get('assembly_constituency', ''),
                details.get('polling_station', ''),
                details.get('part_number_name', ''),
                details.get('part_serial_number', 0),
                details.get('polling_date', ''),
                status,
                epic_number,
                error_msg,
                datetime.now()
            ))
        else:
            cursor.execute('''
                INSERT OR REPLACE INTO voter_details (
                    epic_number, fetch_status, fetch_attempts, error_message, last_attempt
                ) VALUES (?, ?, 
                         COALESCE((SELECT fetch_attempts FROM voter_details WHERE epic_number = ?), 0) + 1,
                         ?, ?)
            ''', (epic_number, status, epic_number, error_msg, datetime.now()))
        
        conn.commit()
    except Exception as e:
        logger.error(f"Error saving result: {str(e)}")
    finally:
        conn.close()


def process_epic_batch(epic_numbers, db_path="voters_details.db"):
    """Process multiple EPIC numbers in a single browser session"""
    from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
    
    completed = 0
    failed = 0
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        
        # Navigate to initial page
        logger.info("Opening ECI website...")
        page.goto("https://electoralsearch.eci.gov.in/", timeout=30000)
        page.wait_for_load_state("networkidle")
        time.sleep(2)
        
        total = len(epic_numbers)
        
        for idx, epic_number in enumerate(epic_numbers, 1):
            logger.info(f"\n{'='*70}")
            logger.info(f"[{idx}/{total}] Processing: {epic_number}")
            logger.info('='*70)
            
            try:
                # Enter EPIC number
                epic_input = page.locator('input#epicID')
                epic_input.clear()
                epic_input.fill(epic_number)
                time.sleep(1)
                
                # Solve captcha
                captcha_solved = False
                max_attempts = 3
                
                for attempt in range(max_attempts):
                    try:
                        # Get captcha image
                        captcha_img = None
                        captcha_selectors = [
                            '.captcha-div img[src^="data:image"]',
                            'div.captcha-div img',
                            'img[src*="captcha"]',
                            'img[alt*="captcha" i]',
                            'img[src^="data:image/jpg;base64"]'
                        ]
                        
                        for selector in captcha_selectors:
                            try:
                                img = page.locator(selector).first
                                if img.is_visible():
                                    captcha_img = img
                                    break
                            except:
                                continue
                        
                        if not captcha_img:
                            logger.warning("Captcha image not found, clicking refresh...")
                            try:
                                refresh_btn = page.locator('i.fa-rotate-right, i[aria-label="Captcha Refresh"]').first
                                refresh_btn.click()
                                time.sleep(1.5)
                            except Exception as e:
                                logger.warning(f"Could not click refresh: {e}")
                            continue
                        
                        captcha_bytes = captcha_img.screenshot()
                        captcha_text = solve_captcha_ocr(captcha_bytes)
                        
                        if len(captcha_text) < 4:
                            logger.warning(f"Invalid captcha: '{captcha_text}'")
                            try:
                                refresh_btn = page.locator('i.fa-rotate-right, i[aria-label="Captcha Refresh"]').first
                                refresh_btn.click()
                                time.sleep(1.5)
                            except:
                                pass
                            continue
                        
                        # Enter captcha
                        captcha_input = page.locator('input[name="captcha"]')
                        captcha_input.clear()
                        captcha_input.fill(captcha_text)
                        logger.info(f"Entered captcha: {captcha_text} (attempt {attempt + 1})")
                        time.sleep(0.5)
                        
                        # Click search
                        search_btn = page.locator('button[aria-label="Search"], button.btn-active:has-text("SEARCH")').first
                        search_btn.click()
                        logger.info("Clicked search button")
                        
                        # Wait for results
                        try:
                            page.wait_for_selector('table.result-table, div.alert, .Toastify__toast--error', timeout=6000)
                            
                            # Check for errors
                            toast_error = page.locator('.Toastify__toast--error')
                            if toast_error.count() > 0:
                                logger.warning(f"[FAIL] Captcha Not Verified (attempt {attempt + 1})")
                                try:
                                    refresh_btn = page.locator('i.fa-rotate-right, i[aria-label="Captcha Refresh"]').first
                                    refresh_btn.click()
                                    time.sleep(1.5)
                                except:
                                    pass
                                continue
                            
                            # Check for "No Result Found"
                            no_result = page.locator('.result-main h4:has-text("No Result Found")')
                            if no_result.count() > 0:
                                logger.warning(f"⏭️ Result not found for EPIC: {epic_number} - Skipping...")
                                save_result(epic_number, None, 'result_not_found', 'No Result Found', db_path)
                                captcha_solved = False
                                break
                            
                            # Check if results appeared
                            if page.locator('table.result-table tbody tr').count() > 0:
                                captcha_solved = True
                                logger.info(f"[OK] Captcha solved on attempt {attempt + 1}")
                                break
                            else:
                                error_text = page.locator('body').inner_text().lower()
                                if 'no record' in error_text or 'not found' in error_text:
                                    logger.warning(f"[NOT FOUND] No records found for: {epic_number}")
                                    save_result(epic_number, None, 'not_found', 'No records', db_path)
                                    captcha_solved = False
                                    break
                                
                                logger.warning(f"❌ Invalid captcha (attempt {attempt + 1})")
                                try:
                                    refresh_btn = page.locator('i.fa-rotate-right, i[aria-label="Captcha Refresh"]').first
                                    refresh_btn.click()
                                    time.sleep(1.5)
                                except:
                                    pass
                        
                        except PlaywrightTimeout:
                            logger.warning(f"Timeout on attempt {attempt + 1}")
                            try:
                                refresh_btn = page.locator('i.fa-rotate-right, i[aria-label="Captcha Refresh"]').first
                                refresh_btn.click()
                                time.sleep(1.5)
                            except:
                                pass
                    
                    except Exception as e:
                        logger.error(f"Captcha attempt error: {str(e)}")
                        continue
                
                if captcha_solved:
                    # Click "View Details" link which opens in a new tab
                    try:
                        logger.info("Looking for View Details link...")
                        view_details_link = page.locator('table.result-table tbody tr td a').first
                        
                        if view_details_link.is_visible():
                            logger.info("Clicking View Details link...")
                            
                            # Wait for new tab to open
                            with page.context.expect_page() as new_page_info:
                                view_details_link.click()
                            
                            new_page = new_page_info.value
                            
                            # Wait for details page to load in new tab
                            new_page.wait_for_load_state("networkidle")
                            time.sleep(2)
                            
                            # Parse the detailed table from new tab
                            details = parse_details_table(new_page)
                            
                            if details:
                                save_result(epic_number, details, 'completed', None, db_path)
                                completed += 1
                                logger.info(f"[OK] Successfully fetched details")
                            else:
                                save_result(epic_number, None, 'failed', 'Parse error', db_path)
                                failed += 1
                            
                            # Close the new tab
                            logger.info("Closing details tab...")
                            new_page.close()
                            
                            # Back to main search page (original tab)
                            logger.info("Returning to search page...")
                            page.goto("https://electoralsearch.eci.gov.in/", timeout=30000)
                            page.wait_for_load_state("networkidle")
                            time.sleep(2)
                        else:
                            logger.error("View Details link not visible")
                            save_result(epic_number, None, 'failed', 'View Details link not found', db_path)
                            failed += 1
                            
                    except Exception as e:
                        logger.error(f"Error clicking View Details: {str(e)}")
                        save_result(epic_number, None, 'failed', f'View Details error: {str(e)}', db_path)
                        failed += 1
                        # Try to recover - close any extra tabs
                        try:
                            # Close all pages except the first one
                            all_pages = page.context.pages
                            for p in all_pages[1:]:
                                try:
                                    p.close()
                                except:
                                    pass
                            
                            # Navigate back to search
                            page.goto("https://electoralsearch.eci.gov.in/", timeout=30000)
                            page.wait_for_load_state("networkidle")
                            time.sleep(2)
                        except:
                            pass
                else:
                    if not page.locator('body').inner_text().lower().__contains__('not found'):
                        save_result(epic_number, None, 'failed', 'Captcha solving failed', db_path)
                        failed += 1
                
                logger.info(f"Progress: {completed} completed, {failed} failed")
                
                # Small delay between EPICs
                time.sleep(2)
                
            except KeyboardInterrupt:
                logger.warning("\n[INTERRUPTED] Interrupted by user")
                break
            except Exception as e:
                logger.error(f"Error processing {epic_number}: {str(e)}")
                save_result(epic_number, None, 'failed', str(e), db_path)
                failed += 1
                
                # Try to recover by reloading page
                try:
                    page.goto("https://electoralsearch.eci.gov.in/", timeout=30000)
                    page.wait_for_load_state("networkidle")
                    time.sleep(2)
                except:
                    pass
        
        browser.close()
    
    return completed, failed

# =========================
# MAIN FUNCTION
# =========================

def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Fetch voter details from ECI website')
    parser.add_argument('--csv', required=True, help='Input CSV file with EPIC numbers')
    parser.add_argument('--db', default='voters_details.db', help='Database file path')
    parser.add_argument('--export', action='store_true', help='Export results to CSV')
    parser.add_argument('--limit', type=int, help='Limit number of EPICs to process')
    parser.add_argument('--start', type=int, default=1, help='Start row number (1-based index, default: 1)')
    parser.add_argument('--end', type=int, help='End row number (1-based index, optional)')
    
    args = parser.parse_args()
    
    if args.export:
        export_to_csv(args.db)
        return
    
    # Check if CSV exists
    if not Path(args.csv).exists():
        logger.error(f"CSV file not found: {args.csv}")
        return
    
    # Setup database
    setup_database(args.db)
    
    # Read EPIC numbers
    epic_numbers = read_epic_numbers_from_csv(args.csv)
    
    if not epic_numbers:
        logger.error("No EPIC numbers found in CSV")
        return
    
    # Apply start and end row filtering (convert to 0-based index)
    start_idx = args.start - 1 if args.start > 0 else 0
    end_idx = args.end if args.end else len(epic_numbers)
    
    # Validate indices
    if start_idx >= len(epic_numbers):
        logger.error(f"Start row {args.start} exceeds total rows {len(epic_numbers)}")
        return
    
    if start_idx < 0:
        logger.error("Start row must be 1 or greater")
        return
    
    if end_idx > len(epic_numbers):
        logger.warning(f"End row {end_idx} exceeds total rows, using {len(epic_numbers)}")
        end_idx = len(epic_numbers)
    
    # Slice the epic numbers based on start and end
    original_count = len(epic_numbers)
    epic_numbers = epic_numbers[start_idx:end_idx]
    
    logger.info(f"Total EPIC numbers in CSV: {original_count}")
    logger.info(f"Processing rows {args.start} to {end_idx} ({len(epic_numbers)} EPIC numbers)")
    
    # Apply limit if specified (after start/end filtering)
    if args.limit:
        epic_numbers = epic_numbers[:args.limit]
    
    total = len(epic_numbers)
    logger.info(f"Final count to process: {total} EPIC numbers")
    
    # Confirm before processing
    if total > 10:
        response = input(f"\nProcess {total} EPIC numbers? This will take time. (y/n): ")
        if response.lower() != 'y':
            logger.info("Cancelled by user")
            return
    
    # Process all EPICs in one browser session
    start_time = time.time()
    completed, failed = process_epic_batch(epic_numbers, args.db)
    end_time = time.time()
    
    duration = end_time - start_time
    
    # Summary
    logger.info("\n" + "="*70)
    logger.info("Processing Complete!")
    logger.info(f"Total: {total} | Completed: {completed} | Failed: {failed}")
    logger.info(f"Total time: {duration/60:.2f} minutes")
    if total > 0:
        logger.info(f"Average: {duration/total:.2f} seconds per EPIC")
    logger.info(f"Database: {args.db}")
    logger.info("="*70)
    
    # Export results
    output_csv = f"voter_details_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    export_to_csv(args.db, output_csv)

if __name__ == "__main__":
    # Check if ddddocr is installed, if not provide installation instructions
    try:
        import ddddocr
    except ImportError:
        print("❌ ddddocr not found. Install with:")
        print("py -3.8 -m pip install ddddocr")
        print("\nOr if using virtual environment:")
        print("pip install ddddocr")
        sys.exit(1)
    
    main()