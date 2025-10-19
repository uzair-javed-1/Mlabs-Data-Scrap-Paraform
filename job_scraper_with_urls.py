import time
import pandas as pd
import os
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import (ElementClickInterceptedException, 
                                      TimeoutException, StaleElementReferenceException,
                                      NoSuchElementException)
from webdriver_manager.chrome import ChromeDriverManager
import re

MAIN_URL = "https://www.paraform.com/lists/cmg0t5f83013ql40crp6iyi7l"
HEADLESS = False
OUTPUT_FILENAME = "paraform_jobs_final.csv"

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

def wait_for_react_content(driver, timeout=30):
    """Wait for React content to load completely"""
    print("⏳ Waiting for page to load...")
    
    try:
        WebDriverWait(driver, timeout).until(
            EC.invisibility_of_element_located((By.CSS_SELECTOR, "div[data-sentry-component='Loader']"))
        )
        print("✅ Page loaded")
    except TimeoutException:
        print("⚠️ Page load timeout, continuing...")
    
    # Wait for job cards specifically
    try:
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "div.flex.flex-col.sm\\:flex-row"))
        )
        print("✅ Job cards ready")
    except TimeoutException:
        print("⚠️ Job cards not found")
    
    time.sleep(2)

def get_fresh_job_cards(driver):
    """Get fresh job cards with retry logic"""
    for attempt in range(3):
        try:
            cards = driver.find_elements(By.CSS_SELECTOR, "div.flex.flex-col.sm\\:flex-row")
            if cards:
                return cards
            time.sleep(2)
        except Exception as e:
            print(f"⚠️ Error getting cards (attempt {attempt + 1}): {e}")
            time.sleep(2)
    return []

