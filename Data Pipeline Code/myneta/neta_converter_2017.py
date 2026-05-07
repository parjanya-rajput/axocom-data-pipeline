import os
import re
import json
import datetime

# Configuration: Directory containing the .md files
INPUT_DIRECTORY = r"P:\Data Collection\2017\Uttarakhand\Candidates_MD"
OUTPUT_FILE = 'candidates_parsed.json'
SKIPPED_LOG_FILE = 'skipped_files.log'
ERROR_LOG_FILE = 'error_log.txt'

def clean_cell_value(text):
    """
    Cleans a table cell value by removing markdown formatting,
    handling <br> tags, and standardizing spaces.
    """
    if not text:
        return ""
    # Replace <br> tags with space
    text = text.replace('<br>', ' ').replace('<br/>', ' ').replace('<BR>', ' ')
    # Remove bolding **
    text = text.replace('**', '')
    # Remove links [text](url) -> text
    text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', text)
    # Remove "0*(Value Not Given)" artifacts
    text = text.replace('0*(Value Not Given)', '')
    text = text.replace('0\\*(Value Not Given)', '')
    # Collapse multiple spaces
    text = re.sub(r'\s+', ' ', text).strip()
    return text

def parse_markdown_table(table_text):
    """
    Parses a markdown table into a list of dictionaries.
    Robustly handles empty headers, multiple separator lines, and messy spacing.
    """
    if not table_text:
        return []
        
    lines = [line.strip() for line in table_text.strip().split('\n')]
    # Filter for table lines (must start with |)
    table_lines = [line for line in lines if line.startswith('|')]
    
    if len(table_lines) < 2:
        return []

    # 1. Identify Headers
    header_line = table_lines[0].strip('|')
    headers = [h.strip() for h in header_line.split('|')]
    
    # Check if headers are empty
    is_header_empty = all(not h.strip() for h in headers)
    
    # If headers are empty, create generic keys
    if is_header_empty:
        headers = [f"col_{i+1}" for i in range(len(headers))]

    # 2. Find the Start of Data
    data_start_index = 1
    for i in range(1, len(table_lines)):
        line = table_lines[i]
        content_check = line.replace('|', '').replace('-', '').replace(':', '').strip()
        
        if not content_check:
            continue
        else:
            data_start_index = i
            break
            
    if data_start_index >= len(table_lines):
        return []

    data = []
    for line in table_lines[data_start_index:]:
        row_values = [v.strip() for v in line.strip('|').split('|')]
        
        if len(row_values) < len(headers):
            row_values += [''] * (len(headers) - len(row_values))
        elif len(row_values) > len(headers):
            row_values = row_values[:len(headers)]
            
        row_dict = {}
        for i, header in enumerate(headers):
            if header.startswith('col_'):
                key = header
            else:
                key = clean_cell_value(header).replace(' ', '_').lower()
                if not key: key = f"col_{i+1}"
            
            row_dict[key] = clean_cell_value(row_values[i])
            
        data.append(row_dict)
        
    return data

def extract_section_text(full_text, header_pattern):
    """
    Extracts text starting from the header_pattern until the next '###' header or end of string.
    """
    pattern = re.compile(rf'{header_pattern}(.*?)(?=\n###|\Z)', re.DOTALL | re.IGNORECASE)
    match = pattern.search(full_text)
    if match:
        return match.group(1).strip()
    return ""

def detect_page_not_found(content):
    """
    Detects if the file contains 'page not found' or similar error messages.
    Returns True if it's an error page, False otherwise.
    """
    error_patterns = [
        r'page\s+not\s+found',
        r'404',
        r'not\s+found',
        r'error\s+404',
        r'file\s+not\s+found',
        r'content\s+not\s+available',
        r'no\s+data\s+available',
    ]
    
    content_lower = content.lower()
    for pattern in error_patterns:
        if re.search(pattern, content_lower):
            # Double-check it's not just in a disclaimer or footer
            # by checking if there's actual candidate data
            if not re.search(r'Assets:|Liabilities:|Party:', content):
                return True
    
    return False

