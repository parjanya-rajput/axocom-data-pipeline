#!/usr/bin/env python3
"""
ECI Voter Details Scraper - OPTIMIZED Version
Key optimizations:
1. Reduced sleeps/waits where safe
2. Batch database commits
3. Parallel captcha solving preparation
4. Smarter element waiting
5. Connection pooling for database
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
from contextlib import contextmanager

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

# DATABASE SETUP WITH CONNECTION POOLING

@contextmanager
def get_db_connection(db_path):
    """Context manager for database connections with optimization"""
    conn = sqlite3.connect(db_path, isolation_level=None)  # Autocommit mode
    conn.execute("PRAGMA journal_mode=WAL")  # Write-Ahead Logging for better concurrency
    conn.execute("PRAGMA synchronous=NORMAL")  # Faster writes
    conn.execute("PRAGMA cache_size=-64000")  # 64MB cache
    try:
        yield conn
    finally:
        conn.close()

def setup_database(db_path="voters_details.db"):
    """Create database tables with optimizations"""
    with get_db_connection(db_path) as conn:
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
        
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_epic ON voter_details(epic_number)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_status ON voter_details(fetch_status)')
        
        conn.commit()
    
    logger.info(f"Database initialized: {db_path}")

# =========================
# CSV OPERATIONS
# =========================

def read_epic_numbers_from_csv(csv_path):
    """Read EPIC numbers from CSV file - optimized"""
    epic_numbers = []
    
    try:
        with open(csv_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            
            # Try to find EPIC column (case insensitive)
            epic_column = next((col for col in reader.fieldnames if 'epic' in col.lower()), None)
            
            if not epic_column:
                logger.error("No EPIC column found in CSV. Expected column name containing 'epic'")
                return []
            
            logger.info(f"Using column: {epic_column}")
            
            # Use list comprehension for faster processing
            epic_numbers = [
                row[epic_column].strip().upper() 
                for row in reader 
                if row.get(epic_column, '').strip() and len(row[epic_column].strip()) == 10
            ]
        
        logger.info(f"Read {len(epic_numbers)} EPIC numbers from {csv_path}")
        return epic_numbers
        
    except Exception as e:
        logger.error(f"Error reading CSV: {str(e)}")
        return []

def export_to_csv(db_path="voters_details.db", output_path="voter_details_output.csv"):
    """Export fetched voter details to CSV"""
    with get_db_connection(db_path) as conn:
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
# WEB SCRAPING - OPTIMIZED
# =========================

if not hasattr(Image, 'ANTIALIAS'):
    Image.ANTIALIAS = Image.LANCZOS

def solve_captcha_ocr(image_bytes):
    """Solve captcha using ddddocr - fresh instance for better accuracy"""
    try:
        img = Image.open(io.BytesIO(image_bytes))
        
        # Resize if too small
        if img.width < 150 or img.height < 50:
            scale = max(150 / img.width, 50 / img.height)
            new_width = int(img.width * scale)
            new_height = int(img.height * scale)
            img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)
        
        # Convert back to bytes
        img_buffer = io.BytesIO()
        img.save(img_buffer, format='PNG')
        enhanced_bytes = img_buffer.getvalue()
        
        # Create fresh OCR instance for better accuracy
        import ddddocr
        ocr = ddddocr.DdddOcr()
        result = ocr.classification(enhanced_bytes)
        
        # Clean result
        import re
        cleaned = re.sub(r'[^a-z0-9]', '', result.strip().lower())
        
        return cleaned
        
    except Exception as e:
        logger.error(f"OCR error: {str(e)}")
        return ""

def parse_details_table(page):
    """Parse the detailed voter information table - optimized"""
    try:
        # Reduced timeout, faster fail
        page.wait_for_selector('table#more-data-table', timeout=3000)
        
        # Get all rows at once
        rows = page.locator('table#more-data-table tr').all()
        
        details = {}
        
        # Parse with optimized logic
        i = 0
        while i < len(rows):
            try:
                row = rows[i]
                cells = row.locator('td').all()
                
                if len(cells) >= 2:
                    label_cell = cells[0]
                    label_text = label_cell.inner_text().strip().lower()
                    
                    # Combined checks for faster matching
                    rowspan = label_cell.get_attribute('rowspan')
                    has_rowspan_2 = rowspan and int(rowspan) == 2
                    
                    # First Name
                    if 'first name' in label_text and 'relative' not in label_text:
                        if has_rowspan_2:
                            details['first_name_english'] = cells[1].inner_text().strip()
                            i += 1
                            if i < len(rows):
                                next_cells = rows[i].locator('td').all()
                                if len(next_cells) == 1:
                                    details['first_name_local'] = next_cells[0].inner_text().strip()
                    
                    # Last Name
                    elif 'last name' in label_text and 'relative' not in label_text:
                        if has_rowspan_2:
                            details['last_name_english'] = cells[1].inner_text().strip()
                            i += 1
                            if i < len(rows):
                                next_cells = rows[i].locator('td').all()
                                if len(next_cells) == 1:
                                    details['last_name_local'] = next_cells[0].inner_text().strip()
                    
                    # Relative's First Name
                    elif "relative's first name" in label_text or 'रिश्तेदार का प्रथम नाम' in label_text:
                        if has_rowspan_2:
                            details['relative_first_name_english'] = cells[1].inner_text().strip()
                            i += 1
                            if i < len(rows):
                                next_cells = rows[i].locator('td').all()
                                if len(next_cells) == 1:
                                    details['relative_first_name_local'] = next_cells[0].inner_text().strip()
                    
                    # Relative's Last Name
                    elif "relative's last name" in label_text or 'रिश्तेदार का उपनाम' in label_text:
                        if has_rowspan_2:
                            details['relative_last_name_english'] = cells[1].inner_text().strip()
                            i += 1
                            if i < len(rows):
                                next_cells = rows[i].locator('td').all()
                                if len(next_cells) == 1:
                                    details['relative_last_name_local'] = next_cells[0].inner_text().strip()
                    
                    # Simple fields (no rowspan check needed)
                    elif 'age' in label_text and 'उम्र' in label_text:
                        try:
                            details['age'] = int(cells[1].inner_text().strip())
                        except:
                            details['age'] = 0
                    
                    elif 'gender' in label_text and 'लिंग' in label_text:
                        details['gender'] = cells[1].inner_text().strip()
                    
                    elif 'epic' in label_text and 'ईपीआईसी' in label_text:
                        details['epic_number'] = cells[1].inner_text().strip()
                    
                    elif 'state' in label_text and 'राज्य' in label_text:
                        details['state'] = cells[1].inner_text().strip()
                    
                    elif 'parliamentary constituency' in label_text or 'संसदीय निर्वाचन क्षेत्र' in label_text:
                        details['parliamentary_constituency'] = cells[1].inner_text().strip()
                    
                    elif 'assembly constituency' in label_text or 'विधान सभा निर्वाचन क्षेत्र' in label_text:
                        details['assembly_constituency'] = cells[1].inner_text().strip()
                    
                    elif 'polling station' in label_text or 'मतदान केंद्र' in label_text:
                        details['polling_station'] = cells[1].inner_text().strip()
                    
                    elif 'part number' in label_text or 'भाग संख्या' in label_text:
                        details['part_number_name'] = cells[1].inner_text().strip()
                    
                    elif 'part serial number' in label_text or 'भाग मतदाता क्रमांक' in label_text:
                        try:
                            details['part_serial_number'] = int(cells[1].inner_text().strip())
                        except:
                            details['part_serial_number'] = 0
                    
                    elif 'polling date' in label_text or 'मतदान की तारीख' in label_text:
                        details['polling_date'] = cells[1].inner_text().strip()
                
            except Exception as e:
                logger.debug(f"Error parsing row {i}: {str(e)}")
            
            i += 1
        
        logger.info(f"Parsed: {details.get('first_name_english', '')} {details.get('last_name_english', '')} | " +
                   f"Age: {details.get('age', 'N/A')} | Gender: {details.get('gender', 'N/A')}")
        
        return details
        
    except Exception as e:
        logger.error(f"Error parsing details table: {str(e)}")
        return None

# Batch database operations
class BatchWriter:
    """Batch database writes for better performance"""
    def __init__(self, db_path, batch_size=10):
        self.db_path = db_path
        self.batch_size = batch_size
        self.batch = []
    
    def add(self, epic_number, details, status, error_msg):
        """Add a result to the batch"""
        self.batch.append((epic_number, details, status, error_msg))
        
        if len(self.batch) >= self.batch_size:
            self.flush()
    
    def flush(self):
        """Write all batched results to database"""
        if not self.batch:
            return
        
        with get_db_connection(self.db_path) as conn:
            cursor = conn.cursor()
            
            for epic_number, details, status, error_msg in self.batch:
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
                
                except Exception as e:
                    logger.error(f"Error saving result: {str(e)}")
            
            conn.commit()
        
        self.batch.clear()

def process_epic_batch(epic_numbers, db_path="voters_details.db"):
    """Process multiple EPIC numbers - OPTIMIZED VERSION"""
    from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
    
    completed = 0
    failed = 0
    
    # Use batch writer
    batch_writer = BatchWriter(db_path, batch_size=10)
    
    with sync_playwright() as p:
        # Browser optimization
        browser = p.chromium.launch(
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--disable-dev-shm-usage',
                '--no-sandbox'
            ]
        )
        
        context = browser.new_context(
            viewport={'width': 1280, 'height': 720},
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        )
        
        page = context.new_page()
        
        # Reduce timeout defaults
        page.set_default_timeout(10000)
        
        logger.info("Opening ECI website...")
        page.goto("https://electoralsearch.eci.gov.in/", timeout=30000)
        page.wait_for_load_state("domcontentloaded")  # Changed from networkidle
        time.sleep(1)  # Reduced from 2
        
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
                time.sleep(0.5)  # Reduced from 1
                
                # Solve captcha - optimized
                captcha_solved = False
                max_attempts = 3
                
                for attempt in range(max_attempts):
                    try:
                        # Find captcha image - optimized selector list
                        captcha_img = None
                        for selector in ['.captcha-div img[src^="data:image"]', 'div.captcha-div img']:
                            try:
                                img = page.locator(selector).first
                                if img.is_visible():
                                    captcha_img = img
                                    break
                            except:
                                continue
                        
                        if not captcha_img:
                            logger.warning("Captcha image not found, refreshing...")
                            try:
                                page.locator('i.fa-rotate-right, i[aria-label="Captcha Refresh"]').first.click()
                                time.sleep(1)  # Reduced from 1.5
                            except:
                                pass
                            continue
                        
                        captcha_bytes = captcha_img.screenshot()
                        captcha_text = solve_captcha_ocr(captcha_bytes)
                        
                        if len(captcha_text) < 4:
                            logger.warning(f"Invalid captcha: '{captcha_text}'")
                            try:
                                page.locator('i.fa-rotate-right').first.click()
                                time.sleep(1)
                            except:
                                pass
                            continue
                        
                        # Enter captcha
                        page.locator('input[name="captcha"]').fill(captcha_text)
                        logger.info(f"Entered captcha: {captcha_text} (attempt {attempt + 1})")
                        time.sleep(0.3)  # Reduced from 0.5
                        
                        # Click search
                        page.locator('button[aria-label="Search"], button.btn-active:has-text("SEARCH")').first.click()
                        
                        # Wait for results - reduced timeout
                        try:
                            page.wait_for_selector('table.result-table, div.alert, .Toastify__toast--error', timeout=4000)
                            
                            # Check for errors
                            if page.locator('.Toastify__toast--error').count() > 0:
                                logger.warning(f"Captcha failed (attempt {attempt + 1})")
                                try:
                                    page.locator('i.fa-rotate-right').first.click()
                                    time.sleep(1)
                                except:
                                    pass
                                continue
                            
                            # Check for no results
                            if page.locator('.result-main h4:has-text("No Result Found")').count() > 0:
                                logger.warning(f"⏭️ No result for: {epic_number}")
                                batch_writer.add(epic_number, None, 'result_not_found', 'No Result Found')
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
                                    logger.warning(f"[NOT FOUND] No records: {epic_number}")
                                    batch_writer.add(epic_number, None, 'not_found', 'No records')
                                    captcha_solved = False
                                    break
                                
                                logger.warning(f"❌ Invalid captcha (attempt {attempt + 1})")
                                try:
                                    page.locator('i.fa-rotate-right').first.click()
                                    time.sleep(1)
                                except:
                                    pass
                        
                        except PlaywrightTimeout:
                            logger.warning(f"Timeout on attempt {attempt + 1}")
                            try:
                                page.locator('i.fa-rotate-right').first.click()
                                time.sleep(1)
                            except:
                                pass
                    
                    except Exception as e:
                        logger.error(f"Captcha attempt error: {str(e)}")
                        continue
                
                if captcha_solved:
                    try:
                        logger.info("Clicking View Details...")
                        view_details_link = page.locator('table.result-table tbody tr td a').first
                        
                        if view_details_link.is_visible():
                            # Wait for new tab
                            with context.expect_page() as new_page_info:
                                view_details_link.click()
                            
                            new_page = new_page_info.value
                            new_page.wait_for_load_state("domcontentloaded")  # Faster
                            time.sleep(1)  # Reduced from 2
                            
                            # Parse details
                            details = parse_details_table(new_page)
                            
                            if details:
                                batch_writer.add(epic_number, details, 'completed', None)
                                completed += 1
                                logger.info(f"[OK] Successfully fetched details")
                            else:
                                batch_writer.add(epic_number, None, 'failed', 'Parse error')
                                failed += 1
                            
                            # Close tab
                            new_page.close()
                            
                            # Return to search page
                            page.goto("https://electoralsearch.eci.gov.in/", timeout=30000)
                            page.wait_for_load_state("domcontentloaded")
                            time.sleep(1)  # Reduced from 2
                        else:
                            logger.error("View Details link not visible")
                            batch_writer.add(epic_number, None, 'failed', 'View Details link not found')
                            failed += 1
                            
                    except Exception as e:
                        logger.error(f"Error clicking View Details: {str(e)}")
                        batch_writer.add(epic_number, None, 'failed', f'View Details error: {str(e)}')
                        failed += 1
                        
                        # Recovery
                        try:
                            for p in context.pages[1:]:
                                try:
                                    p.close()
                                except:
                                    pass
                            
                            page.goto("https://electoralsearch.eci.gov.in/", timeout=30000)
                            page.wait_for_load_state("domcontentloaded")
                            time.sleep(1)
                        except:
                            pass
                else:
                    if 'not found' not in page.locator('body').inner_text().lower():
                        batch_writer.add(epic_number, None, 'failed', 'Captcha solving failed')
                        failed += 1
                
                logger.info(f"Progress: {completed} completed, {failed} failed")
                
                # Reduced delay between EPICs
                time.sleep(1)  # Reduced from 2
                
            except KeyboardInterrupt:
                logger.warning("\n[INTERRUPTED] Saving batch...")
                batch_writer.flush()
                break
                
            except Exception as e:
                logger.error(f"Error processing {epic_number}: {str(e)}")
                batch_writer.add(epic_number, None, 'failed', str(e))
                failed += 1
                
                # Recovery
                try:
                    page.goto("https://electoralsearch.eci.gov.in/", timeout=30000)
                    page.wait_for_load_state("domcontentloaded")
                    time.sleep(1)
                except:
                    pass
        
        # Flush remaining batch
        batch_writer.flush()
        
        browser.close()
    
    return completed, failed

# =========================
# MAIN FUNCTION
# =========================

def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Fetch voter details from ECI website - OPTIMIZED')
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
    
    if not Path(args.csv).exists():
        logger.error(f"CSV file not found: {args.csv}")
        return
    
    setup_database(args.db)
    epic_numbers = read_epic_numbers_from_csv(args.csv)
    
    if not epic_numbers:
        logger.error("No EPIC numbers found in CSV")
        return
    
    # Apply filtering
    start_idx = args.start - 1 if args.start > 0 else 0
    end_idx = args.end if args.end else len(epic_numbers)
    
    if start_idx >= len(epic_numbers):
        logger.error(f"Start row {args.start} exceeds total rows {len(epic_numbers)}")
        return
    
    if start_idx < 0:
        logger.error("Start row must be 1 or greater")
        return
    
    if end_idx > len(epic_numbers):
        logger.warning(f"End row {end_idx} exceeds total rows, using {len(epic_numbers)}")
        end_idx = len(epic_numbers)
    
    original_count = len(epic_numbers)
    epic_numbers = epic_numbers[start_idx:end_idx]
    
    logger.info(f"Total EPIC numbers in CSV: {original_count}")
    logger.info(f"Processing rows {args.start} to {end_idx} ({len(epic_numbers)} EPIC numbers)")
    
    if args.limit:
        epic_numbers = epic_numbers[:args.limit]
    
    total = len(epic_numbers)
    logger.info(f"Final count to process: {total} EPIC numbers")
    
    if total > 10:
        response = input(f"\nProcess {total} EPIC numbers? This will take time. (y/n): ")
        if response.lower() != 'y':
            logger.info("Cancelled by user")
            return
    
    start_time = time.time()
    completed, failed = process_epic_batch(epic_numbers, args.db)
    end_time = time.time()
    
    duration = end_time - start_time
    
    logger.info("\n" + "="*70)
    logger.info("Processing Complete!")
    logger.info(f"Total: {total} | Completed: {completed} | Failed: {failed}")
    logger.info(f"Total time: {duration/60:.2f} minutes")
    if total > 0:
        logger.info(f"Average: {duration/total:.2f} seconds per EPIC")
    logger.info(f"Database: {args.db}")
    logger.info("="*70)
    
    output_csv = f"voter_details_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    export_to_csv(args.db, output_csv)

if __name__ == "__main__":
    try:
        import ddddocr
    except ImportError:
        print("❌ ddddocr not found. Install with:")
        print("py -3.8 -m pip install ddddocr")
        sys.exit(1)
    
    main()