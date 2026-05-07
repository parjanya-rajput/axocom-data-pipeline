import requests
import ddddocr
import base64
import time
import json
import csv
import os
import random
import logging
import argparse
from typing import Optional
from Crypto.Cipher import AES, PKCS1_OAEP
from Crypto.PublicKey import RSA
from Crypto.Hash import SHA256

#python final_ddd_updated.py --input-csv voters_raipur.csv --start-row 1 --end-row 100

# Silence ddddocr
os.environ['COMMON_SAFE_ASCII'] = '1'
logging.getLogger('ddddocr').setLevel(logging.ERROR)
ocr = ddddocr.DdddOcr(show_ad=False)

# --- LOGGING SETUP ---
# Separate logger for OCR / 429 / network / unexpected processing issues
processing_logger = logging.getLogger("ProcessingLogger")
processing_logger.setLevel(logging.INFO)
processing_logger.propagate = False

processing_file_handler = logging.FileHandler("processing_errors.log", encoding='utf-8')
processing_file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
processing_logger.addHandler(processing_file_handler)

# --- CONFIGURATION ---
INPUT_CSV = r"P:\Data Collection\voters_raipur.csv"  # Replace with your actual input CSV filename
START_ROW = 1  # Starting row in CSV (1-indexed, excluding header)
END_ROW = None  # Ending row in CSV (inclusive). None = process until last row
FAILED_CSV = "failed_epics.csv"

URL_HOME = "https://electoralsearch.eci.gov.in/"
URL_CAPTCHA = "https://gateway-voters.eci.gov.in/api/v1/captcha-service/generateCaptcha"
URL_DETAILS = "https://gateway-voters.eci.gov.in/api/v1/elastic/search-by-epic-from-national-display-v1"

HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-GB,en;q=0.6",
    "Content-Type": "application/json",
    "Origin": "https://electoralsearch.eci.gov.in",
    "Referer": "https://electoralsearch.eci.gov.in/",
    "applicationname": "ELECTORAL-SEARCH",
    "appname": "ELECTORAL-SEARCH",
    "channelidobo": "ELECTORAL-SEARCH",
    "User-Agent": "Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Mobile Safari/537.36",
    "sec-ch-ua": '"Chromium";v="146", "Not-A.Brand";v="24", "Brave";v="146"',
    "sec-ch-ua-mobile": "?1",
    "sec-ch-ua-platform": '"Android"'
}

UA_LIST = [
    "Mozilla/5.0 (Linux; Android 10; Pixel 4) AppleWebKit/537.36 Chrome/125.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 14_0) AppleWebKit/605.1.15 Safari/604.1",
    "Mozilla/5.0 (Windows NT 10.0; Win64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
]

# The public key extracted from the JS file
AO_PUBLIC_KEY = "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEArb7++BxL/YN8OIln+6FL9Gnw5DNmQ/VFZXss+J+TuQyJc891JbqbijxYQNEin2c2u+CnpXpoGQ/1gUSzDMJeNS3sNSlIUykp2dt7xIm/cmV4sZ/c769vCxVRosMfRaZJnBAah+m1X26lEhnOo0wpAB9Txr8RIyBe6h7PiQWykeJeh6UacOBBX28kgkq7+vJhW8HgB38lt32XRocznRYwS9LqR7ZweFmQhTr1+EGrqiEKCOCxMYgHR2SQckb96hZ9kWzfzeun4bUO5oXKJciLkiS1IgKieADEvYLgu129ZIpn1H+8H+8ikNNVETqEDDMtqcQcQmWppJvcWHaXAs+f8QIDAQAB"


