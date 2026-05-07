import os
import re
import json
import datetime

# Configuration: Directory containing the .md files
INPUT_DIRECTORY = r"P:\Data Collection\2017\Uttarakhand\Candidates_MD"
OUTPUT_FILE = 'candidates_parsed.json'

def clean_cell_value(text):
    """
    Cleans a table cell value by removing markdown formatting,
    handling <br> tags, and standardizing spaces.
    """
    if not text:
        return ""
    # Replace <br> tags with space
    text = text.replace('<br>', ' ').replace('<br/>', ' ')
    # Remove bolding **
    text = text.replace('**', '')
    # Remove links [text](url) -> text
    text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', text)
    # Remove "0*(Value Not Given)" artifacts
    text = text.replace('0*(Value Not Given)', '')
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
        content_check = line.replace('|', '').replace('-', '').strip()
        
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

def process_file(filepath, filename):
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()

    # --- 1. Basic Extraction (Regex) ---
    file_id_match = re.search(r'candidate_(\d+)\.md', filename)
    candidate_id = int(file_id_match.group(1)) if file_id_match else 0

    # FIX: Name Extraction (Anchored to profile image)
    name_match = re.search(r'!\[profile image\].*?\n\s*##\s+(.*?)(?:\s+\(Winner\)|\n|$)', content, re.DOTALL)
    name = name_match.group(1).strip() if name_match else ""

    img_match = re.search(r'!\[profile image\]\((.*?)\)', content)
    candidate_image = img_match.group(1) if img_match else ""

    const_match = re.search(r'#####\s+(.*?)\s+\(', content)
    assembly_constituency = const_match.group(1).strip() if const_match else ""

    party_match = re.search(r'\*\*Party:\*\*\s*(.*)', content)
    party = party_match.group(1).strip() if party_match else ""

    relation_match = re.search(r'\*\*S/o.*?W/o:\*\*\s*(.*)', content)
    relation_name = relation_match.group(1).strip() if relation_match else ""

    age_match = re.search(r'\*\*Age:\*\*\s*(\d+)', content)
    age = int(age_match.group(1)) if age_match else 0

    voter_match = re.search(r'\*\*Name Enrolled as Voter in:\*\*\s*(.*)', content)
    name_enrolled_as_voter_in = voter_match.group(1).strip() if voter_match else ""

    self_prof_match = re.search(r'\*\*Self Profession:\*\*\s*(.*)', content)
    self_profession = self_prof_match.group(1).strip() if self_prof_match else ""

    spouse_prof_match = re.search(r'\*\*Spouse Profession:\*\*\s*(.*)', content)
    spouse_profession = spouse_prof_match.group(1).strip() if spouse_prof_match else ""

    cases_match = re.search(r'Cases\s*(\d+)', content)
    if cases_match:
        criminal_cases = int(cases_match.group(1))
    elif "No criminal cases" in content:
        criminal_cases = 0
    else:
        criminal_cases = 0

    assets_match = re.search(r'Assets:.*?Rs\s*([\d,]+)', content, re.DOTALL)
    assets_val = assets_match.group(1) if assets_match else "0"

    liabilities_match = re.search(r'Liabilities:.*?Rs\s*([\d,]+)', content, re.DOTALL)
    liabilities_val = liabilities_match.group(1) if liabilities_match else "0"

    education_section = extract_section_text(content, r'### Educational Details')
    cat_match = re.search(r'Category:\s*(.*)', education_section)
    education_category = cat_match.group(1).strip() if cat_match else ""
    
    edu_lines = [line for line in education_section.split('\n') if line.strip()]
    university_name = ""
    for i, line in enumerate(edu_lines):
        if "Category:" in line and i + 1 < len(edu_lines):
            university_name = edu_lines[i+1].strip()
            break

    # --- 2. Table Extraction Helper ---
    def get_table_data(header_regex):
        section_text = extract_section_text(content, header_regex)
        table_start = section_text.find('|')
        if table_start != -1:
            return parse_markdown_table(section_text[table_start:])
        return []

    # --- 3. Special Logic for Criminal Cases (Bullets + Tables) ---
    def get_criminal_cases_data():
        combined_data = []
        
        # Part A: Brief Details (Bullet Points)
        # Look for the main section "Details of Criminal Cases"
        details_text = extract_section_text(content, r'### Details of Criminal Cases')
        # Find lines starting with - or *
        bullets = re.findall(r'^[\-\*]\s+(.*)', details_text, re.MULTILINE)
        for bullet in bullets:
            # Clean up the bullet text (remove **2**)
            clean_bullet = clean_cell_value(bullet)
            if clean_bullet:
                combined_data.append({"description": clean_bullet, "type": "brief_detail"})

        # Part B: "Cases where Pending" Table
        # Sometimes this is a sibling header "### Cases where Pending"
        pending_table = get_table_data(r'### Cases where Pending')
        if pending_table:
            for row in pending_table:
                row["type"] = "pending_case"
                combined_data.append(row)
                
        # Part C: "Cases where Convicted" Table
        # Sometimes this is a sibling header "### Cases where Convicted"
        convicted_table = get_table_data(r'### Cases where Convicted')
        if convicted_table:
            for row in convicted_table:
                row["type"] = "convicted_case"
                combined_data.append(row)
                
        return combined_data

    # --- 4. Detailed Data Extraction ---
    pan_itr = get_table_data(r'### Details of PAN and status of Income Tax return')
    
    # Updated Criminal Cases Logic
    details_of_criminal_cases = get_criminal_cases_data()
    
    details_of_movable_assets = get_table_data(r'### Details of Movable Assets')
    details_of_immovable_assets = get_table_data(r'### Details of Immovable Assets')
    details_of_liabilities = get_table_data(r'### Details of Liabilities')
    contracts = get_table_data(r'### Contracts with appropriate Govt.*')

    # --- 5. Source of Income Formatting ---
    source_income_raw = get_table_data(r'### Sources Of Income \(Details\)')
    source_of_income = []
    
    for row in source_income_raw:
        values = list(row.values())
        if len(values) >= 2:
            relation = values[0]
            income_source = values[1]
            if relation and income_source and income_source.upper() != "NA":
                 source_of_income.append(f"{relation}: {income_source}")
        elif len(values) == 1:
             if values[0] and values[0].upper() != "NA":
                 source_of_income.append(values[0])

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
    all_candidates = []
    
    if not os.path.exists(INPUT_DIRECTORY):
        print(f"Error: Directory '{INPUT_DIRECTORY}' not found.")
        return

    for filename in os.listdir(INPUT_DIRECTORY):
        if filename.endswith(".md") and filename.startswith("candidate_"):
            filepath = os.path.join(INPUT_DIRECTORY, filename)
            try:
                candidate_data = process_file(filepath, filename)
                all_candidates.append(candidate_data)
                print(f"Processed: {filename}")
            except Exception as e:
                print(f"Error processing {filename}: {e}")

    with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(all_candidates, f, indent=4, ensure_ascii=False)
    
    print(f"\nSuccessfully parsed {len(all_candidates)} candidates into {OUTPUT_FILE}")

if __name__ == "__main__":
    main()