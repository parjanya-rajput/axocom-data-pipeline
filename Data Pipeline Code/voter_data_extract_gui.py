import cv2
import numpy as np
import pytesseract
from pdf2image import convert_from_path
import sqlite3
import re
from pathlib import Path
from typing import List, Dict, Tuple, Optional
import logging
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk
import threading

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class VoterDataExtractorGUI:
    """Visual GUI for EPIC number extraction with real-time preview"""
    
    def __init__(self, root):
        self.root = root
        self.root.title("Voter EPIC Number Extractor - Visual Interface")
        self.root.geometry("1400x900")
        
        # Variables
        self.pdf_path = tk.StringVar()
        self.district = tk.StringVar()
        self.assembly_constituency = tk.StringVar()
        self.db_path = tk.StringVar(value="voters.db")
        
        # Box detection parameters
        self.min_width = tk.IntVar(value=250)
        self.max_width = tk.IntVar(value=1200)
        self.min_height = tk.IntVar(value=180)
        self.max_height = tk.IntVar(value=600)
        
        # EPIC extraction region parameters
        self.top_percent = tk.IntVar(value=30)
        self.right_percent = tk.IntVar(value=50)
        
        # Current state
        self.current_image = None
        self.current_boxes = []
        self.current_page_idx = 0
        self.all_images = []
        self.is_processing = False
        
        self.setup_ui()
        
    def setup_ui(self):
        """Setup the user interface"""
        # Main container
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # Configure grid weights
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(1, weight=1)
        main_frame.rowconfigure(2, weight=1)
        
        # === LEFT PANEL: Controls ===
        control_frame = ttk.LabelFrame(main_frame, text="Controls", padding="10")
        control_frame.grid(row=0, column=0, rowspan=3, sticky=(tk.W, tk.E, tk.N, tk.S), padx=(0, 10))
        
        row = 0
        
        # PDF Selection
        ttk.Label(control_frame, text="PDF File:").grid(row=row, column=0, sticky=tk.W, pady=5)
        ttk.Entry(control_frame, textvariable=self.pdf_path, width=30).grid(row=row, column=1, pady=5)
        ttk.Button(control_frame, text="Browse", command=self.browse_pdf).grid(row=row, column=2, pady=5, padx=5)
        row += 1
        
        # District
        ttk.Label(control_frame, text="District:").grid(row=row, column=0, sticky=tk.W, pady=5)
        ttk.Entry(control_frame, textvariable=self.district, width=30).grid(row=row, column=1, columnspan=2, pady=5)
        row += 1
        
        # Assembly Constituency
        ttk.Label(control_frame, text="Assembly Constituency:").grid(row=row, column=0, sticky=tk.W, pady=5)
        ttk.Entry(control_frame, textvariable=self.assembly_constituency, width=30).grid(row=row, column=1, columnspan=2, pady=5)
        row += 1
        
        # Database Path
        ttk.Label(control_frame, text="Database:").grid(row=row, column=0, sticky=tk.W, pady=5)
        ttk.Entry(control_frame, textvariable=self.db_path, width=30).grid(row=row, column=1, columnspan=2, pady=5)
        row += 1
        
        ttk.Separator(control_frame, orient='horizontal').grid(row=row, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=10)
        row += 1
        
        # Box Detection Parameters
        ttk.Label(control_frame, text="Box Detection Parameters", font=('Arial', 10, 'bold')).grid(row=row, column=0, columnspan=3, pady=5)
        row += 1
        
        ttk.Label(control_frame, text="Min Width:").grid(row=row, column=0, sticky=tk.W, pady=2)
        ttk.Scale(control_frame, from_=50, to=500, variable=self.min_width, orient=tk.HORIZONTAL, command=lambda x: self.update_preview()).grid(row=row, column=1, columnspan=2, sticky=(tk.W, tk.E), pady=2)
        ttk.Label(control_frame, textvariable=self.min_width).grid(row=row, column=2, sticky=tk.E)
        row += 1
        
        ttk.Label(control_frame, text="Max Width:").grid(row=row, column=0, sticky=tk.W, pady=2)
        ttk.Scale(control_frame, from_=500, to=2000, variable=self.max_width, orient=tk.HORIZONTAL, command=lambda x: self.update_preview()).grid(row=row, column=1, columnspan=2, sticky=(tk.W, tk.E), pady=2)
        ttk.Label(control_frame, textvariable=self.max_width).grid(row=row, column=2, sticky=tk.E)
        row += 1
        
        ttk.Label(control_frame, text="Min Height:").grid(row=row, column=0, sticky=tk.W, pady=2)
        ttk.Scale(control_frame, from_=50, to=400, variable=self.min_height, orient=tk.HORIZONTAL, command=lambda x: self.update_preview()).grid(row=row, column=1, columnspan=2, sticky=(tk.W, tk.E), pady=2)
        ttk.Label(control_frame, textvariable=self.min_height).grid(row=row, column=2, sticky=tk.E)
        row += 1
        
        ttk.Label(control_frame, text="Max Height:").grid(row=row, column=0, sticky=tk.W, pady=2)
        ttk.Scale(control_frame, from_=200, to=1000, variable=self.max_height, orient=tk.HORIZONTAL, command=lambda x: self.update_preview()).grid(row=row, column=1, columnspan=2, sticky=(tk.W, tk.E), pady=2)
        ttk.Label(control_frame, textvariable=self.max_height).grid(row=row, column=2, sticky=tk.E)
        row += 1
        
        ttk.Separator(control_frame, orient='horizontal').grid(row=row, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=10)
        row += 1
        
        # EPIC Region Parameters
        ttk.Label(control_frame, text="EPIC Region Parameters", font=('Arial', 10, 'bold')).grid(row=row, column=0, columnspan=3, pady=5)
        row += 1
        
        ttk.Label(control_frame, text="Top % (height):").grid(row=row, column=0, sticky=tk.W, pady=2)
        ttk.Scale(control_frame, from_=10, to=50, variable=self.top_percent, orient=tk.HORIZONTAL, command=lambda x: self.update_preview()).grid(row=row, column=1, columnspan=2, sticky=(tk.W, tk.E), pady=2)
        ttk.Label(control_frame, textvariable=self.top_percent).grid(row=row, column=2, sticky=tk.E)
        row += 1
        
        ttk.Label(control_frame, text="Right % (width):").grid(row=row, column=0, sticky=tk.W, pady=2)
        ttk.Scale(control_frame, from_=30, to=80, variable=self.right_percent, orient=tk.HORIZONTAL, command=lambda x: self.update_preview()).grid(row=row, column=1, columnspan=2, sticky=(tk.W, tk.E), pady=2)
        ttk.Label(control_frame, textvariable=self.right_percent).grid(row=row, column=2, sticky=tk.E)
        row += 1
        
        ttk.Separator(control_frame, orient='horizontal').grid(row=row, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=10)
        row += 1
        
        # Action Buttons
        ttk.Button(control_frame, text="Load PDF Preview", command=self.load_pdf_preview).grid(row=row, column=0, columnspan=3, pady=5, sticky=(tk.W, tk.E))
        row += 1
        
        ttk.Button(control_frame, text="Start Processing", command=self.start_processing, style='Accent.TButton').grid(row=row, column=0, columnspan=3, pady=5, sticky=(tk.W, tk.E))
        row += 1
        
        ttk.Button(control_frame, text="Export to CSV", command=self.export_csv).grid(row=row, column=0, columnspan=3, pady=5, sticky=(tk.W, tk.E))
        row += 1
        
        # === TOP RIGHT: Image Preview ===
        preview_frame = ttk.LabelFrame(main_frame, text="Image Preview with Detected Boxes", padding="10")
        preview_frame.grid(row=0, column=1, sticky=(tk.W, tk.E, tk.N, tk.S), pady=(0, 10))
        preview_frame.columnconfigure(0, weight=1)
        preview_frame.rowconfigure(0, weight=1)
        
        # Canvas for image display
        self.canvas = tk.Canvas(preview_frame, bg='gray', width=800, height=500)
        self.canvas.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # Scrollbars
        h_scroll = ttk.Scrollbar(preview_frame, orient=tk.HORIZONTAL, command=self.canvas.xview)
        h_scroll.grid(row=1, column=0, sticky=(tk.W, tk.E))
        v_scroll = ttk.Scrollbar(preview_frame, orient=tk.VERTICAL, command=self.canvas.yview)
        v_scroll.grid(row=0, column=1, sticky=(tk.N, tk.S))
        self.canvas.configure(xscrollcommand=h_scroll.set, yscrollcommand=v_scroll.set)
        
        # Page navigation
        nav_frame = ttk.Frame(preview_frame)
        nav_frame.grid(row=2, column=0, pady=5)
        ttk.Button(nav_frame, text="◄ Previous", command=self.prev_page).pack(side=tk.LEFT, padx=5)
        self.page_label = ttk.Label(nav_frame, text="Page: 0/0")
        self.page_label.pack(side=tk.LEFT, padx=10)
        ttk.Button(nav_frame, text="Next ►", command=self.next_page).pack(side=tk.LEFT, padx=5)
        
        # === BOTTOM RIGHT: Log/Status ===
        log_frame = ttk.LabelFrame(main_frame, text="Processing Log", padding="10")
        log_frame.grid(row=1, column=1, rowspan=2, sticky=(tk.W, tk.E, tk.N, tk.S))
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        
        self.log_text = tk.Text(log_frame, height=15, wrap=tk.WORD)
        self.log_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        log_scroll = ttk.Scrollbar(log_frame, orient=tk.VERTICAL, command=self.log_text.yview)
        log_scroll.grid(row=0, column=1, sticky=(tk.N, tk.S))
        self.log_text.configure(yscrollcommand=log_scroll.set)
        
        # Progress bar
        self.progress = ttk.Progressbar(log_frame, mode='indeterminate')
        self.progress.grid(row=1, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(5, 0))
        
    def log(self, message):
        """Add message to log text widget"""
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        self.root.update()
        
    def browse_pdf(self):
        """Browse for PDF file"""
        filename = filedialog.askopenfilename(
            title="Select PDF File",
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")]
        )
        if filename:
            self.pdf_path.set(filename)
            
    def load_pdf_preview(self):
        """Load PDF and show first preview page"""
        if not self.pdf_path.get():
            messagebox.showerror("Error", "Please select a PDF file first")
            return
            
        self.log("Loading PDF preview...")
        try:
            # Convert PDF to images (skip first 2 and last 1)
            images = convert_from_path(self.pdf_path.get(), dpi=200)
            
            total_pages = len(images)
            if total_pages <= 3:
                messagebox.showerror("Error", f"PDF has only {total_pages} pages, need at least 4")
                return
                
            self.all_images = [np.array(img) for img in images[2:-1]]
            self.current_page_idx = 0
            
            self.log(f"Loaded {len(self.all_images)} pages (skipped first 2 and last 1)")
            self.update_preview()
            
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load PDF: {str(e)}")
            self.log(f"ERROR: {str(e)}")
    
    def detect_boxes(self, image: np.ndarray) -> List[Tuple[int, int, int, int]]:
        """Detect rectangular boxes with current parameters"""
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        _, thresh = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY_INV)
        kernel = np.ones((3, 3), np.uint8)
        thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        boxes = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if (self.min_width.get() < w < self.max_width.get() and 
                self.min_height.get() < h < self.max_height.get()):
                boxes.append((x, y, w, h))
        
        boxes = sorted(boxes, key=lambda b: (b[1], b[0]))
        return boxes
    
    def update_preview(self):
        """Update preview with current image and parameters"""
        if not self.all_images or self.current_page_idx >= len(self.all_images):
            return
            
        image = self.all_images[self.current_page_idx].copy()
        
        # Detect boxes
        boxes = self.detect_boxes(image)
        self.current_boxes = boxes
        
        # Draw boxes and EPIC regions
        for box in boxes:
            x, y, w, h = box
            
            # Draw outer box (green)
            cv2.rectangle(image, (x, y), (x+w, y+h), (0, 255, 0), 3)
            
            # Draw EPIC region (red)
            top_height = int(h * self.top_percent.get() / 100)
            right_start = int(w * self.right_percent.get() / 100)
            
            epic_x = x + right_start
            epic_y = y
            epic_w = w - right_start
            epic_h = top_height
            
            cv2.rectangle(image, (epic_x, epic_y), (epic_x+epic_w, epic_y+epic_h), (0, 0, 255), 2)
            cv2.putText(image, "EPIC", (epic_x+5, epic_y+20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
        
        # Convert to PIL and display
        image_rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        pil_image = Image.fromarray(image_rgb)
        
        # Resize if too large
        max_width = 1000
        if pil_image.width > max_width:
            ratio = max_width / pil_image.width
            new_height = int(pil_image.height * ratio)
            pil_image = pil_image.resize((max_width, new_height), Image.Resampling.LANCZOS)
        
        photo = ImageTk.PhotoImage(pil_image)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor=tk.NW, image=photo)
        self.canvas.image = photo
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        
        self.page_label.config(text=f"Page: {self.current_page_idx + 1}/{len(self.all_images)} | Boxes: {len(boxes)}")
    
    def prev_page(self):
        """Go to previous page"""
        if self.current_page_idx > 0:
            self.current_page_idx -= 1
            self.update_preview()
    
    def next_page(self):
        """Go to next page"""
        if self.current_page_idx < len(self.all_images) - 1:
            self.current_page_idx += 1
            self.update_preview()
    
    def start_processing(self):
        """Start processing all pages"""
        if self.is_processing:
            messagebox.showwarning("Warning", "Processing already in progress")
            return
            
        if not self.pdf_path.get() or not self.district.get() or not self.assembly_constituency.get():
            messagebox.showerror("Error", "Please fill in all required fields")
            return
        
        self.is_processing = True
        self.progress.start()
        
        # Run in separate thread
        thread = threading.Thread(target=self.process_pdf)
        thread.daemon = True
        thread.start()
    
    def process_pdf(self):
        """Process PDF with current parameters"""
        try:
            extractor = VoterDataExtractor(
                pdf_path=self.pdf_path.get(),
                district=self.district.get(),
                assembly_constituency=self.assembly_constituency.get(),
                db_path=self.db_path.get(),
                min_width=self.min_width.get(),
                max_width=self.max_width.get(),
                min_height=self.min_height.get(),
                max_height=self.max_height.get(),
                top_percent=self.top_percent.get(),
                right_percent=self.right_percent.get(),
                log_callback=self.log
            )
            
            total = extractor.process_pdf()
            
            self.log(f"\n✓ Processing complete! Total EPIC numbers: {total}")
            self.log(f"✓ Database: {self.db_path.get()}")
            
            messagebox.showinfo("Success", f"Processing complete!\nExtracted {total} EPIC numbers")
            
        except Exception as e:
            self.log(f"\nERROR: {str(e)}")
            messagebox.showerror("Error", f"Processing failed: {str(e)}")
        finally:
            self.is_processing = False
            self.progress.stop()
    
    def export_csv(self):
        """Export database to CSV"""
        if not self.db_path.get():
            messagebox.showerror("Error", "No database specified")
            return
            
        try:
            import csv
            conn = sqlite3.connect(self.db_path.get())
            cursor = conn.cursor()
            
            cursor.execute('''
                SELECT epic_number, district, assembly_constituency, polling_station, 
                       page_number, box_number 
                FROM voters 
                ORDER BY page_number, box_number
            ''')
            
            filename = filedialog.asksaveasfilename(
                defaultextension=".csv",
                filetypes=[("CSV files", "*.csv"), ("All files", "*.*")]
            )
            
            if filename:
                with open(filename, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.writer(f)
                    writer.writerow(['EPIC_Number', 'District', 'Assembly_Constituency', 
                                   'Polling_Station', 'Page', 'Box'])
                    writer.writerows(cursor.fetchall())
                
                conn.close()
                self.log(f"✓ Exported to: {filename}")
                messagebox.showinfo("Success", f"Exported to:\n{filename}")
        except Exception as e:
            messagebox.showerror("Error", f"Export failed: {str(e)}")


class VoterDataExtractor:
    """Backend extractor with configurable parameters"""
    
    def __init__(self, pdf_path, district, assembly_constituency, db_path,
                 min_width, max_width, min_height, max_height,
                 top_percent, right_percent, log_callback=None):
        self.pdf_path = pdf_path
        self.district = district
        self.assembly_constituency = assembly_constituency
        self.db_path = db_path
        self.min_width = min_width
        self.max_width = max_width
        self.min_height = min_height
        self.max_height = max_height
        self.top_percent = top_percent
        self.right_percent = right_percent
        self.log_callback = log_callback
        self.polling_station = None
        self.setup_database()
    
    def log(self, message):
        if self.log_callback:
            self.log_callback(message)
        else:
            print(message)
    
    def setup_database(self):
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
    
    def construct_polling_station(self):
        filename = Path(self.pdf_path).stem
        match = re.search(r'-(\d+)$', filename)
        station_number = match.group(1) if match else "Unknown"
        
        try:
            images = convert_from_path(self.pdf_path, dpi=300, first_page=1, last_page=1)
            first_page = np.array(images[0])
            gray = cv2.cvtColor(first_page, cv2.COLOR_RGB2GRAY)
            _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            text = pytesseract.image_to_string(thresh, config=r'--oem 3 --psm 6 -l hin+eng')
            
            lines = text.split('\n')
            for line in lines:
                match = re.search(r'^\d+\s*[-–—]\s*([A-Za-z\u0900-\u097F][A-Za-z\u0900-\u097F\s]+)', line)
                if match:
                    station_name = match.group(1).strip()
                    if len(station_name) > 2:
                        return f"{station_number} - {station_name}"
        except:
            pass
        
        return station_number
    
    def process_pdf(self):
        self.polling_station = self.construct_polling_station()
        self.log(f"Polling Station: {self.polling_station}")
        
        images = convert_from_path(self.pdf_path, dpi=300)
        images = [np.array(img) for img in images[2:-1]]
        
        total_extracted = 0
        total_boxes = 0
        
        for page_idx, image in enumerate(images, start=1):
            self.log(f"Processing page {page_idx}/{len(images)}")
            boxes = self.detect_boxes(image)
            total_boxes += len(boxes)
            
            for box_idx, box in enumerate(boxes, start=1):
                try:
                    text = self.extract_epic(image, box)
                    epic = self.validate_epic(text)
                    
                    if epic:
                        self.save_to_db(epic, page_idx, box_idx)
                        total_extracted += 1
                        self.log(f"  ✓ Box {box_idx}: {epic}")
                except Exception as e:
                    self.log(f"  ✗ Box {box_idx}: Error - {str(e)}")
        
        self.log(f"\nTotal boxes: {total_boxes}, Extracted: {total_extracted}")
        return total_extracted
    
    def detect_boxes(self, image):
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
        _, thresh = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY_INV)
        kernel = np.ones((3, 3), np.uint8)
        thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        boxes = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if self.min_width < w < self.max_width and self.min_height < h < self.max_height:
                boxes.append((x, y, w, h))
        
        return sorted(boxes, key=lambda b: (b[1], b[0]))
    
    def extract_epic(self, image, box):
        x, y, w, h = box
        top_height = int(h * self.top_percent / 100)
        right_start = int(w * self.right_percent / 100)
        
        roi = image[y:y+top_height, x+right_start:x+w]
        gray_roi = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
        _, thresh_roi = cv2.threshold(gray_roi, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        denoised = cv2.fastNlMeansDenoising(thresh_roi, h=10)
        
        text = pytesseract.image_to_string(denoised, 
            config=r'--oem 3 --psm 7 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789')
        return text.strip().replace(' ', '').replace('\n', '')
    
    def validate_epic(self, text):
        matches = re.findall(r'[A-Z]{3}\d{7}', text.upper())
        if matches:
            return matches[0]
        
        clean_text = re.sub(r'[^A-Z0-9]', '', text.upper())
        for i in range(len(clean_text) - 9):
            potential = clean_text[i:i+10]
            if re.match(r'[A-Z]{3}\d{7}', potential):
                return potential
        return None
    
    def save_to_db(self, epic, page, box):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            cursor.execute('''
                INSERT INTO voters (epic_number, district, assembly_constituency, 
                                   polling_station, page_number, box_number)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (epic, self.district, self.assembly_constituency, 
                  self.polling_station, page, box))
            conn.commit()
        except sqlite3.IntegrityError:
            pass
        finally:
            conn.close()


if __name__ == "__main__":
    root = tk.Tk()
    app = VoterDataExtractorGUI(root)
    root.mainloop()