def encrypt_payload(plain_payload: dict) -> dict:
    """Encrypts the payload using AES-256-GCM and RSA-OAEP (SHA256) exactly like the browser."""
    # 1. Generate 32-byte AES Key and 12-byte IV
    aes_key = os.urandom(32)
    iv = os.urandom(12)

    # 2. Encrypt Payload using AES-GCM
    cipher_aes = AES.new(aes_key, AES.MODE_GCM, nonce=iv)
    # Convert dict to string without spaces to match JS exactly
    payload_bytes = json.dumps(plain_payload, separators=(',', ':')).encode('utf-8')

    # encrypt_and_digest returns the ciphertext AND the authentication tag
    ciphertext, tag = cipher_aes.encrypt_and_digest(payload_bytes)

    # f = p + N (ciphertext + tag)
    encrypted_payload_bytes = ciphertext + tag
    encrypted_payload_b64 = base64.b64encode(encrypted_payload_bytes).decode('utf-8')

    # 3. Encrypt the AES Key using RSA
    public_key_der = base64.b64decode(AO_PUBLIC_KEY)
    rsa_key = RSA.import_key(public_key_der)
    cipher_rsa = PKCS1_OAEP.new(rsa_key, hashAlgo=SHA256.new())

    encrypted_key_bytes = cipher_rsa.encrypt(aes_key)
    encrypted_key_b64 = base64.b64encode(encrypted_key_bytes).decode('utf-8')

    # 4. Return the structured dictionary expected by the server
    return {
        "encryptedPayload": encrypted_payload_b64,
        "encryptedKey": encrypted_key_b64,
        "iv": base64.b64encode(iv).decode('utf-8')
    }


def save_to_csv(data: dict, filename="voter_data.csv"):
    """Saves the extracted flat JSON response to a CSV file."""
    file_exists = os.path.isfile(filename)

    with open(filename, mode='a', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=data.keys())
        if not file_exists:
            writer.writeheader()
        writer.writerow(data)


def log_failed_epic(epNo: str, reason: str):
    """Logs EPIC numbers that look incorrect (record not found) to a CSV."""
    file_exists = os.path.isfile(FAILED_CSV)
    with open(FAILED_CSV, mode='a', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["epic_number", "failure_reason"])
        writer.writerow([epNo, reason])


def log_processing_issue(epNo: str, reason: str):
    """Logs OCR / 429 / network / unexpected issues to a separate file."""
    processing_logger.warning(f"EPIC {epNo} - {reason}")


def new_session():
    """Create a new session and load homepage for cookies."""
    s = requests.Session()

    # this GET is absolutely required or the POST will get 429
    s.get(URL_HOME, headers=HEADERS, timeout=10)
    return s


def is_english_alnum(s):
    return all(c.isascii() and c.isalnum() for c in s)