def extract_job_data_from_card(card):
    """Extract job data directly from the card"""
    try:
        full_text = card.text.strip()
        if not full_text:
            return None
            
        lines = [line.strip() for line in full_text.split('\n') if line.strip()]
        
        if len(lines) < 2:
            return None

        # Basic info extraction
        company = lines[0] if len(lines) > 0 else "Unknown"
        role = lines[1] if len(lines) > 1 else "Unknown"
        
        # Salary extraction
        salary = "Not specified"
        salary_match = re.search(r'\$([0-9,]+)\s*-\s*\$([0-9,]+)', full_text)
        if salary_match:
            salary = f"${salary_match.group(1)}-${salary_match.group(2)}"
        
        # Location and work type
        location = "Not specified"
        work_type = "Not specified"
        industry = "Not specified"
        
        for line in lines:
            line_lower = line.lower()
            if any(word in line_lower for word in ['remote', 'hybrid', 'onsite']):
                work_type = line
            elif any(word in line_lower for word in ['san francisco', 'new york', 'london', 'berlin', 'toronto']):
                location = line
            elif 'industry:' in line_lower:
                industry = line.replace('Industry:', '').replace('industry:', '').strip()
        
        title = f"{company} - {role}"
        
        return {
            "company": company,
            "role": role,
            "title": title,
            "salary": salary,
            "location": location,
            "work_type": work_type,
            "industry": industry,
            "job_link": "Will be updated after click",  # Placeholder
            "full_text": full_text,
            "scraped_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        
    except Exception as e:
        print(f"❌ Error extracting card data: {e}")
        return None

def safe_click_job_card(driver, card_index):
    """Safely click job card by index to avoid stale elements"""
    for attempt in range(3):
        try:
            # Get fresh cards each time
            cards = get_fresh_job_cards(driver)
            if not cards or card_index >= len(cards):
                return "no_cards", None
                
            card = cards[card_index]
            
            # Scroll to card
            driver.execute_script("arguments[0].scrollIntoView({behavior: 'smooth', block: 'center'});", card)
            time.sleep(1)
            
            # Get card position for backup click method
            card_location = card.location
            card_size = card.size
            
            # Try JavaScript click
            driver.execute_script("arguments[0].click();", card)
            time.sleep(3)
            
            # Check if URL changed to a job page
            current_url = driver.current_url
            if '/role/' in current_url and 'paraform.com' in current_url:
                print("✅ Successfully navigated to job page")
                return "success", current_url
            else:
                # Try coordinate-based click as backup
                print("⚠️ Trying coordinate click...")
                action = webdriver.ActionChains(driver)
                action.move_to_element_with_offset(card, card_size['width']//2, card_size['height']//2).click().perform()
                time.sleep(3)
                
                current_url = driver.current_url
                if '/role/' in current_url:
                    return "success", current_url
                    
        except StaleElementReferenceException:
            print(f"⚠️ Stale element (attempt {attempt + 1}), refreshing...")
            time.sleep(2)
            continue
        except Exception as e:
            print(f"⚠️ Click error (attempt {attempt + 1}): {e}")
            time.sleep(2)
            continue
    
    return "failed", None

def extract_job_details(driver):
    """Extract detailed information from job page"""
    try:
        print("📖 Extracting job details...")
        time.sleep(3)
        
        # Get all page text as fallback
        full_text = driver.find_element(By.TAG_NAME, "body").text.strip()
        
        # Try to find specific sections
        description = ""
        selectors = [
            "[class*='description']",
            "[class*='content']",
            "[class*='details']",
            "section",
            "article",
            "main"
        ]
        
        for selector in selectors:
            try:
                elements = driver.find_elements(By.CSS_SELECTOR, selector)
                for elem in elements:
                    text = elem.text.strip()
                    if len(text) > 200:
                        description = text
                        break
                if description:
                    break
            except:
                continue
        
        # Use first 1000 chars of page text if no description found
        if not description and full_text:
            description = full_text[:2000] + "..." if len(full_text) > 2000 else full_text
        
        return {
            "detailed_description": description,
            "full_page_text": full_text[:5000] if len(full_text) > 5000 else full_text
        }
        
    except Exception as e:
        print(f"❌ Error extracting details: {e}")
        return {"detailed_description": "Error extracting details", "full_page_text": ""}

def save_progress_safe(data, filename=OUTPUT_FILENAME):
    """Save progress with proper file handling"""
    try:
        if not data:
            return False
            
        # Create temporary file first
        temp_filename = f"temp_{filename}"
        df = pd.DataFrame(data)
        df.to_csv(temp_filename, index=False, encoding='utf-8')
        
        # Replace original file
        if os.path.exists(filename):
            os.replace(temp_filename, filename)
        else:
            os.rename(temp_filename, filename)
            
        print(f"💾 Progress saved: {len(data)} jobs")
        return True
    except Exception as e:
        print(f"❌ Save error: {e}")
        # Try alternative save method
        try:
            backup_name = f"backup_{int(time.time())}.csv"
            df = pd.DataFrame(data)
            df.to_csv(backup_name, index=False, encoding='utf-8')
            print(f"💾 Saved backup: {backup_name}")
            return True
        except:
            return False

def load_existing_data(filename=OUTPUT_FILENAME):
    """Load existing data"""
    try:
        if os.path.exists(filename):
            existing_df = pd.read_csv(filename)
            processed_count = len(existing_df)
            print(f"📁 Found existing file: {filename}")
            print(f"📊 Already processed: {processed_count} jobs")
            return existing_df.to_dict('records'), processed_count
        return [], 0
    except Exception as e:
        print(f"⚠️ Could not load existing data: {e}")
        return [], 0

def main():
    print("🚀 PARAFORM SCRAPER - ERROR RESISTANT VERSION")
    print("=" * 60)
    
    driver = None
    scraped_jobs = []
    
    try:
        # Setup driver
        driver = setup_driver(HEADLESS)
        
        # Load existing data
        scraped_jobs, processed_count = load_existing_data()
        start_index = processed_count
        
        print(f"🔄 RESUMING FROM JOB #{start_index + 1}")
        
        # Main processing loop
        while True:
            print("\n" + "="*50)
            print("🌐 Loading job listings...")
            driver.get(MAIN_URL)
            wait_for_react_content(driver, 40)
            
            # Get fresh job cards
            job_cards = get_fresh_job_cards(driver)
            if not job_cards:
                print("❌ No job cards found, retrying...")
                time.sleep(5)
                continue
                
            total_jobs = len(job_cards)
            print(f"✅ Found {total_jobs} job cards")
            
            if start_index >= total_jobs:
                print("🎉 All jobs processed! Exiting...")
                break
            
            # Process each job
            for i in range(start_index, total_jobs):
                print(f"\n{'='*40}")
                print(f"📋 Processing Job {i + 1}/{total_jobs}")
                print(f"{'='*40}")
                
                try:
                    # Extract basic card data first
                    print("🔍 Extracting basic info...")
                    cards = get_fresh_job_cards(driver)
                    if i >= len(cards):
                        print("⚠️ Card index out of range")
                        break
                        
                    job_data = extract_job_data_from_card(cards[i])
                    if not job_data:
                        print("❌ Failed to extract basic data")
                        continue
                    
                    # Attempt to click and get details
                    print("🖱️ Clicking job card...")
                    click_result, job_url = safe_click_job_card(driver, i)
                    
                    detailed_info = {}
                    if click_result == "success":
                        job_data["job_link"] = job_url
                        detailed_info = extract_job_details(driver)
                        
                        # Return to listings
                        print("↩️ Returning to listings...")
                        driver.back()
                        time.sleep(3)
                        wait_for_react_content(driver, 20)
                    
                    # Combine all data
                    job_data.update(detailed_info)
                    job_data["job_index"] = i + 1
                    job_data["click_status"] = click_result
                    
                    scraped_jobs.append(job_data)
                    
                    # Show success
                    print(f"✅ SUCCESS: {job_data['title']}")
                    print(f"   🔗 Link: {job_data['job_link']}")
                    if detailed_info.get('detailed_description'):
                        desc_len = len(detailed_info['detailed_description'])
                        print(f"   📄 Description: {desc_len} chars")
                    
                    # Save progress
                    if not save_progress_safe(scraped_jobs):
                        print("⚠️ Save failed but continuing...")
                    
                    # Short delay
                    time.sleep(2)
                    
                except Exception as e:
                    print(f"❌ Error with job {i + 1}: {e}")
                    # Recover by reloading page
                    try:
                        driver.get(MAIN_URL)
                        wait_for_react_content(driver, 30)
                    except:
                        print("💥 Recovery failed")
                    continue
            
            # Update start index and break if all done
            start_index = total_jobs
            break
            
    except KeyboardInterrupt:
        print("\n⏹️ Stopped by user")
    except Exception as e:
        print(f"💥 Fatal error: {e}")
    finally:
        # Final save
        if scraped_jobs:
            save_progress_safe(scraped_jobs)
            print(f"\n🎉 FINAL: {len(scraped_jobs)} jobs saved")
            
            # Summary
            success_count = sum(1 for job in scraped_jobs if job.get('click_status') == 'success')
            print(f"📊 Summary: {success_count}/{len(scraped_jobs)} jobs with details")
        
        if driver:
            print("🔄 Browser kept open")
            # driver.quit()

if __name__ == "__main__":
    main()