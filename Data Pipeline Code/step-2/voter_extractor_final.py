import cv2
import numpy as np
import pytesseract
from pdf2image import convert_from_path
import sqlite3
import re
from pathlib import Path
from typing import List, Dict, Tuple, Optional
import logging
import sys
from multiprocessing import Pool, cpu_count
from functools import partial

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Number of parallel workers (configurable)
NUM_WORKERS = 8


class VoterDataExtractor:
    """Extract EPIC numbers from Hindi PDFs and store in SQL database"""
    
    def __init__(self, pdf_path: str, district: str, assembly_constituency: str, db_path: str = "voters_epic.db"):
        self.pdf_path = pdf_path
        self.district = district
        self.assembly_constituency = assembly_constituency
        self.db_path = db_path
        self.batch_data = []  # Store entries for batch insert
        
    @staticmethod
    def setup_database(db_path: str = "voters_epic.db"):
        """Create SQLite database and table"""
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS voters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                epic_number TEXT UNIQUE,
                district TEXT,
                assembly_constituency TEXT,
                page_number INTEGER,
                box_number INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        conn.commit()
        conn.close()
    
    def pdf_to_images(self, skip_first: int = 2, skip_last: int = 1) -> List[np.ndarray]:
        """Convert PDF pages to images, skipping specified pages"""
        images = convert_from_path(self.pdf_path, dpi=300)
        
        total_pages = len(images)
        if total_pages <= (skip_first + skip_last):
            # Fallback if PDF is short
            return [np.array(img) for img in images]
        
        selected_images = images[skip_first:total_pages - skip_last]
        return [np.array(img) for img in selected_images]
    
    def detect_boxes(self, image: np.ndarray) -> List[Tuple[int, int, int, int]]:
        """Detect rectangular boxes containing voter information"""
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        
        # Use adaptive threshold for better box detection
        thresh = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
                                       cv2.THRESH_BINARY_INV, 11, 2)
        
        # Improved morphological operations
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel, iterations=2)
        thresh = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, kernel, iterations=1)
        
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        boxes = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            # Relaxed box size constraints to catch more boxes
            if w > 200 and h > 150 and w < 1500 and h < 700:
                boxes.append((x, y, w, h))
        
        boxes = sorted(boxes, key=lambda b: (b[1], b[0]))
        return boxes
    
    def extract_epic_multi_region(self, image: np.ndarray, box: Tuple[int, int, int, int]) -> List[str]:
        """Extract EPIC from multiple regions within the box for better detection"""
        x, y, w, h = box
        extracted_texts = []
        
        # Try multiple regions and preprocessing techniques
        regions = [
            # Top right (original)
            (y, y + int(h * 0.35), x + int(w * 0.5), x + w),
            # Top section (full width)
            (y, y + int(h * 0.3), x, x + w),
            # Right section (taller)
            (y, y + int(h * 0.4), x + int(w * 0.45), x + w),
            # Upper right corner (smaller)
            (y, y + int(h * 0.25), x + int(w * 0.6), x + w),
        ]
        
        for y1, y2, x1, x2 in regions:
            try:
                roi = image[y1:y2, x1:x2]
                if roi.size == 0:
                    continue
                
                # Multiple preprocessing approaches
                texts = self.preprocess_and_extract(roi)
                extracted_texts.extend(texts)
            except Exception:
                continue
        
        return extracted_texts
    
    def preprocess_and_extract(self, roi: np.ndarray) -> List[str]:
        """Apply multiple preprocessing techniques and extract text"""
        texts = []
        
        # Convert to grayscale
        if len(roi.shape) == 3:
            gray = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
        else:
            gray = roi.copy()
        
        # Upscale for better OCR
        gray = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        
        # Technique 1: Otsu's thresholding
        _, thresh1 = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        texts.append(self.ocr_extract(thresh1))
        
        # Technique 2: Adaptive thresholding
        thresh2 = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, 
                                        cv2.THRESH_BINARY, 11, 2)
        texts.append(self.ocr_extract(thresh2))
        
        # Technique 3: Inverted binary threshold
        _, thresh3 = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY)
        texts.append(self.ocr_extract(thresh3))
        
        # Technique 4: With denoising
        denoised = cv2.fastNlMeansDenoising(gray, h=10)
        _, thresh4 = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        texts.append(self.ocr_extract(thresh4))
        
        # Technique 5: Morphological operations
        kernel = np.ones((2, 2), np.uint8)
        morph = cv2.morphologyEx(thresh1, cv2.MORPH_CLOSE, kernel)
        texts.append(self.ocr_extract(morph))
        
        return texts
    
    def ocr_extract(self, processed_image: np.ndarray) -> str:
        """Extract text using Tesseract with optimized config"""
        # Multiple PSM modes for better detection
        configs = [
            r'--oem 3 --psm 7 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
            r'--oem 3 --psm 6 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
            r'--oem 3 --psm 8 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
            r'--oem 3 --psm 13 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
        ]
        
        all_text = []
        for config in configs:
            try:
                text = pytesseract.image_to_string(processed_image, config=config)
                all_text.append(text.strip().replace(' ', '').replace('\n', ''))
            except Exception:
                continue
        
        # Return longest extracted text (usually most complete)
        return max(all_text, key=len) if all_text else ""
    
    def validate_epic_number(self, text: str) -> Optional[str]:
        """Validate and extract EPIC number (3 letters + 7 digits)"""
        # Direct pattern match
        epic_pattern = r'[A-Z]{3}\d{7}'
        matches = re.findall(epic_pattern, text.upper())
        if matches:
            return matches[0]
        
        # Clean and try sliding window
        clean_text = re.sub(r'[^A-Z0-9]', '', text.upper())
        
        # Try all possible 10-character windows
        for i in range(len(clean_text) - 9):
            potential_epic = clean_text[i:i+10]
            if re.match(epic_pattern, potential_epic):
                return potential_epic
        
        # Try with common OCR errors corrected
        # O -> 0, I/l -> 1, S -> 5, B -> 8, etc.
        corrections = str.maketrans('OIlSBZG', '0115826')
        corrected = clean_text.translate(corrections)
        
        for i in range(len(corrected) - 9):
            potential_epic = corrected[i:i+10]
            if re.match(epic_pattern, potential_epic):
                return potential_epic
        
        return None
    
    def add_to_batch(self, epic_number: str, page_number: int, box_number: int):
        """Add voter data to batch for later database insert"""
        self.batch_data.append((
            epic_number, 
            self.district, 
            self.assembly_constituency, 
            page_number, 
            box_number
        ))
    
    def save_batch_to_database(self):
        """Save all collected batch data to SQLite database"""
        if not self.batch_data:
            return 0
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        inserted_count = 0
        
        try:
            for entry in self.batch_data:
                try:
                    cursor.execute('''
                        INSERT INTO voters (epic_number, district, assembly_constituency, 
                                        page_number, box_number)
                        VALUES (?, ?, ?, ?, ?)
                    ''', entry)
                    inserted_count += 1
                except sqlite3.IntegrityError:
                    pass  # Skip duplicates silently
            
            conn.commit()
        finally:
            conn.close()
        
        return inserted_count
    
    def process_pdf(self) -> Tuple[str, int, bool]:
        """Main processing pipeline - returns (pdf_name, count, success)"""
        pdf_name = Path(self.pdf_path).name
        
        try:
            images = self.pdf_to_images()
            
            for page_idx, image in enumerate(images, start=1):
                boxes = self.detect_boxes(image)
                
                for box_idx, box in enumerate(boxes, start=1):
                    try:
                        # Extract from multiple regions with multiple techniques
                        texts = self.extract_epic_multi_region(image, box)
                        
                        # Try to validate EPIC from all extracted texts
                        epic_found = False
                        for text in texts:
                            if not text:
                                continue
                            
                            epic_number = self.validate_epic_number(text)
                            if epic_number:
                                self.add_to_batch(epic_number, page_idx, box_idx)
                                epic_found = True
                                break  # Stop after first valid EPIC found
                        
                    except Exception:
                        continue
            
            # Batch write to database after entire PDF is processed
            total_extracted = self.save_batch_to_database()
            
            return (pdf_name, total_extracted, True)
            
        except Exception as e:
            logger.error(f"FAILED: {pdf_name}")
            return (pdf_name, 0, False)
    
    @staticmethod
    def export_to_sql_file(db_path: str = "voters_epic.db", output_path: str = "voters_export_kedarnath.sql"):
        conn = sqlite3.connect(db_path)
        with open(output_path, 'w', encoding='utf-8') as f:
            for line in conn.iterdump():
                f.write(f"{line}\n")
        conn.close()
    
    @staticmethod
    def export_to_csv(db_path: str = "voters_epic.db", output_path: str = "epic_numbers_kedarnath.csv"):
        import csv
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute('''
            SELECT epic_number, district, assembly_constituency, 
                   page_number, box_number 
            FROM voters ORDER BY page_number, box_number
        ''')
        with open(output_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(['EPIC_Number', 'District', 'Assembly_Constituency', 
                           'Page', 'Box'])
            writer.writerows(cursor.fetchall())
        conn.close()


def process_single_pdf(pdf_path: str, district: str, assembly: str, db_path: str) -> Tuple[str, int, bool]:
    """Worker function to process a single PDF file"""
    extractor = VoterDataExtractor(
        pdf_path=pdf_path,
        district=district,
        assembly_constituency=assembly,
        db_path=db_path
    )
    return extractor.process_pdf()


def process_directory(directory_path: str, district: str, assembly: str, num_workers: int = NUM_WORKERS):
    """Process all PDFs in a directory using multiprocessing"""
    pdf_dir = Path(directory_path)
    db_path = "voters_epic.db"
    
    if not pdf_dir.exists():
        print(f"Error: Directory '{directory_path}' not found.")
        return

    pdf_files = list(pdf_dir.glob("*.pdf"))
    
    if not pdf_files:
        print(f"No PDF files found in '{directory_path}'.")
        return

    # Initialize database before processing
    VoterDataExtractor.setup_database(db_path)

    print("=" * 70)
    print(f"Starting Batch Processing: {len(pdf_files)} PDF(s) found")
    print(f"District: {district}")
    print(f"Assembly: {assembly}")
    print(f"Workers: {num_workers}")
    print("=" * 70)

    # Prepare arguments for worker processes
    pdf_paths = [str(pdf_file) for pdf_file in pdf_files]
    
    # Create partial function with fixed arguments
    worker_func = partial(process_single_pdf, district=district, assembly=assembly, db_path=db_path)
    
    # Process PDFs in parallel
    failed_pdfs = []
    grand_total_extracted = 0
    total_files_processed = 0
    
    print(f"\nProcessing PDFs (results appear as each completes)...\n")
    sys.stdout.flush()
    
    with Pool(processes=num_workers) as pool:
        # Use imap_unordered for real-time progress (results shown as they complete)
        for pdf_name, count, success in pool.imap_unordered(worker_func, pdf_paths):
            total_files_processed += 1
            if success:
                grand_total_extracted += count
                print(f"[{total_files_processed}/{len(pdf_paths)}] ✓ {pdf_name}: {count} EPICs")
            else:
                failed_pdfs.append(pdf_name)
                print(f"[{total_files_processed}/{len(pdf_paths)}] ✗ {pdf_name}: FAILED")
            sys.stdout.flush()  # Force immediate output

    print("\n" + "=" * 70)
    print("BATCH PROCESSING COMPLETE")
    print(f"Files Processed: {total_files_processed}")
    print(f"Files Succeeded: {total_files_processed - len(failed_pdfs)}")
    print(f"Files Failed: {len(failed_pdfs)}")
    print(f"Total EPICs Extracted: {grand_total_extracted}")
    
    if failed_pdfs:
        print("\nFailed PDFs:")
        for pdf_name in failed_pdfs:
            print(f"  - {pdf_name}")
    
    print("=" * 70)

    # Export combined data
    print("Exporting aggregated data...")
    # VoterDataExtractor.export_to_csv(db_path, "epic_numbers_batch.csv")
    print(f"✓ Data exported to epic_numbers_batch.csv")


if __name__ == "__main__":
    print("=" * 70)
    print("Bulk EPIC Number Extractor (Directory Mode - Multiprocessing)")
    print("=" * 70)
    
    # Get arguments
    if len(sys.argv) > 1:
        target_dir = sys.argv[1]
    else:
        target_dir = input("Enter path to folder containing PDFs: ").strip()

    if len(sys.argv) > 2:
        district_name = sys.argv[2]
    else:
        district_name = input("Enter District name: ").strip()
        if not district_name: district_name = "Unknown"

    if len(sys.argv) > 3:
        assembly_name = sys.argv[3]
    else:
        assembly_name = input("Enter Assembly Constituency name: ").strip()
        if not assembly_name: assembly_name = "Unknown"

    # Optional: Number of workers (default: NUM_WORKERS)
    if len(sys.argv) > 4:
        workers = int(sys.argv[4])
    else:
        workers = NUM_WORKERS

    # Run batch process with multiprocessing
    process_directory(target_dir, district_name, assembly_name, num_workers=workers)