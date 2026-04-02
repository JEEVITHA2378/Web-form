import argparse
import time
import os
import logging
import traceback
from datetime import datetime
import pandas as pd
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, WebDriverException
from webdriver_manager.chrome import ChromeDriverManager

def setup_logger():
    log_dir = "logs"
    if not os.path.exists(log_dir):
        os.makedirs(log_dir)
        
    timestamp = datetime.now().strftime("%Y%m%d")
    log_filename = os.path.join(log_dir, f"form_bot_log_{timestamp}.log")

    logger = logging.getLogger("FormBot")
    logger.setLevel(logging.INFO)
    
    if not logger.handlers:
        fh = logging.FileHandler(log_filename)
        fh.setLevel(logging.INFO)
        ch = logging.StreamHandler()
        ch.setLevel(logging.INFO)
        
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        fh.setFormatter(formatter)
        ch.setFormatter(formatter)
        
        logger.addHandler(fh)
        logger.addHandler(ch)

    return logger

def get_driver(headless=False, logger=None):
    chrome_options = Options()
    if headless:
        chrome_options.add_argument("--headless")
        chrome_options.add_argument("--window-size=1920,1080")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--log-level=3")
    chrome_options.add_argument("--silent")
    
    try:
        if logger:
            logger.info("Initializing ChromeDriver...")
        
        # Try default initialization (uses PATH)
        try:
            driver = webdriver.Chrome(options=chrome_options)
            if logger:
                logger.info("ChromeDriver initialized from system PATH.")
        except Exception:
            if logger:
                logger.info("ChromeDriver not in PATH, trying ChromeDriverManager...")
            service = Service(ChromeDriverManager().install())
            driver = webdriver.Chrome(service=service, options=chrome_options)
            
        driver.implicitly_wait(10)
        return driver
    except Exception as e:
        if logger:
            logger.error(f"Failed to initialize driver: {e}")
        raise

def fill_text_field(driver, container, value):
    inputs = container.find_elements(By.XPATH, ".//input[@type='text' or @type='email'] | .//textarea")
    if inputs:
        inp = inputs[0]
        inp.clear()
        inp.send_keys(str(value))
    else:
        # Fallback
        inputs = container.find_elements(By.TAG_NAME, "input")
        if inputs:
            inputs[0].clear()
            inputs[0].send_keys(str(value))

def fill_date_field(driver, container, value):
    inputs = container.find_elements(By.XPATH, ".//input[@type='date']")
    if inputs:
        if isinstance(value, pd.Timestamp) or isinstance(value, datetime):
            date_str = value.strftime("%m%d%Y")
        else:
            # Assuming MM/DD/YYYY format, replacing slashes types correctly into Chrome date picker
            date_str = str(value).replace("/", "").replace("-", "")
        inputs[0].send_keys(date_str)
    else:
        fill_text_field(driver, container, value)

def fill_dropdown_field(driver, container, value):
    # Scroll and click listbox
    listbox = container.find_element(By.XPATH, ".//div[@role='listbox']")
    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", listbox)
    time.sleep(0.5)
    listbox.click()
    time.sleep(1) # wait for animation
    
    # Options render in an overlay often outside the container
    val_lower = str(value).strip().lower()
    option_xpath = f"//div[@role='option']//span[translate(normalize-space(text()), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')='{val_lower}']"
    
    options = WebDriverWait(driver, 5).until(
        EC.presence_of_all_elements_located((By.XPATH, option_xpath))
    )
    
    # Only click the visible option (belonging to the actively opened dropdown)
    visible_options = [opt for opt in options if opt.is_displayed()]
    if visible_options:
        visible_options[-1].click()
        time.sleep(0.5)
    else:
        raise NoSuchElementException(f"Cannot find visible dropdown option for '{value}'")

