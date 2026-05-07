import cv2
import numpy as np
import pytesseract
from pdf2image import convert_from_path
import sqlite3
import re
from pathlib import Path
from typing import List, Dict, Tuple, Optional
import logging

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class VoterDataExtractor:
    """Extract EPIC numbers from Hindi PDFs and store in SQL database"""
    
    def __init__(self, pdf_path: str, district: str, assembly_constituency: str, db_path: str = "voters.db"):
        self.pdf_path = pdf_path
        self.district = district
        self.assembly_constituency = assembly_constituency
        self.db_path = db_path
        self.polling_station = None
        self.setup_database()
        
    def setup_database(self):
        """Create SQLite database and table"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS voters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                epic_number TEXT UNIQUE,
                district TEXT,
                assembly_constituency TEXT,
                polling_station TEXT,
                page_number INTEGER,
                box_number INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        conn.commit()
        conn.close()
        logger.info(f"Database initialized at {self.db_path}")
    
    def extract_polling_station_number_from_filename(self) -> str:
        """Extract polling station number from PDF filename (e.g., S28-15-1 -> 1)"""
        filename = Path(self.pdf_path).stem  # Get filename without extension
        logger.info(f"Extracting polling station number from filename: {filename}")
        
        # Pattern: Extract last number after the last hyphen
        # For S28-15-1, extract "1"
        # For S28-15-12, extract "12"
        match = re.search(r'-(\d+)$', filename)
        
        if match:
            station_number = match.group(1)
            logger.info(f"Extracted polling station number: {station_number}")
            return station_number
        else:
            logger.warning(f"Could not extract polling station number from filename: {filename}")
            return "Unknown"
    
    def extract_polling_station_name_from_first_page(self) -> str:
        """Extract polling station name from a specific box location on the first page"""
        logger.info("Extracting polling station name from defined box...")

        # =========================================================================
        # 1. DEFINE YOUR BOX COORDINATES HERE (for 300 DPI image)
        # =========================================================================
        # x = horizontal start, y = vertical start, w = width, h = height
        # You might need to adjust these based on your specific PDF layout
        BOX_X = 60  
        BOX_Y = 2005  
        BOX_W = 250 
        BOX_H = 75  
        # =========================================================================

        try:
            # Convert only first page to image
            images = convert_from_path(self.pdf_path, dpi=300, first_page=1, last_page=1)
            first_page = np.array(images[0])
            
            # --- Visual Debugging (Optional) ---
            # Uncomment the next two lines to save the full page with the box drawn on it
            # debug_img = cv2.rectangle(first_page.copy(), (BOX_X, BOX_Y), (BOX_X+BOX_W, BOX_Y+BOX_H), (0, 255, 0), 5)
            # cv2.imwrite("debug_station_location.jpg", debug_img)

            # Check if box is within image dimensions
            img_h, img_w = first_page.shape[:2]
            if BOX_X + BOX_W > img_w or BOX_Y + BOX_H > img_h:
                logger.warning("Box coordinates exceed image size! Adjusting to fit.")
            
            # Crop the region of interest (ROI)
            # Ensure we don't go out of bounds
            y1 = max(0, BOX_Y)
            y2 = min(img_h, BOX_Y + BOX_H)
            x1 = max(0, BOX_X)
            x2 = min(img_w, BOX_X + BOX_W)
            
            roi = first_page[y1:y2, x1:x2]

            if roi.size == 0:
                logger.error("Cropped region is empty. Check coordinates.")
                return "Unknown"

            # Pre-processing for Hindi OCR
            # 1. Convert to grayscale
            gray = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
            
            # 2. Resize (Upscale) - CRITICAL for Hindi text accuracy
            # Doubling the size helps Tesseract read complex characters (matras)
            gray = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            
            # 3. Apply Thresholding (Binary)
            # THRESH_OTSU automatically finds the best threshold value
            _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            
            # 4. Optional: Denoising (use if the background is dirty)
            # thresh = cv2.fastNlMeansDenoising(thresh, h=10)

            # Configure Tesseract
            # --psm 6: Assume a single uniform block of text.
            # --psm 7: Treat the image as a single text line (use this if the box is very tight on one line)
            # -l hin+eng: Prioritize Hindi, allow English
            custom_config = r'--oem 3 --psm 6 -l hin+eng'
            
            # Extract text
            text = pytesseract.image_to_string(thresh, config=custom_config)
            
            # Clean up the text
            # Remove newlines and excess whitespace
            cleaned_text = text.replace('\n', ' ').strip()
            cleaned_text = re.sub(r'\s+', ' ', cleaned_text)
            
            # Filter out common noise (optional)
            # For example, if the box captures the label "Polling Station Name:", remove it
            remove_labels = ["मतदान केन्द्र", "मतदान स्थल", "का नाम", "संख्या", ":", "-"]
            for label in remove_labels:
                cleaned_text = cleaned_text.replace(label, "")
            
            cleaned_text = cleaned_text.strip()
            
            logger.info(f"Raw OCR output: {text.strip()}")
            logger.info(f"Final extracted station name: {cleaned_text}")
            
            if not cleaned_text:
                return "Unknown"
                
            return cleaned_text

        except Exception as e:
            logger.error(f"Error extracting polling station name: {str(e)}")
            return "Unknown"
    
    def construct_polling_station(self) -> str:
        """Construct full polling station string: number - name"""
        # station_number = self.extract_polling_station_number_from_filename()
        station_name = self.extract_polling_station_name_from_first_page()

        return station_name
        
        # if station_number != "Unknown" and station_name != "Unknown":
        #     return f"{station_number} - {station_name}"
        # elif station_number != "Unknown":
        #     return station_number
        # elif station_name != "Unknown":
        #     return station_name
        # else:
        #     return "Unknown"
    
    def pdf_to_images(self, skip_first: int = 2, skip_last: int = 1) -> List[np.ndarray]:
        """Convert PDF pages to images, skipping specified pages"""
        logger.info(f"Converting PDF to images: {self.pdf_path}")
        
        # Convert PDF to images with high DPI for better OCR
        images = convert_from_path(self.pdf_path, dpi=300)
        
        # Skip first and last pages
        total_pages = len(images)
        if total_pages <= (skip_first + skip_last):
            raise ValueError(f"PDF has only {total_pages} pages, cannot skip {skip_first} first and {skip_last} last")
        
        selected_images = images[skip_first:total_pages - skip_last]
        logger.info(f"Processing {len(selected_images)} pages (skipped first {skip_first} and last {skip_last})")
        
        # Convert PIL images to numpy arrays
        return [np.array(img) for img in selected_images]
    
    def detect_boxes(self, image: np.ndarray) -> List[Tuple[int, int, int, int]]:
        """Detect rectangular boxes containing voter information"""
        # Convert to grayscale
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        
        # Apply binary threshold
        _, thresh = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY_INV)
        
        # Apply morphological operations to clean up
        kernel = np.ones((3, 3), np.uint8)
        thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel, iterations=2)
        
        # Find contours
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        boxes = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            
            # Filter boxes by size (voter boxes are typically consistent size)
            # Adjust these thresholds based on your actual PDF
            if w > 250 and h > 180 and w < 1200 and h < 600:
                boxes.append((x, y, w, h))
        
        # Sort boxes by position (top to bottom, left to right)
        boxes = sorted(boxes, key=lambda b: (b[1], b[0]))
        
        logger.info(f"Detected {len(boxes)} potential voter boxes")
        return boxes
    
    def extract_epic_from_top_right(self, image: np.ndarray, box: Tuple[int, int, int, int]) -> str:
        """Extract EPIC number from top right corner of the box"""
        x, y, w, h = box
        
        # Extract top-right region (approximately top 30% height and right 50% width)
        top_height = int(h * 0.3)
        right_start = int(w * 0.5)
        
        # Region of interest - top right corner
        roi = image[y:y+top_height, x+right_start:x+w]
        
        # Preprocess for better OCR
        gray_roi = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
        
        # Apply thresholding
        _, thresh_roi = cv2.threshold(gray_roi, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        
        # Denoise
        denoised = cv2.fastNlMeansDenoising(thresh_roi, h=10)
        
        # Configure Tesseract for English digits and uppercase letters only
        # EPIC format: 3 uppercase letters + 7 digits = 10 characters
        custom_config = r'--oem 3 --psm 7 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
        
        # Extract text
        text = pytesseract.image_to_string(denoised, config=custom_config)
        
        # Clean up extracted text
        text = text.strip().replace(' ', '').replace('\n', '')
        
        return text
    
    def validate_epic_number(self, text: str) -> Optional[str]:
        """Validate and extract EPIC number (3 letters + 7 digits)"""
        # EPIC number format: ABC1234567 (3 uppercase letters followed by 7 digits)
        epic_pattern = r'[A-Z]{3}\d{7}'
        
        # Find all matches
        matches = re.findall(epic_pattern, text.upper())
        
        if matches:
            # Return first valid match
            return matches[0]
        
        # Try to extract even if format is slightly off
        # Remove all non-alphanumeric characters
        clean_text = re.sub(r'[^A-Z0-9]', '', text.upper())
        
        # Look for pattern with 10 consecutive valid characters
        for i in range(len(clean_text) - 9):
            potential_epic = clean_text[i:i+10]
            if re.match(epic_pattern, potential_epic):
                return potential_epic
        
        return None
    
    def save_to_database(self, epic_number: str, page_number: int, box_number: int):
        """Save voter data to SQLite database"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        try:
            cursor.execute('''
                INSERT INTO voters (epic_number, district, assembly_constituency, 
                                   polling_station, page_number, box_number)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (epic_number, self.district, self.assembly_constituency, 
                  self.polling_station, page_number, box_number))
            
            conn.commit()
        except sqlite3.IntegrityError:
            logger.warning(f"Duplicate EPIC number: {epic_number} (Page {page_number}, Box {box_number})")
        finally:
            conn.close()
    
    def process_pdf(self):
        """Main processing pipeline - extract EPIC numbers and metadata"""
        try:
            # First, construct polling station (number from filename + name from PDF)
            self.polling_station = self.construct_polling_station()
            
            logger.info(f"District: {self.district}")
            logger.info(f"Assembly Constituency: {self.assembly_constituency}")
            logger.info(f"Polling Station: {self.polling_station}")
            
            # Convert PDF to images
            images = self.pdf_to_images()
            
            total_extracted = 0
            total_boxes = 0
            
            # Process each page
            for page_idx, image in enumerate(images, start=1):
                logger.info(f"Processing page {page_idx}/{len(images)}")
                
                # Detect boxes
                boxes = self.detect_boxes(image)
                total_boxes += len(boxes)
                
                # Process each box
                for box_idx, box in enumerate(boxes, start=1):
                    try:
                        # Extract text from top-right region
                        text = self.extract_epic_from_top_right(image, box)
                        
                        # Validate and extract EPIC number
                        epic_number = self.validate_epic_number(text)
                        
                        if epic_number:
                            # Save to database
                            self.save_to_database(epic_number, page_idx, box_idx)
                            total_extracted += 1
                            logger.info(f"✓ Page {page_idx}, Box {box_idx}: {epic_number}")
                        else:
                            logger.warning(f"✗ Page {page_idx}, Box {box_idx}: No valid EPIC found (extracted: '{text}')")
                    
                    except Exception as e:
                        logger.error(f"Error processing box {box_idx} on page {page_idx}: {str(e)}")
                        continue
            
            logger.info(f"Processing complete!")
            logger.info(f"Total boxes detected: {total_boxes}")
            logger.info(f"Total EPIC numbers extracted: {total_extracted}")
            if total_boxes > 0:
                logger.info(f"Success rate: {(total_extracted/total_boxes*100):.1f}%")
            
            return total_extracted
            
        except Exception as e:
            logger.error(f"Error processing PDF: {str(e)}")
            raise
    
    def export_to_sql_file(self, output_path: str = "voters_export.sql"):
        """Export database to SQL file"""
        conn = sqlite3.connect(self.db_path)
        
        with open(output_path, 'w', encoding='utf-8') as f:
            for line in conn.iterdump():
                f.write(f"{line}\n")
        
        conn.close()
        logger.info(f"Database exported to {output_path}")
    
    def export_to_csv(self, output_path: str = "epic_numbers.csv"):
        """Export voter data to CSV file"""
        import csv
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT epic_number, district, assembly_constituency, polling_station, 
                   page_number, box_number 
            FROM voters 
            ORDER BY page_number, box_number
        ''')
        
        with open(output_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(['EPIC_Number', 'District', 'Assembly_Constituency', 
                           'Polling_Station', 'Page', 'Box'])
            writer.writerows(cursor.fetchall())
        
        conn.close()
        logger.info(f"Voter data exported to {output_path}")


# Usage example
if __name__ == "__main__":
    import sys
    
    print("=" * 70)
    print("EPIC Number Extractor with Tesseract OCR")
    print("=" * 70)
    
    # Get PDF path
    if len(sys.argv) > 1:
        pdf_path = sys.argv[1]
    
    # Get district name
    if len(sys.argv) > 2:
        district = sys.argv[2]
    else:
        district = input("Enter District name: ").strip()
        if not district:
            district = "Unknown"
    
    # Get assembly constituency
    if len(sys.argv) > 3:
        assembly_constituency = sys.argv[3]
    else:
        assembly_constituency = input("Enter Assembly Constituency name: ").strip()
        if not assembly_constituency:
            assembly_constituency = "Unknown"
    
    print("=" * 70)
    print(f"PDF File: {pdf_path}")
    print(f"District: {district}")
    print(f"Assembly Constituency: {assembly_constituency}")
    print(f"Database: voters.db")
    print("=" * 70)
    print("\nExtracting polling station info...")
    print("  - Number: from filename (last digit(s) after hyphen)")
    print("  - Name: from PDF first page")
    print("=" * 70)
    
    # Initialize extractor
    extractor = VoterDataExtractor(
        pdf_path=pdf_path,
        district=district,
        assembly_constituency=assembly_constituency,
        db_path="voters.db"
    )
    
    # Process the PDF
    total_extracted = extractor.process_pdf()
    
    # Export to files
    extractor.export_to_sql_file("voters_export.sql")
    extractor.export_to_csv("epic_numbers.csv")
    
    print("\n" + "=" * 70)
    print("✓ Processing complete!")
    print(f"✓ District: {district}")
    print(f"✓ Assembly Constituency: {assembly_constituency}")
    print(f"✓ Polling Station: {extractor.polling_station}")
    print(f"✓ Total EPIC numbers extracted: {total_extracted}")
    print(f"✓ Database: voters.db")
    print(f"✓ SQL export: voters_export.sql")
    print(f"✓ CSV export: epic_numbers.csv")
    print("=" * 70)