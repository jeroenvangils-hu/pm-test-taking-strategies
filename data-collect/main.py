import time
import os
from dotenv import load_dotenv
import logging

from selenium import webdriver
from selenium.webdriver import ActionChains
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.bidi.log import LogLevel
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as ec
#from selenium.webdriver.common.by import By
from selenium.common.exceptions import TimeoutException,NoSuchElementException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

# Load environment variables from .env file
load_dotenv()

# Testvision config
TESTVISION_USERNAME = os.getenv("TESTVISION_USER_NAME")
TESTVISION_PASSWORD = os.getenv("TESTVISION_PASSWORD")

TESTVISION_START_AT_PAGE = int(os.getenv("TESTVISION_START_AT_RESULT_PAGE"))
TESTVISION_AFNAME_FOLDER_NAME = os.getenv('TESTVISION_AFNAME_FOLDER_NAME')
TESTVISION_TEST_NAME = os.getenv('TESTVISION_TEST_NAME')

# Setup chrome driver
#browser = webdriver.Chrome(service=ChromeService(ChromeDriverManager().install()))
browser = webdriver.Chrome()
logging.basicConfig(level=logging.INFO)

def check_element(by, identifier, source=browser):
    try:
        element = source.find_element(by, identifier)
        return element
    except NoSuchElementException:
        return None

def check_elements(by, identifier, source=browser):
    try:
        element = source.find_elements(by, identifier)
        return element
    except NoSuchElementException:
        return None

def wait_for_element(by, identifier, timeout):
    try:
        element = WebDriverWait(browser, timeout).until(ec.presence_of_element_located((by, identifier)))
        return element
    except (TimeoutException, NoSuchElementException):
        return None

def check_login():
    try:
        username_input = wait_for_element(By.NAME, 'loginfmt', 5)
        next_button = wait_for_element(By.ID, 'idSIButton9', 5)
        if username_input is not None and next_button is not None:
            #print ('login needed')
            logging.info(f"Logging in user '{TESTVISION_USERNAME}'.")
            username_input.send_keys(TESTVISION_USERNAME)
            next_button.click()
            #time.sleep(3)

            password_input = wait_for_element(By.NAME,'passwd', 5)
            if password_input is not None:
                logging.info(f"Logging in with password.")
                password_input.send_keys(TESTVISION_PASSWORD)
                check_element(By.ID, 'submitButton').click()

                # checking for 2FA stupid screen
                fa_number_element = wait_for_element(By.ID, 'idDiv_SAOTCAS_Title', 5)
                if fa_number_element is not None:
                    logging.info(f"2FA screen is blocking further processing, please confirm number")
                    input("Confirm 2FA number and press any key to continue ... ")


    except TimeoutException:
        logging.info(f"Not at login screen or already logged in!")

def select_test_folder(folder_name):
    try:
        drawer_list = wait_for_element(By.ID, 'ndrawerlist', 5)
        time.sleep(1)
        #print(drawer_list.id)
        folders = check_elements(By.CLASS_NAME, "innerveld", drawer_list)
        time.sleep(1)
        #print(folders)
        for f in folders:
            name = f.text
            if name == folder_name:
                logging.info(f"Found folder '{folder_name}'.")
                f.click()
                time.sleep(1)
                # click on select all tests
                check_element(By.ID, 'n_listview').click()
                logging.info(f"Clicked on folder '{folder_name}'.")
                return True
    except:
        logging.error(f"Selecting folder '{folder_name}' failed.")
        return False

def select_test(test_name):
    try:
        # wait for table to fill
        table = wait_for_element(By.ID, 'of_items_list', 10)
        time.sleep(3)
        # determine if pager is on page, if so - loop through pages until test is found
        current_page = 1
        pages = select_page(current_page, 'container')
        max_nr = pages[1]
        test_found = False
        # check if there are more pages
        while current_page <= max_nr:
            # check if test can be found, check  all rows in table
            table_rows = check_elements(By.TAG_NAME, 'tr', table)
            time.sleep(1)
            # print(table_rows)
            for r in table_rows:
                name_element = check_element(By.ID, 'knaam', r)
                if name_element is not None and name_element.text == test_name:
                    logging.info(f"Found test '{name_element.text}'.")
                    r.click()
                    time.sleep(1)
                    # click on results button
                    check_element(By.CLASS_NAME, 'butresultaat', r).click()
                    logging.info(f"Clicked on test '{test_name}'.")
                    test_found = True
                    break
            # check if further looping is necessary
            if not test_found and current_page < max_nr:  # if there are more pages, increment
                current_page = current_page + 1
                # select next page
                select_page(current_page, 'container')
            else:
                break  # no more looping is needed, end of last page is reached or test was found

        return test_found

    except:
        logging.error(f"Selecting test '{test_name}' failed.")
        return False

def select_page(new_page, main_element_id):
    try:
        panel = wait_for_element(By.ID, main_element_id, 20)
        time.sleep(5)
        max_nr_element = check_element(By.ID, 'maxnr', panel)
        page_input = check_element(By.ID, 'pagenr', panel)
        time.sleep(2)
        if max_nr_element is not None:
            # check on empty text, if empty there is only one page - return 1,1
            if not max_nr_element.text:
                logging.info("Only one page available, returning to main.")
                return 1,1
            max_number = int(max_nr_element.text.replace('van', ''))
            current_page = int(page_input.get_attribute('value'))
            # if selectable, and the number should be changed, fill in the number and send return
            if new_page == current_page:
                return current_page, max_number
            if new_page <= max_number:
                logging.info(f"Selecting page '{new_page}'.")
                page_input.clear()
                page_input.send_keys(new_page)
                time.sleep(1)
                page_input.send_keys(Keys.RETURN)
                time.sleep(10) #wait for page to refresh,
                logging.info(f"Selected page '{new_page}'.")
                return new_page, max_number
            # max reached:
            return max_number, max_number
    except Exception as e:
        logging.error(f"Selecting page '{new_page}' failed.")
        if hasattr(e, 'message'):
            logging.error(e.message)
        else:
            logging.error(e)
        return 0,0