def extract_name_robust(content):
    """
    Robustly extracts candidate name using multiple fallback strategies.
    """
    # Strategy 1: After profile image with ## heading
    patterns = [
        # Pattern 1: ![profile image](...) followed by ## NAME
        r'!\[profile image\].*?\n+\s*##\s+([^\n\(]+?)(?:\s*\(Winner\)|\s*$)',
        
        # Pattern 2: ## NAME right after image (no newline)
        r'!\[profile image\][^\n]*##\s+([^\n\(]+?)(?:\s*\(Winner\)|\s*$)',
        
        # Pattern 3: Just ## NAME (any h2 heading near the top)
        r'^\s*##\s+([A-Z][^\n\(]+?)(?:\s*\(Winner\)|\s*$)',
        
        # Pattern 4: Look for **NAME** in bold near the top
        r'^\s*\*\*([A-Z][A-Z\s]+)\*\*',
        
        # Pattern 5: After profile image, any heading level
        r'!\[profile image\].*?\n+\s*#+\s+([^\n\(]+?)(?:\s*\(Winner\)|\s*$)',
        
        # Pattern 6: h2 or h3 heading with ALL CAPS name
        r'^\s*#{2,3}\s+([A-Z][A-Z\s]+?)(?:\s*\(|\n|$)',
    ]
    
    for pattern in patterns:
        match = re.search(pattern, content, re.MULTILINE | re.DOTALL)
        if match:
            name = match.group(1).strip()
            # Clean up the name
            name = re.sub(r'\s+', ' ', name)  # Normalize spaces
            name = name.replace('**', '')  # Remove bold markers
            # Validate: should be at least 3 characters and contain letters
            if len(name) >= 3 and re.search(r'[A-Za-z]', name):
                return name
    
    # Strategy 2: Look for name in a different section
    # Sometimes the name appears in the title or first paragraph
    lines = content.split('\n')
    for i, line in enumerate(lines[:20]):  # Check first 20 lines
        line = line.strip()
        # Look for lines with candidate-like names (ALL CAPS, multiple words)
        if re.match(r'^[A-Z][A-Z\s]{5,50}$', line):
            # Validate it's not a section header
            if not any(keyword in line.lower() for keyword in ['details', 'assets', 'liabilities', 'criminal', 'education']):
                return line.strip()
    
    return ""

def safe_int_extract(pattern, text, default=0):
    """Safely extract integer from text using regex pattern."""
    match = re.search(pattern, text)
    if match:
        try:
            return int(match.group(1).replace(',', ''))
        except (ValueError, AttributeError):
            return default
    return default