def fill_and_submit(driver, row_idx, row_data, logger):
    fields_config = {
        'RecordID': 'text',
        'FirstName': 'text',
        'LastName': 'text',
        'Age': 'text',
        'Email': 'text',
        'Phone': 'text',
        'AddressLine1': 'text',
        'City': 'text',
        'PostalCode': 'text',
        'Country': 'dropdown',
        'IsActive': 'dropdown',
        'StartDate': 'date',
        'EndDate': 'date'
    }
    
    mandatory_fields = ['AddressLine1', 'StartDate', 'EndDate']
    
    # Validate missing mandatory fields
    missing = []
    for mf in mandatory_fields:
        if pd.isna(row_data.get(mf)) or str(row_data.get(mf)).strip() == "":
            missing.append(mf)
            
    if missing:
        msg = f"Missing mandatory field(s): {', '.join(missing)}"
        logger.warning(f"Row {row_idx} Skipped: {msg}")
        return "skipped", msg

    form_url = "https://forms.gle/gRPrYenqAWN4coBw9"
    driver.get(form_url)
    
    try:
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.XPATH, "//form"))
        )
    except TimeoutException:
        return "error", "Form did not load in time."
        
    time.sleep(1.5) # Allow dynamic questions to render fully

    for field_name, f_type in fields_config.items():
        if field_name not in row_data:
            continue
            
        val = row_data[field_name]
        if pd.isna(val) or str(val).strip() == "":
            continue # Skipped empty non-mandatory
            
        try:
            # Finding the container more robustly (handles asterisks and extra spaces)
            container_xpath = f"//div[@role='listitem' and .//span[contains(normalize-space(.), '{field_name}')]]"
            try:
                container = driver.find_element(By.XPATH, container_xpath)
            except NoSuchElementException:
                # Secondary fallback
                container_xpath = f"//div[contains(@class, 'Qr7Oae') and .//span[contains(., '{field_name}')]]"
                container = driver.find_element(By.XPATH, container_xpath)
                
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", container)
            time.sleep(0.5)
            
            if f_type == 'text':
                fill_text_field(driver, container, val)
            elif f_type == 'dropdown':
                fill_dropdown_field(driver, container, val)
            elif f_type == 'date':
                fill_date_field(driver, container, val)
                
        except Exception as e:
            logger.error(f"Row {row_idx} Error while rendering field '{field_name}': {e}")
            return "error", f"Failed to fill field {field_name}: {str(e)}"
            
    # Submit form
    try:
        # submit button usually is a span inside a div[role=button] containing text 'Submit' or similar
        submit_btn_xpath = "//div[@role='button']//span[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'submit')]/.."
        submit_btn = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.XPATH, submit_btn_xpath))
        )
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", submit_btn)
        time.sleep(0.5)
        submit_btn.click()
        
        # wait for confirmation
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.XPATH, "//*[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'response')]"))
        )
        return "success", ""
    except Exception as e:
        return "error", f"Submission failed: {str(e)}"

def generate_mock_data(excel_path):
    print("Mock file created as it was missing for testing purpose.")
    df = pd.DataFrame([{
        'RecordID': 'R-001',
        'FirstName': 'John',
        'LastName': 'Doe',
        'Age': 30,
        'Email': 'john@test.com',
        'Phone': '1234567890',
        'AddressLine1': '123 Main St',
        'City': 'New York',
        'PostalCode': '10001',
        'Country': 'USA',
        'IsActive': 'Yes',
        'StartDate': '01/01/2024',
        'EndDate': '12/31/2024'
    }, {
        'RecordID': 'R-002',
        'FirstName': 'Jane',
        'LastName': 'Smith',
        'Age': 25,
        'Email': 'jane@test.com',
        'Phone': '0987654321',
        'AddressLine1': '', # Missing Mandatory
        'City': 'Boston',
        'PostalCode': '02108',
        'Country': 'Canada',
        'IsActive': 'No',
        'StartDate': '01/15/2024',
        'EndDate': '06/30/2024'
    }])
    df.to_excel(excel_path, index=False)

def main():
    parser = argparse.ArgumentParser(description="Google Form Automation Bot")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode")
    parser.add_argument("--file", type=str, default="web_form_dataset.xlsx", help="Path to excel dataset")
    args = parser.parse_args()

    logger = setup_logger()
    logger.info("Starting form bot execution.")

    excel_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), args.file)
    
    if not os.path.exists(excel_file):
        logger.error(f"Excel file not found: {excel_file}")
        generate_mock_data(excel_file)

    try:
        df = pd.read_excel(excel_file)
    except Exception as e:
        logger.error(f"Failed to read Excel file: {e}")
        return

    total_rows = len(df)
    submitted = 0
    skipped = 0
    failed = 0

    logger.info(f"Loaded {total_rows} rows from {args.file}")

    try:
        driver = get_driver(headless=args.headless, logger=logger)
    except Exception as e:
        logger.critical(f"Aborting execution: Driver initialization failed: {e}")
        return
    
    try:
        for idx, row in df.iterrows():
            row_idx = idx + 2 # Excel row number (1-indexed + header)
            logger.info(f"Processing Row {row_idx}...")
            
            status, msg = fill_and_submit(driver, row_idx, row, logger)
            
            if status == "success":
                logger.info(f"Row {row_idx} Submitted Successfully.")
                submitted += 1
            elif status == "skipped":
                skipped += 1
            elif status == "error":
                logger.error(f"Row {row_idx} Failed: {msg}")
                failed += 1
                
            if idx < len(df) - 1:
                logger.info("Waiting 3 seconds before next submission...")
                time.sleep(3)
                
    except Exception as e:
        logger.critical(f"Critical error during execution: {traceback.format_exc()}")
    finally:
        driver.quit()

    logger.info("-" * 40)
    logger.info("FINAL SUMMARY")
    logger.info(f"Total Rows Processed: {total_rows}")
    logger.info(f"Submitted successfully: {submitted}")
    logger.info(f"Skipped: {skipped}")
    logger.info(f"Failed: {failed}")
    logger.info("-" * 40)
    
    print("\n--- FINAL SUMMARY ---")
    print(f"Total Rows Processed : {total_rows}")
    print(f"Submitted successfully : {submitted}")
    print(f"Skipped              : {skipped}")
    print(f"Failed               : {failed}")
    print("---------------------\n")

if __name__ == "__main__":
    main()