def download_test_results(test_name):
    try:
        logging.info(f"Downloading results for '{test_name}'")
        download_button = wait_for_element(By.ID, 'butresultaatdownload', 20)
        time.sleep(5)
        if download_button is not None:
            download_button.click()
            time.sleep(1)
            download_panel = check_element(By.ID, 'downloadresult_panel')
            time.sleep(1)
            if download_panel is not None:
                button_csv = check_element(By.ID, 'resdownload_csv', download_panel)
                if button_csv is not None:
                    button_csv.click()
                    logging.info(f'Results report downloaded')
                    time.sleep(1) #wait for panel to close
    except:
        logging.error('Downloading test result failed')

def loop_through_results():
    try:
        # find candidates table
        table = wait_for_element(By.ID, 'av_kand_list', 20)
        time.sleep(1)
        # find all rows in table
        table_rows = check_elements(By.TAG_NAME, 'tr', table)
        time.sleep(1)
        for r in table_rows:
            studentnr_element = check_element(By.ID, 'knaam', r)
            result_element = check_element(By.ID, 'kresultaat', r)
            # check if we have a result, if so click it
            if result_element is not None and result_element.text != '-':
                # move row into view
                ActionChains(browser).move_to_element(r).click(r).perform()
                time.sleep(1)
                # Retry when failed
                was_opened = False
                counter = 0
                while not was_opened and counter < 3:
                    was_opened = open_afnamelog_panel()
                    logging.info(f"Opening log for '{studentnr_element.text}': {was_opened}.")
                    if not was_opened:
                        counter = counter +1
                        time.sleep(10)
                    else: #panel succesfully opened, download log
                        panel_element = check_element(By.ID, 'resultaatlogpanel')
                        time.sleep(1)
                        if panel_element is not None:
                            afnamelog_button_element = check_element(By.ID, 'butafnamelog', panel_element)
                            time.sleep(1)
                            if afnamelog_button_element is not None and afnamelog_button_element.is_enabled():
                                logging.info(f"Opening afnamelog button.")
                                # click button and close panel
                                afnamelog_button_element.click()
                                time.sleep(1)
                                windows = browser.window_handles
                                # Switch to tab
                                browser.switch_to.window(windows[1])
                                download_afnamelog()
                                # close new tab and continue on old one
                                browser.close()
                                browser.switch_to.window(windows[0])
                                panel_close = check_element(By.CLASS_NAME, 'panelclose', panel_element)
                                time.sleep(1)
                                if panel_close is not None:
                                    panel_close.click()
                                time.sleep(2)
                                logging.info(f"Closed afnamelog button.")
    except Exception as e:
        logging.error(f"Error looping through results.")
        if hasattr(e, 'message'):
            logging.error(e.message)
        else:
            logging.error(e)

def open_afnamelog_panel():
    try:
        # find details panel and click on history button
        details_table = wait_for_element(By.ID, 'av_toetsdetails', 20)
        time.sleep(1)
        if details_table is not None:
            history_element = check_element(By.ID, 'butlog', details_table)
            time.sleep(1)
            if history_element is not None:
                history_element.click()
                logging.info(f"Opened afnamelog panel successful.")
                return True
    except:
        logging.error(f"Opening afnamelog panel failed.")
        return False

def download_afnamelog():
    try:
        # list is found
        table = wait_for_element(By.ID, 'afnameloglist_table', 20)
        time.sleep(1)
        if table is not None:
            download_button = check_element(By.ID, 'butdownload')
            time.sleep(1)
            if download_button is not None:
                download_button.click()
                time.sleep(1)
                download_as_csv_button = check_element(By.ID, 'txt_d100_download_csv')
                time.sleep(1)
                if download_as_csv_button is not None:
                    download_as_csv_button.click()
                    time.sleep(1)
                    logging.info(f"Download CSV successful.")
    except:
        logging.error("Download CSV failed")

def main():
    # Open a website
    browser.get('https://hu.testvision.nl/online/developers/')
    time.sleep(3)
    check_login()
    time.sleep(3) # give some time to load
    # navigate to afnames
    browser.get('https://hu.testvision.nl/online/fe/afnamebeheer.htm')
    folder_found = select_test_folder(TESTVISION_AFNAME_FOLDER_NAME)
    if folder_found:
        test_names = TESTVISION_TEST_NAME.split("|")
        for test_name in test_names:
            test_found = select_test(test_name)
            if test_found:
                time.sleep(5) # wait for stupid resultspage to load
                download_test_results(test_name) # download CSV
                # now select first page and loop through
                current_page = TESTVISION_START_AT_PAGE
                pages = select_page(current_page, 'afnameviewpanel')
                max_nr = pages[1]
                #loop_through_results()
                # check if there are more pages
                while current_page <= max_nr:
                    # select and download all available data
                    loop_through_results()
                    if current_page < max_nr: # if there are more pages, increment
                        current_page = current_page +1
                        # select next page
                        select_page(current_page, 'afnameviewpanel')
                    else:
                        break # no more looping is needed, end of last page is reached
                # click back button
                back_button = check_element(By.ID, 'lnkback')
                if back_button is not None:
                    back_button.click()
                    time.sleep(1)
                    logging.info('Back navigation button clicked')
            else:
                logging.warning(f'Could not find test {test_name}, skipping test')
    else:
        logging.error('Could not find folder, stopping now')

    logging.info('Done downloading results')
    time.sleep(5)

if __name__ == "__main__":
    main()