def process_file(filepath, filename, verbose=False):
    """Process a single candidate file and return structured data."""
    with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
        content = f.read()

    # Check if file is empty or too short
    if len(content.strip()) < 100:
        raise ValueError("File too short or empty")

    # Check for "page not found" errors
    if detect_page_not_found(content):
        raise ValueError("Page not found")

    # --- 1. Basic Extraction (Regex) ---
    file_id_match = re.search(r'candidate[_-]?(\d+)\.md', filename)
    candidate_id = int(file_id_match.group(1)) if file_id_match else 0

    # IMPROVED: Name Extraction with robust fallback
    name = extract_name_robust(content)
    if not name:
        # Last resort: extract from filename or mark as unknown
        name = f"UNKNOWN_{candidate_id}"

    # Image extraction with comprehensive fallback patterns
    img_patterns = [
        # Pattern 1: Standard markdown image with any alt text
        r'!\[[^\]]*\]\((https?://[^\)]+\.(?:jpg|jpeg|png|gif)[^\)]*)\)',
        
        # Pattern 2: Specifically "profile image" (case insensitive)
        r'!\[profile\s*image\]\(([^\)]+)\)',
        
        # Pattern 3: Any markdown image near the top
        r'!\[[^\]]*\]\(([^\)]+\.(?:jpg|jpeg|png|gif)[^\)]*)\)',
        
        # Pattern 4: myneta.info specific URL pattern
        r'!\[.*?\]\((.*?myneta.*?\.jpg.*?)\)',
        
        # Pattern 5: HTML img tag
        r'<img[^>]+src=["\']([^"\']+)["\']',
        
        # Pattern 6: Any URL ending in image extension
        r'(https?://[^\s\)]+\.(?:jpg|jpeg|png|gif))',
    ]
    
    candidate_image = ""
    for i, pattern in enumerate(img_patterns):
        img_match = re.search(pattern, content, re.IGNORECASE)
        if img_match:
            candidate_image = img_match.group(1).strip()
            # Clean up the URL
            candidate_image = candidate_image.rstrip(')')
            if candidate_image:
                if verbose:
                    print(f"    Image found using pattern {i+1}: {candidate_image[:60]}...")
                break
    
    if not candidate_image and verbose:
        print(f"    WARNING: No image found in {filename}")
        # Show first 500 chars to help debug
        print(f"    First 500 chars: {content[:500]}")

    # Constituency extraction with multiple patterns
    const_patterns = [
        r'#####\s+(.*?)\s+\(',
        r'Assembly Constituency[:\s]+([^\n\(]+)',
        r'Constituency[:\s]+([^\n\(]+)',
    ]
    assembly_constituency = ""
    for pattern in const_patterns:
        const_match = re.search(pattern, content, re.IGNORECASE)
        if const_match:
            assembly_constituency = const_match.group(1).strip()
            break

    # Party extraction with error handling
    party_patterns = [
        r'\*\*Party:\*\*\s*([^\n]+)',
        r'Party:\s*([^\n]+)',
    ]
    party = ""
    for pattern in party_patterns:
        party_match = re.search(pattern, content)
        if party_match:
            party = clean_cell_value(party_match.group(1))
            break

    # Relation name
    relation_patterns = [
        r'\*\*S/o.*?W/o:\*\*\s*([^\n]+)',
        r'S/o\|D/o\|W/o[:\s]+([^\n]+)',
    ]
    relation_name = ""
    for pattern in relation_patterns:
        relation_match = re.search(pattern, content)
        if relation_match:
            relation_name = clean_cell_value(relation_match.group(1))
            break

    # Age extraction
    age = safe_int_extract(r'\*\*Age:\*\*\s*(\d+)', content, 0)
    if age == 0:
        age = safe_int_extract(r'Age:\s*(\d+)', content, 0)

    # Voter enrollment
    voter_patterns = [
        r'\*\*Name Enrolled as Voter in:\*\*\s*([^\n]+)',
        r'Name Enrolled as Voter in[:\s]+([^\n]+)',
    ]
    name_enrolled_as_voter_in = ""
    for pattern in voter_patterns:
        voter_match = re.search(pattern, content)
        if voter_match:
            name_enrolled_as_voter_in = clean_cell_value(voter_match.group(1))
            break

    # Professions
    self_prof_patterns = [
        r'\*\*Self Profession:\*\*\s*([^\n]+)',
        r'Self Profession[:\s]+([^\n]+)',
    ]
    self_profession = ""
    for pattern in self_prof_patterns:
        self_prof_match = re.search(pattern, content)
        if self_prof_match:
            self_profession = clean_cell_value(self_prof_match.group(1))
            break

    spouse_prof_patterns = [
        r'\*\*Spouse Profession:\*\*\s*([^\n]+)',
        r'Spouse Profession[:\s]+([^\n]+)',
    ]
    spouse_profession = ""
    for pattern in spouse_prof_patterns:
        spouse_prof_match = re.search(pattern, content)
        if spouse_prof_match:
            spouse_profession = clean_cell_value(spouse_prof_match.group(1))
            break

    # Criminal cases with multiple detection methods
    criminal_cases = 0
    cases_match = re.search(r'Cases\s*(\d+)', content)
    if cases_match:
        criminal_cases = int(cases_match.group(1))
    elif re.search(r'No criminal cases', content, re.IGNORECASE):
        criminal_cases = 0
    elif re.search(r'0\s+criminal cases', content, re.IGNORECASE):
        criminal_cases = 0

    # Assets extraction with fallback
    assets_patterns = [
        r'Assets:.*?Rs\s*([\d,]+)',
        r'\*\*Rs\s*([\d,]+)\*\*.*?Lacs?\+',
    ]
    assets_val = "0"
    for pattern in assets_patterns:
        assets_match = re.search(pattern, content, re.DOTALL)
        if assets_match:
            assets_val = assets_match.group(1)
            break

    # Liabilities extraction with fallback
    liabilities_patterns = [
        r'Liabilities:.*?Rs\s*([\d,]+)',
        r'Liabilities.*?\*\*Rs\s*([\d,]+)\*\*',
    ]
    liabilities_val = "0"
    for pattern in liabilities_patterns:
        liabilities_match = re.search(pattern, content, re.DOTALL)
        if liabilities_match:
            liabilities_val = liabilities_match.group(1)
            break

    # Education
    education_section = extract_section_text(content, r'### Educational Details')
    if not education_section:
        education_section = extract_section_text(content, r'## Educational Details')
    
    cat_match = re.search(r'Category:\s*([^\n]+)', education_section)
    education_category = clean_cell_value(cat_match.group(1)) if cat_match else ""
    
    # University name extraction
    edu_lines = [line.strip() for line in education_section.split('\n') if line.strip()]
    university_name = ""
    for i, line in enumerate(edu_lines):
        if "Category:" in line and i + 1 < len(edu_lines):
            university_name = clean_cell_value(edu_lines[i+1])
            break
    
    # If not found, try alternative pattern
    if not university_name:
        uni_match = re.search(r'(?:from|in)\s+([^\n]{10,100}(?:University|College|Institute)[^\n]*)', education_section, re.IGNORECASE)
        if uni_match:
            university_name = clean_cell_value(uni_match.group(1))

    # --- 2. Table Extraction Helper ---
    def get_table_data(header_regex):
        """Extract table data with error handling."""
        try:
            section_text = extract_section_text(content, header_regex)
            if not section_text:
                return []
            table_start = section_text.find('|')
            if table_start != -1:
                return parse_markdown_table(section_text[table_start:])
        except Exception as e:
            print(f"  Warning: Error parsing table for pattern '{header_regex}': {e}")
        return []

    # --- 3. Special Logic for Criminal Cases (Bullets + Tables) ---
    def get_criminal_cases_data():
        """Extract criminal cases with comprehensive error handling."""
        combined_data = []
        
        try:
            # Part A: Brief Details (Bullet Points)
            details_text = extract_section_text(content, r'### Details of Criminal Cases')
            if not details_text:
                details_text = extract_section_text(content, r'## Details of Criminal Cases')
            
            # Find lines starting with - or *
            bullets = re.findall(r'^[\-\*]\s+(.+)', details_text, re.MULTILINE)
            for bullet in bullets:
                clean_bullet = clean_cell_value(bullet)
                if clean_bullet and clean_bullet.lower() not in ['nil', 'none', 'na']:
                    combined_data.append({"description": clean_bullet, "type": "brief_detail"})

            # Part B: "Cases where Pending" Table
            pending_table = get_table_data(r'### Cases where Pending')
            if pending_table:
                for row in pending_table:
                    row["type"] = "pending_case"
                    combined_data.append(row)
                    
            # Part C: "Cases where Convicted" Table
            convicted_table = get_table_data(r'### Cases where Convicted')
            if convicted_table:
                for row in convicted_table:
                    row["type"] = "convicted_case"
                    combined_data.append(row)
        except Exception as e:
            print(f"  Warning: Error parsing criminal cases: {e}")
        
        return combined_data

    # --- 4. Detailed Data Extraction with Error Handling ---
    pan_itr = get_table_data(r'### Details of PAN and status of Income Tax return')
    if not pan_itr:
        pan_itr = get_table_data(r'## Details of PAN')
    
    details_of_criminal_cases = get_criminal_cases_data()
    
    details_of_movable_assets = get_table_data(r'### Details of Movable Assets')
    if not details_of_movable_assets:
        details_of_movable_assets = get_table_data(r'## Movable Assets')
    
    details_of_immovable_assets = get_table_data(r'### Details of Immovable Assets')
    if not details_of_immovable_assets:
        details_of_immovable_assets = get_table_data(r'## Immovable Assets')
    
    details_of_liabilities = get_table_data(r'### Details of Liabilities')
    if not details_of_liabilities:
        details_of_liabilities = get_table_data(r'## Liabilities')
    
    contracts = get_table_data(r'### Contracts with appropriate Govt')
    if not contracts:
        contracts = get_table_data(r'## Contracts')

    # --- 5. Source of Income Formatting ---
    source_income_raw = get_table_data(r'### Sources Of Income \(Details\)')
    if not source_income_raw:
        source_income_raw = get_table_data(r'## Sources Of Income')
    
    source_of_income = []
    
    for row in source_income_raw:
        values = list(row.values())
        if len(values) >= 2:
            relation = values[0]
            income_source = values[1]
            if relation and income_source and income_source.upper() not in ['NA', 'NIL', 'NONE', '']:
                 source_of_income.append(f"{relation}: {income_source}")
        elif len(values) == 1:
             if values[0] and values[0].upper() not in ['NA', 'NIL', 'NONE', '']:
                 source_of_income.append(values[0])
    
    # Fallback: use professions if source of income is empty
    if not source_of_income:
        if self_profession and self_profession.upper() not in ['NA', 'NIL', 'NONE']:
            source_of_income.append(f"Self: {self_profession}")
        if spouse_profession and spouse_profession.upper() not in ['NA', 'NIL', 'NONE']:
            source_of_income.append(f"Spouse: {spouse_profession}")

    # --- 6. JSON Construction ---
    candidate_obj = {
        "id": candidate_id,
        "name": name,
        "candidate_image": candidate_image,
        "assembly_constituency": assembly_constituency,
        "party": party,
        "s/o|d/o|w/o": relation_name,
        "age": age,
        "name_enrolled_as_voter_in": name_enrolled_as_voter_in,
        "self_profession": self_profession,
        "spouse_profession": spouse_profession,
        "criminal_cases": criminal_cases,
        "assets": assets_val,
        "liabilities": liabilities_val,
        "education_category": education_category,
        "university_name": university_name,
        "pan_itr": pan_itr,
        "details_of_criminal_cases": details_of_criminal_cases,
        "details_of_movable_assets": details_of_movable_assets,
        "details_of_immovable_assets": details_of_immovable_assets,
        "details_of_liabilities": details_of_liabilities,
        "source_of_income": source_of_income,
        "contracts": contracts,
        "social_profiles": {},
        "created_at": str(datetime.datetime.now())
    }

    return candidate_obj

