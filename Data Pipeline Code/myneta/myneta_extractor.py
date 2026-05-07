import os
import time
import requests

FIRECRAWL_URL = "https://api.firecrawl.dev/v2/scrape" 
TOKEN = "fc-4bd4770603a04fce825c9b425237bf5e"
# =========================
# SETTINGS
# =========================
SAVE_DIR = r"P:\Data Collection\2017\Uttarakhand\Candidates_MD"   # <-- change this
FAILED_LOG_FILE = os.path.join(SAVE_DIR, "failed_candidate_ids.txt")

START_ID = 739
END_ID = 739
SLEEP_SECONDS = 5  

# create folder if not exists
os.makedirs(SAVE_DIR, exist_ok=True)

headers = {
    "Authorization": f"Bearer {TOKEN}",
    "Content-Type": "application/json"
}

def log_failed(cid: int, reason: str):
    """Append failed candidate IDs + reason to failed log file."""
    with open(FAILED_LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"{cid}\t{reason}\n")

for cid in range(START_ID, END_ID + 1):
    candidate_url = f"https://www.myneta.info/uttarakhand2017/candidate.php?candidate_id={cid}"
    payload = {
        "url": candidate_url,
        "onlyMainContent": False,
        "maxAge": 172800000,
        "parsers": ["pdf"],
        "formats": ["markdown"]
    }

    try:
        response = requests.post(FIRECRAWL_URL, json=payload, headers=headers, timeout=60)
        response.raise_for_status()
        data = response.json()

        markdown_text = None

        # Safe extraction (Firecrawl schemas can vary)
        if isinstance(data, dict):
            if "data" in data and isinstance(data["data"], dict):
                markdown_text = data["data"].get("markdown")
            if markdown_text is None:
                markdown_text = data.get("markdown")

        if not markdown_text:
            reason = "No markdown returned"
            print(f"[{cid}] ❌ {reason}")
            log_failed(cid, reason)
            continue

        filename = f"candidate_{cid}.md"
        filepath = os.path.join(SAVE_DIR, filename)

        with open(filepath, "w", encoding="utf-8") as f:
            f.write(markdown_text)

        print(f"[{cid}] ✅ Saved: {filepath}")
        time.sleep(SLEEP_SECONDS)

    except requests.exceptions.HTTPError as e:
        status = response.status_code if response is not None else "NA"
        reason = f"HTTPError status={status} msg={str(e)}"
        print(f"[{cid}] ❌ {reason}")
        log_failed(cid, reason)

    except requests.exceptions.Timeout:
        reason = "Timeout"
        print(f"[{cid}] ❌ {reason}")
        log_failed(cid, reason)

    except Exception as e:
        reason = f"Exception msg={str(e)}"
        print(f"[{cid}] ❌ {reason}")
        log_failed(cid, reason)

print("\n✅ Done.")
print(f"📌 Failed IDs logged in: {FAILED_LOG_FILE}")
