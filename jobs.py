import time
import pandas as pd
import os
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import (StaleElementReferenceException, NoSuchElementException)
from webdriver_manager.chrome import ChromeDriverManager
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

MAIN_URL = "https://www.paraform.com/lists/cmg0t5f83013ql40crp6iyi7l"
HEADLESS = False
OUTPUT_FILENAME = "paraform_jobs_parallel.csv"
MAX_WORKERS = 3  # Number of parallel threads

# Thread-safe data storage
scraped_data_lock = threading.Lock()
scraped_jobs = []

def setup_driver(headless=False):
    options = Options()
    if headless:
        options.add_argument("--headless=new")
    options.add_argument("--start-maximized")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option('useAutomationExtension', False)
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--no-sandbox")
    return webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)

def setup_driver_for_thread(thread_id):
    """Setup driver with unique profile for each thread"""
    options = Options()
    if HEADLESS:
        options.add_argument("--headless=new")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option('useAutomationExtension', False)
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--no-sandbox")
    options.add_argument(f"--user-data-dir=./chrome_profile_{thread_id}")
    return webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)

def wait_for_react_content(driver, timeout=30):
    """Wait for React content to load"""
    try:
        WebDriverWait(driver, timeout).until(
            EC.invisibility_of_element_located((By.CSS_SELECTOR, "div[data-sentry-component='Loader']"))
        )
    except:
        pass
    time.sleep(2)