def main():
    """Main execution function with comprehensive error handling and logging."""
    import sys
    
    # Check for verbose flag
    verbose = '--verbose' in sys.argv or '-v' in sys.argv
    
    all_candidates = []
    skipped_files = []
    error_details = []
    missing_images = []  # Track files with missing images
    
    print("=" * 60)
    print("Myneta Candidate Data Parser")
    if verbose:
        print("(Verbose mode enabled)")
    print("=" * 60)
    
    if not os.path.exists(INPUT_DIRECTORY):
        print(f"Error: Directory '{INPUT_DIRECTORY}' not found.")
        return

    # Get list of all .md files
    md_files = [f for f in os.listdir(INPUT_DIRECTORY) 
                if f.endswith(".md") and f.startswith("candidate_")]
    
    total_files = len(md_files)
    print(f"\nFound {total_files} candidate files to process")
    print("-" * 60)

    for i, filename in enumerate(md_files, 1):
        filepath = os.path.join(INPUT_DIRECTORY, filename)
        
        try:
            candidate_data = process_file(filepath, filename, verbose=verbose)
            all_candidates.append(candidate_data)
            
            # Track missing images
            if not candidate_data.get('candidate_image'):
                missing_images.append(filename)
                print(f"[{i}/{total_files}] ⚠ {filename} -> {candidate_data['name']} (NO IMAGE)")
            else:
                print(f"[{i}/{total_files}] ✓ {filename} -> {candidate_data['name']}")
            
        except ValueError as ve:
            # Known errors (page not found, empty file, etc.)
            error_msg = str(ve)
            skipped_files.append({
                'filename': filename,
                'reason': error_msg
            })
            print(f"[{i}/{total_files}] ✗ {filename} -> Skipped: {error_msg}")
            
        except Exception as e:
            # Unexpected errors
            error_msg = f"{type(e).__name__}: {str(e)}"
            error_details.append({
                'filename': filename,
                'error': error_msg
            })
            print(f"[{i}/{total_files}] ✗ {filename} -> Error: {error_msg}")

    # Save successful candidates to JSON
    print("\n" + "=" * 60)
    print("Saving results...")
    print("-" * 60)
    
    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(all_candidates, f, indent=4, ensure_ascii=False)
    print(f"✓ Saved {len(all_candidates)} candidates to: {OUTPUT_FILE}")

    # Save skipped files log
    if skipped_files:
        with open(SKIPPED_LOG_FILE, 'w', encoding='utf-8') as f:
            f.write("=" * 60 + "\n")
            f.write("SKIPPED FILES LOG\n")
            f.write("=" * 60 + "\n\n")
            for item in skipped_files:
                f.write(f"File: {item['filename']}\n")
                f.write(f"Reason: {item['reason']}\n")
                f.write("-" * 60 + "\n")
        print(f"✓ Saved {len(skipped_files)} skipped files to: {SKIPPED_LOG_FILE}")

    # Save error details log
    if error_details:
        with open(ERROR_LOG_FILE, 'w', encoding='utf-8') as f:
            f.write("=" * 60 + "\n")
            f.write("ERROR LOG\n")
            f.write("=" * 60 + "\n\n")
            for item in error_details:
                f.write(f"File: {item['filename']}\n")
                f.write(f"Error: {item['error']}\n")
                f.write("-" * 60 + "\n")
        print(f"✓ Saved {len(error_details)} error details to: {ERROR_LOG_FILE}")
    
    # Save missing images log
    if missing_images:
        missing_log = 'missing_images.log'
        with open(missing_log, 'w', encoding='utf-8') as f:
            f.write("=" * 60 + "\n")
            f.write("FILES WITH MISSING IMAGES\n")
            f.write("=" * 60 + "\n\n")
            for filename in missing_images:
                f.write(f"{filename}\n")
        print(f"⚠ Saved {len(missing_images)} files with missing images to: {missing_log}")

    # Summary
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"Total files processed: {total_files}")
    print(f"Successfully parsed: {len(all_candidates)}")
    print(f"  - With images: {len(all_candidates) - len(missing_images)}")
    print(f"  - Without images: {len(missing_images)}")
    print(f"Skipped (page not found, etc.): {len(skipped_files)}")
    print(f"Errors (unexpected): {len(error_details)}")
    print("=" * 60)
    
    if missing_images:
        print(f"\n⚠ Warning: {len(missing_images)} candidates are missing images")
        print("  Check 'missing_images.log' for details")
        if verbose:
            print("  Tip: Run with --verbose to see image extraction details")

if __name__ == "__main__":
    main()