import time
import pandas as pd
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

def setup_driver(headless=False):
    options = Options()
    if headless:
        options.add_argument("--headless=new")
    options.add_argument("--start-maximized")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option('useAutomationExtension', False)
    return webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)

def wait_for_react_content(driver, timeout=30):
    """Wait for React content to load completely"""
    print("⏳ Waiting for React content to load...")
    
    try:
        WebDriverWait(driver, timeout).until(
            EC.invisibility_of_element_located((By.CSS_SELECTOR, "div[data-sentry-component='Loader']"))
        )
        print("✅ Loader disappeared")
    except TimeoutException:
        print("⚠️ Loader still visible, continuing anyway...")
    
    time.sleep(3)

def extract_job_data_from_card(card):
    """Extract job data directly from the card including links"""
    try:
        card_html = card.get_attribute('outerHTML')
        
        # Extract job link - look for <a> tags within the card
        job_link = "No direct link found"
        
        # Method 1: Look for anchor tags within the card
        try:
            link_elements = card.find_elements(By.TAG_NAME, "a")
            for link in link_elements:
                href = link.get_attribute('href')
                if href and ('paraform.com/jobs/' in href or '/jobs/' in href):
                    job_link = href
                    break
        except:
            pass
        
        # Method 2: Look for clickable elements that might have job IDs
        if job_link == "No direct link found":
            try:
                # Check if the card itself has a click handler or link
                onclick = card.get_attribute('onclick')
                if onclick and ('job' in onclick.lower() or 'open' in onclick.lower()):
                    # Try to extract job ID from onclick
                    job_id_match = re.search(r"['\"]([a-zA-Z0-9]+)['\"]", onclick)
                    if job_id_match:
                        job_id = job_id_match.group(1)
                        job_link = f"https://www.paraform.com/jobs/{job_id}"
            except:
                pass
        
        # Method 3: Look for data attributes that might contain job IDs
        if job_link == "No direct link found":
            try:
                data_attributes = ['data-job-id', 'data-id', 'data-job', 'data-href']
                for attr in data_attributes:
                    job_id = card.get_attribute(attr)
                    if job_id:
                        job_link = f"https://www.paraform.com/jobs/{job_id}"
                        break
            except:
                pass

        # Extract title - look for the most prominent text
        title = "No Title"
        try:
            # Try to find the company name and role
            company_elem = card.find_elements(By.CSS_SELECTOR, "div.font-medium, .font-semibold, strong, b")
            if company_elem:
                title = company_elem[0].text.strip()
        except:
            pass
        
        # If no title found, get first meaningful text from card
        if title == "No Title":
            full_text = card.text.strip()
            lines = [line.strip() for line in full_text.split('\n') if line.strip()]
            if lines:
                title = lines[0]
        
        # Extract details from card text
        full_text = card.text.strip()
        lines = [line.strip() for line in full_text.split('\n') if line.strip()]
        
        # Try to parse structured data
        company = "Unknown"
        role = "Unknown"
        salary = "Not specified"
        location = "Not specified"
        work_type = "Not specified"
        industry = "Not specified"
        
        if len(lines) >= 1:
            company = lines[0] if lines[0] else "Unknown"
        if len(lines) >= 2:
            role = lines[1] if lines[1] else "Unknown"
        
        # Look for salary pattern
        salary_match = re.search(r'\$([0-9,]+)\s*-\s*\$([0-9,]+)', full_text)
        if salary_match:
            salary = f"${salary_match.group(1)}-${salary_match.group(2)}"
        
        # Look for location, work type, and industry
        for line in lines:
            line_lower = line.lower()
            if any(word in line_lower for word in ['remote', 'hybrid', 'onsite', 'office']):
                work_type = line
            elif any(word in line_lower for word in ['san francisco', 'new york', 'london', 'berlin', 'toronto', 'boston', 'austin', 'chicago']):
                location = line
            elif 'industry:' in line_lower:
                industry = line.replace('Industry:', '').replace('industry:', '').strip()
        
        return {
            "company": company,
            "role": role,
            "title": f"{company} - {role}" if company != "Unknown" else role,
            "salary": salary,
            "location": location,
            "work_type": work_type,
            "industry": industry,
            "job_link": job_link,
            "full_text": full_text,
            "scraped_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        
    except Exception as e:
        print(f"  ❌ Error extracting from card: {e}")
        return {
            "company": "Error",
            "role": "Error",
            "title": "Error extracting data",
            "salary": "Error",
            "location": "Error",
            "work_type": "Error",
            "industry": "Error",
            "job_link": "Error",
            "full_text": "Error",
            "scraped_at": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
        }

def try_click_for_details(driver, card):
    """Try to click card and see if details appear"""
    original_url = driver.current_url
    
    # Try clicking with JavaScript
    try:
        driver.execute_script("arguments[0].click();", card)
        time.sleep(3)
        
        # Check if URL changed or modal appeared
        if driver.current_url != original_url:
            print("  ✅ Navigation occurred!")
            # Store the new URL as the job link
            new_url = driver.current_url
            return "navigation", new_url
        
        # Check for modal or detail panel
        modals = driver.find_elements(By.CSS_SELECTOR, "[role='dialog'], .modal, .popup, .overlay, [class*='modal'], [class*='popup']")
        if modals:
            print("  ✅ Modal/dialog detected!")
            return "modal", original_url  # Return original URL since modal doesn't change it
        
        # Check if page content changed significantly
        new_cards = driver.find_elements(By.CSS_SELECTOR, "div.flex.flex-col.sm\\:flex-row")
        if len(new_cards) == 0 or len(new_cards) < 10:  # If cards disappeared, we might be on details
            print("  ✅ Content changed significantly!")
            return "content_change", driver.current_url
            
        return "no_change", original_url
        
    except Exception as e:
        print(f"  ❌ Click failed: {e}")
        return "error", original_url

def extract_detailed_info(driver):
    """Extract detailed info if available after click"""
    try:
        # Wait a bit for content to load
        time.sleep(2)
        
        # Try to find detailed description
        detailed_selectors = [
            "[class*='description']",
            "[class*='content']",
            "[class*='details']",
            "section", "article", "main",
            ".prose", ".job-description",
            "[data-testid*='description']",
            ".job-details"
        ]
        
        detailed_text = ""
        for selector in detailed_selectors:
            try:
                elements = driver.find_elements(By.CSS_SELECTOR, selector)
                for elem in elements:
                    text = elem.text.strip()
                    if len(text) > 200:  # Reasonable detail length
                        detailed_text = text
                        break
                if detailed_text:
                    break
            except:
                continue
        
        return detailed_text if detailed_text else "No detailed description available"
        
    except Exception as e:
        return f"Error extracting details: {e}"

def main():
    driver = setup_driver(HEADLESS)
    scraped_jobs = []
    
    try:
        print("🌐 Loading Paraform job listings...")
        driver.get(MAIN_URL)
        
        # Wait for React to load completely
        wait_for_react_content(driver, 30)
        
        # Get job cards using the working selector
        job_cards = driver.find_elements(By.CSS_SELECTOR, "div.flex.flex-col.sm\\:flex-row")
        
        if not job_cards:
            print("❌ No job cards found")
            return
        
        print(f"✅ Found {len(job_cards)} job cards")
        print("🚀 Starting to extract job data...")
        
        # Process cards (limit for testing)
        max_jobs = min(700, len(job_cards))
        
        for i in range(max_jobs):
            print(f"\n{'='*60}")
            print(f"🔄 Processing job {i+1}/{max_jobs}")
            print(f"{'='*60}")
            
            try:
                # Refresh cards to avoid staleness
                if i > 0:
                    job_cards = driver.find_elements(By.CSS_SELECTOR, "div.flex.flex-col.sm\\:flex-row")
                    if i >= len(job_cards):
                        break
                
                card = job_cards[i]
                
                # Extract basic info from card without clicking (including links)
                print("📋 Extracting basic info from card...")
                job_data = extract_job_data_from_card(card)
                
                # Try clicking to get more details and potentially a better link
                print("🖱️ Attempting to click for more details...")
                click_result, current_url = try_click_for_details(driver, card)
                
                # If navigation occurred, update the job link with the actual URL
                if click_result == "navigation" and current_url != MAIN_URL:
                    job_data["job_link"] = current_url
                    print(f"  🔗 Updated job link: {current_url}")
                
                detailed_info = ""
                if click_result in ["navigation", "modal", "content_change"]:
                    print("📄 Extracting detailed information...")
                    detailed_info = extract_detailed_info(driver)
                    
                    # Return to listings if we navigated away
                    if click_result == "navigation":
                        print("↩️ Returning to listings...")
                        driver.back()
                        time.sleep(3)
                        wait_for_react_content(driver, 10)
                
                # Add detailed info to job data
                job_data["detailed_description"] = detailed_info
                job_data["click_result"] = click_result
                
                scraped_jobs.append(job_data)
                print(f"✅ Successfully processed: {job_data['title']}")
                print(f"   Company: {job_data['company']}")
                print(f"   Role: {job_data['role']}")
                print(f"   Job Link: {job_data['job_link']}")
                print(f"   Click result: {click_result}")
                print(f"   Details length: {len(detailed_info)} characters")
                
                # Small delay between jobs
                time.sleep(2)
                
            except Exception as e:
                print(f"❌ Error processing job {i+1}: {e}")
                # Try to recover
                try:
                    if "paraform.com/lists/" not in driver.current_url:
                        driver.get(MAIN_URL)
                        wait_for_react_content(driver, 15)
                except:
                    pass
                continue
        
        # Save results
        if scraped_jobs:
            df = pd.DataFrame(scraped_jobs)
            filename = f"paraform_jobs_with_links_{pd.Timestamp.now().strftime('%Y%m%d_%H%M%S')}.csv"
            df.to_csv(filename, index=False, encoding='utf-8')
            
            print(f"\n✅ Successfully saved {len(scraped_jobs)} jobs to {filename}")
            
            # Summary
            print("\n📊 SCRAPING SUMMARY:")
            print(f"   Total processed: {max_jobs}")
            print(f"   Successfully saved: {len(scraped_jobs)}")
            
            # Link analysis
            links_found = sum(1 for job in scraped_jobs if job['job_link'] != 'No direct link found' and job['job_link'] != 'Error')
            print(f"   Jobs with links: {links_found}/{len(scraped_jobs)}")
            
            # Click results summary
            click_results = {}
            for job in scraped_jobs:
                result = job.get('click_result', 'unknown')
                click_results[result] = click_results.get(result, 0) + 1
            
            print("   Click results:")
            for result, count in click_results.items():
                print(f"     - {result}: {count} jobs")
                
            # Show sample of links found
            print("\n🔗 Sample job links:")
            for i, job in enumerate(scraped_jobs[:3]):  # Show first 3
                if job['job_link'] not in ['No direct link found', 'Error']:
                    print(f"   {i+1}. {job['job_link']}")
                
        else:
            print("\n❌ No jobs were processed")
            
    except Exception as e:
        print(f"💥 Critical error: {e}")
    finally:
        driver.quit()
        print("🚪 Browser closed")

if __name__ == "__main__":
    main()