def extract_basic_job_data(card_text, card_html=""):
    """Extract basic job data from card text (thread-safe)"""
    try:
        if not card_text or len(card_text.strip()) < 10:
            return None
            
        lines = [line.strip() for line in card_text.split('\n') if line.strip()]
        
        if len(lines) < 2:
            return None

        company = lines[0] if len(lines) > 0 else "Unknown"
        role = lines[1] if len(lines) > 1 else "Unknown"
        
        # Salary extraction
        salary = "Not specified"
        salary_match = re.search(r'\$([0-9,]+)\s*-\s*\$([0-9,]+)', card_text)
        if salary_match:
            salary = f"${salary_match.group(1)}-${salary_match.group(2)}"
        
        # Location and work type
        location = "Not specified"
        work_type = "Not specified"
        
        for line in lines:
            line_lower = line.lower()
            if any(word in line_lower for word in ['remote', 'hybrid', 'onsite']):
                work_type = line
            elif any(word in line_lower for word in ['san francisco', 'new york', 'london', 'berlin', 'toronto']):
                location = line
        
        title = f"{company} - {role}"
        
        return {
            "company": company,
            "role": role,
            "title": title,
            "salary": salary,
            "location": location,
            "work_type": work_type,
            "full_text": card_text,
            "scraped_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        
    except Exception as e:
        print(f"❌ Error in basic extraction: {e}")
        return None

def scrape_job_card(args):
    """Scrape a single job card (runs in parallel)"""
    card_index, card_info, thread_id = args
    driver = None
    
    try:
        print(f"🧵 Thread-{thread_id} processing card {card_index + 1}")
        
        # Setup driver for this thread
        driver = setup_driver_for_thread(thread_id)
        driver.get(MAIN_URL)
        wait_for_react_content(driver, 40)
        
        # Get fresh cards
        cards = driver.find_elements(By.CSS_SELECTOR, "div.flex.flex-col.sm\\:flex-row")
        if card_index >= len(cards):
            return None
            
        card = cards[card_index]
        
        # Extract basic data first
        basic_data = extract_basic_job_data(card.text)
        if not basic_data:
            return None
        
        # Try to click for detailed data
        job_link = "No link obtained"
        detailed_description = ""
        
        try:
            # Scroll and click
            driver.execute_script("arguments[0].scrollIntoView({behavior: 'smooth', block: 'center'});", card)
            time.sleep(1)
            driver.execute_script("arguments[0].click();", card)
            time.sleep(3)
            
            # Check if navigation successful
            current_url = driver.current_url
            if '/role/' in current_url:
                job_link = current_url
                
                # Extract detailed info
                try:
                    full_text = driver.find_element(By.TAG_NAME, "body").text.strip()
                    detailed_description = full_text[:3000]  # Limit size
                except:
                    detailed_description = "No details extracted"
                
                # Go back
                driver.back()
                time.sleep(2)
                wait_for_react_content(driver, 20)
                
        except Exception as e:
            print(f"⚠️ Thread-{thread_id} click failed for card {card_index + 1}: {e}")
        
        # Combine all data
        job_data = {
            **basic_data,
            "job_link": job_link,
            "detailed_description": detailed_description,
            "job_index": card_index + 1,
            "thread_id": thread_id
        }
        
        # Thread-safe data storage
        with scraped_data_lock:
            scraped_jobs.append(job_data)
        
        print(f"✅ Thread-{thread_id} completed card {card_index + 1}")
        return job_data
        
    except Exception as e:
        print(f"❌ Thread-{thread_id} error with card {card_index + 1}: {e}")
        return None
    finally:
        if driver:
            driver.quit()

def save_progress_periodic():
    """Periodic saving in background thread"""
    global scraped_jobs
    while True:
        time.sleep(30)  # Save every 30 seconds
        with scraped_data_lock:
            if scraped_jobs:
                try:
                    df = pd.DataFrame(scraped_jobs)
                    temp_file = f"temp_{OUTPUT_FILENAME}"
                    df.to_csv(temp_file, index=False, encoding='utf-8')
                    
                    if os.path.exists(OUTPUT_FILENAME):
                        os.replace(temp_file, OUTPUT_FILENAME)
                    else:
                        os.rename(temp_file, OUTPUT_FILENAME)
                    
                    print(f"💾 Auto-saved {len(scraped_jobs)} jobs")
                except Exception as e:
                    print(f"⚠️ Auto-save failed: {e}")

def main_parallel():
    """Main function with parallel processing"""
    print("🚀 PARALLEL PARAFORM SCRAPER - 700 CARDS")
    print("=" * 60)
    print(f"🧵 Using {MAX_WORKERS} parallel workers")
    
    # Start background save thread
    save_thread = threading.Thread(target=save_progress_periodic, daemon=True)
    save_thread.start()
    
    # First, get total number of cards with a master driver
    master_driver = setup_driver(HEADLESS)
    try:
        print("🌐 Loading page to count cards...")
        master_driver.get(MAIN_URL)
        wait_for_react_content(master_driver, 40)
        
        cards = master_driver.find_elements(By.CSS_SELECTOR, "div.flex.flex-col.sm\\:flex-row")
        total_jobs = len(cards)
        print(f"✅ Found {total_jobs} job cards")
        
        if total_jobs == 0:
            print("❌ No cards found")
            return
            
        # Load existing data to avoid re-scraping
        existing_data, processed_count = load_existing_data()
        if existing_data:
            with scraped_data_lock:
                scraped_jobs.extend(existing_data)
            print(f"📁 Resuming from {processed_count} previously processed jobs")
        
        # Create list of jobs to process
        jobs_to_process = []
        for i in range(total_jobs):
            # Skip if already processed
            if any(job.get('job_index') == i + 1 for job in scraped_jobs):
                continue
            jobs_to_process.append((i, f"card_{i}", i % MAX_WORKERS))
        
        print(f"🔄 Processing {len(jobs_to_process)} new jobs in parallel...")
        
        # Process in parallel
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            # Submit all jobs
            future_to_job = {
                executor.submit(scrape_job_card, (job[0], job[1], job[2])): job 
                for job in jobs_to_process
            }
            
            # Process completed jobs
            completed = 0
            for future in as_completed(future_to_job):
                job_info = future_to_job[future]
                try:
                    result = future.result()
                    completed += 1
                    if completed % 10 == 0:
                        print(f"📊 Progress: {completed}/{len(jobs_to_process)} jobs completed")
                except Exception as e:
                    print(f"❌ Job failed: {e}")
        
    finally:
        master_driver.quit()
    
    # Final save
    with scraped_data_lock:
        if scraped_jobs:
            df = pd.DataFrame(scraped_jobs)
            df.to_csv(OUTPUT_FILENAME, index=False, encoding='utf-8')
            print(f"\n🎉 PARALLEL PROCESSING COMPLETED!")
            print(f"📊 Total jobs saved: {len(scraped_jobs)}")
            
            # Statistics
            with_links = sum(1 for job in scraped_jobs if job.get('job_link') != 'No link obtained')
            print(f"🔗 Jobs with links: {with_links}/{len(scraped_jobs)}")
            
            # Remove duplicate indices
            unique_jobs = []
            seen_indices = set()
            for job in scraped_jobs:
                if job['job_index'] not in seen_indices:
                    unique_jobs.append(job)
                    seen_indices.add(job['job_index'])
            
            if len(unique_jobs) != len(scraped_jobs):
                print(f"🔄 Removed {len(scraped_jobs) - len(unique_jobs)} duplicates")
                df_unique = pd.DataFrame(unique_jobs)
                df_unique.to_csv(OUTPUT_FILENAME, index=False, encoding='utf-8')

def load_existing_data(filename=OUTPUT_FILENAME):
    """Load existing data"""
    try:
        if os.path.exists(filename):
            existing_df = pd.read_csv(filename)
            processed_count = len(existing_df)
            return existing_df.to_dict('records'), processed_count
        return [], 0
    except:
        return [], 0

if __name__ == "__main__":
    main_parallel()