def extract_voter_data(epNo: str, state_code: str, max_retries: int = 5):
    session = new_session()

    attempt = 0
    while attempt < max_retries:
        try:
            # Step 1: Request Captcha
            resp = session.get(URL_CAPTCHA, headers=HEADERS, timeout=10)
            if resp.status_code != 200:
                print(f"Attempt {attempt}: Captcha fetch failed ({resp.status_code})")
                processing_logger.warning(f"EPIC {epNo} - Attempt {attempt}: Captcha fetch failed ({resp.status_code})")
                time.sleep(1)
                continue

            captcha_data = resp.json()
            ocr_attempts = 0
            captcha_text = ""
            while ocr_attempts < 5:
                try:
                    text = ocr.classification(base64.b64decode(captcha_data["captcha"]))
                    captcha_text = text
                    # Retry ONLY if contains non-English characters
                    if text and is_english_alnum(text) and len(text) == 6:
                        break
                except Exception as e:
                    processing_logger.error(f"EPIC {epNo} - OCR classification error: {e}")
                    pass
                ocr_attempts += 1
            if not (captcha_text and is_english_alnum(captcha_text) and len(captcha_text) == 6):
                # ocr failed after 10 attempts, get a new captcha and retry
                print(f"Attempt {attempt}: OCR failed to read a valid captcha after 5 tries. Retrying fresh captcha...")
                processing_logger.warning(f"EPIC {epNo} - Attempt {attempt}: OCR failed valid constraints.")
                continue

            # Step 2: Build and Encrypt the payload
            plain_payload = {
                "captchaData": captcha_text,
                "captchaId": captcha_data["id"],
                "epicNumber": epNo,
                "isPortal": "true",
                "securityKey": "na",
                "stateCd": state_code
            }

            secure_payload = encrypt_payload(plain_payload)

            # Step 3: Fetch Details from the -v1 endpoint
            headers = {
                **HEADERS,
                "User-Agent": random.choice(UA_LIST)  # Rotate User-Agent for each attempt
            }
            details_resp = session.post(URL_DETAILS, json=secure_payload, headers=headers, timeout=15)

            if details_resp.status_code == 200:
                results = details_resp.json()
                if results and len(results) > 0:
                    voter_info = results[0].get("content", {})
                    print(f"✅ Success: Extracted data for {voter_info.get('fullName')}!")
                    save_to_csv(voter_info)
                    return True, "Success"
                else:
                    print(f"❌ Record not found for {epNo} in {state_code}.")
                    return False, "Record not found"
            elif details_resp.status_code == 400:
                print(f"Attempt {attempt}: Incorrect Captcha, retrying...")
                processing_logger.warning(f"EPIC {epNo} - Attempt {attempt}: Incorrect Captcha (400 Bad Request)")
            elif details_resp.status_code == 429:
                print(f"Attempt {attempt}: API Error 429 (Rate Limited)")
                processing_logger.warning(f"EPIC {epNo} - Attempt {attempt}: API Error 429 (Rate Limited)")
                session = new_session()  # Start a new session to bypass rate limit
                time.sleep(2)  # Wait a bit before retrying
                continue  # Retry immediately with new session  # Wait before retrying
            else:
                print(f"Attempt {attempt}: API Error {details_resp.status_code}")
                processing_logger.error(f"EPIC {epNo} - Attempt {attempt}: API Error {details_resp.status_code}")
            attempt = attempt + 1
        except Exception as e:
            print(f"Attempt {attempt} Error: {e}")
            processing_logger.error(f"EPIC {epNo} - Attempt {attempt} Exception: {e}")

    print(f"❌ Failed to process {epNo} after {max_retries} attempts.")
    return False, "Max retries exceeded"


def load_epics_from_csv(input_csv: str, start_row: int = 1, end_row: Optional[int] = None):
    """Load EPIC numbers from the epic_number column, using 1-indexed CSV data rows."""
    epics_to_process = []

    with open(input_csv, mode='r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for i, row in enumerate(reader, start=1):
            if i < start_row:
                continue
            if end_row is not None and i > end_row:
                break
            epic = row.get("epic_number", "").strip()
            if epic:
                epics_to_process.append(epic)

    return epics_to_process


def parse_args():
    parser = argparse.ArgumentParser(description="Process EPIC numbers from a CSV file.")
    parser.add_argument("--input-csv", default=INPUT_CSV, help="Input CSV containing epic_number column")
    parser.add_argument("--start-row", type=int, default=START_ROW, help="Start row in CSV data (1-indexed, excluding header)")
    parser.add_argument("--end-row", type=int, default=END_ROW, help="End row in CSV data (inclusive). Use omitted/default to process till end")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()

    try:
        epics_to_process = load_epics_from_csv(args.input_csv, args.start_row, args.end_row)
    except FileNotFoundError:
        print(f"Error: {args.input_csv} not found! Please ensure the file exists in the directory.")
        raise SystemExit(1)

    print(f"Loaded {len(epics_to_process)} EPICs from row {args.start_row} to {args.end_row if args.end_row is not None else 'END'}.")

    for epic in epics_to_process:
        print(f"\n--- Processing EPIC: {epic} ---")
        # All states hardcoded to 'S28' per request
        success, reason = extract_voter_data(epic, "S28")

        if not success:
            if reason == "Record not found":
                log_failed_epic(epic, "Incorrect epic number")
            else:
                log_processing_issue(epic, reason)
