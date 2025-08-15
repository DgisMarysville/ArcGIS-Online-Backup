import os
import re
import concurrent.futures
from arcgis.gis import GIS
import logging
import time
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timedelta
import keyring

# ==========================================================
# CONFIGURE YOUR SETTINGS
# ==========================================================

# --- ArcGIS Online Connection ---
# Enter your portal URL, username, and password.
# For better security, use keyring as opposed to hardcoding credentials
# I chose keyring as it is standard in an ArcGIS Pro conda environment
# See: https://developers.arcgis.com/python/guide/working-with-different-authentication-schemes/
PORTAL_URL = "https://www.arcgis.com"
USERNAME = ""
keypassword = keyring.get_password("", "")
PASSWORD = keypassword


# --- Search and Download Parameters ---
# The tag to search for. The script will find all items containing this tag.
SEARCH_TAG = ""

# The local folder where the File Geodatabases will be saved.
# Use 'r' before the string on Windows to handle backslashes correctly.
OUTPUT_FOLDER = r""

# --- Timeout Setting ---
TIMEOUT_MINUTES = 60

# --- File Cleanup Settings ---
CLEANUP_ENABLED = True  # Set to False to disable old file deletion
CLEANUP_DAYS_OLD = 28  # Files older than this many days will be deleted (4 weeks)

# --- Email Notification Settings ---
# Assumes an internal SMTP relay that does not require a password or specific port.
SMTP_SERVER = ""  # Your internal SMTP server address
EMAIL_SENDER = "" # A valid "from" address for your server
EMAIL_RECIPIENT = ""  # Who should receive the log


# ==========================================================


TIMEOUT_SECONDS = TIMEOUT_MINUTES * 60

def sanitize_filename(name):
    """Removes invalid characters from a string to make it a valid filename."""
    s = re.sub(r'[\\/*?:"<>|]', "", name)
    return s.replace(" ", "_")

def setup_logging(output_folder):
    """Configures logging and returns the logger and the log file path."""
    log_file = os.path.join(output_folder, f"download_log_{time.strftime('%Y%m%d-%H%M%S')}.log")
    logger = logging.getLogger('AGOL_Downloader')
    logger.setLevel(logging.INFO)
    if logger.hasHandlers():
        logger.handlers.clear()
    fh = logging.FileHandler(log_file, encoding='utf-8')
    ch = logging.StreamHandler()
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
    fh.setFormatter(formatter)
    ch.setFormatter(formatter)
    logger.addHandler(fh)
    logger.addHandler(ch)
    return logger, log_file

def delete_old_files(folder_path, days):
    """Deletes files in a folder older than a specified number of days."""
    logger = logging.getLogger('AGOL_Downloader')
    logger.info(f"--- Starting Cleanup: Deleting files older than {days} days from {folder_path} ---")
    if not os.path.isdir(folder_path):
        logger.warning(f"Cleanup skipped: Directory not found at {folder_path}")
        return
    threshold_date = datetime.now() - timedelta(days=days)
    files_deleted = 0
    try:
        for filename in os.listdir(folder_path):
            file_path = os.path.join(folder_path, filename)
            if os.path.isfile(file_path):
                file_mod_time = datetime.fromtimestamp(os.path.getmtime(file_path))
                if file_mod_time < threshold_date:
                    try:
                        os.remove(file_path)
                        logger.info(f"Deleted old file: {filename}")
                        files_deleted += 1
                    except OSError as e:
                        logger.error(f"Error deleting file {filename}: {e}")
    except Exception as e:
        logger.error(f"An unexpected error occurred during file cleanup: {e}")
    logger.info(f"--- Cleanup Finished: Deleted {files_deleted} file(s) ---")

def send_email_with_log(log_file_path):
    """Reads the log file and emails its contents in the body of the email."""
    logger = logging.getLogger('AGOL_Downloader')
    logger.info("Preparing to send final email notification...")
    try:
        with open(log_file_path, 'r', encoding='utf-8') as file:
            log_contents = file.read()
        msg = MIMEMultipart()
        msg['From'] = EMAIL_SENDER
        msg['To'] = EMAIL_RECIPIENT
        msg['Subject'] = f"ArcGIS Online Download Log - {time.strftime('%Y-%m-%d %H:%M')}"
        html_body = f"""
        <html><head></head><body>
        <p>The ArcGIS Online download script has finished. The log contents are below:</p>
        <pre style="background-color:#f4f4f4; border:1px solid #ddd; padding:10px; font-family:Consolas, 'Courier New', monospace;"><code>{log_contents}</code></pre>
        </body></html>
        """
        msg.attach(MIMEText(html_body, 'html'))
        server = smtplib.SMTP(SMTP_SERVER)
        server.send_message(msg)
        server.quit()
        logger.info(f"Email with log contents sent successfully to {EMAIL_RECIPIENT}.")
    except Exception:
        logger.error("Failed to send email notification.", exc_info=True)

def process_single_item(item, output_folder):
    """Handles the export, download, and cleanup for one item."""
    timestamp = time.strftime("%Y%m%d_%H%M")
    file_name = f"{sanitize_filename(item.title)}_{timestamp}.zip"
    try:
        fgdb_item = item.export(title=sanitize_filename(item.title), export_format="File Geodatabase", wait=True)
        download_path = os.path.join(output_folder, file_name)
        fgdb_item.download(save_path=output_folder, file_name=file_name)
        fgdb_item.delete()
        return f"[SUCCESS] Item '{item.title}' saved to {download_path}"
    except Exception as e:
        if 'fgdb_item' in locals() and fgdb_item:
            try:
                fgdb_item.delete()
            except:
                pass
        raise e

def main():
    """Main function to run the download and logging process."""
    if not os.path.exists(OUTPUT_FOLDER):
        os.makedirs(OUTPUT_FOLDER)
    
    logger, log_file_path = setup_logging(OUTPUT_FOLDER)
    
    try:
        logger.info(f"Connecting to {PORTAL_URL}...")
        gis = GIS(PORTAL_URL, USERNAME, PASSWORD)
        logger.info(f"Successfully connected as '{gis.properties.user.username}'.")
        
        logger.info(f"Searching for Feature Services with tag: '{SEARCH_TAG}'...")
        search_results = gis.content.search(query=f'tags:"{SEARCH_TAG}"', item_type="Feature Service", max_items=500)

        if not search_results:
            logger.info("No items found with the specified tag.")
        else:
            logger.info(f"Found {len(search_results)} item(s).")
            retry_queue = []
            
            def run_tasks(items_to_process, is_retry_pass=False):
                for item in items_to_process:
                    #manually create executor 
                    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
                    try:
                        item_start_time = time.time()
                        pass_type = "Retrying" if is_retry_pass else "Processing"
                        logger.info(f"--- {pass_type} '{item.title}' (ID: {item.id}) ---")
                        future = executor.submit(process_single_item, item, OUTPUT_FOLDER)
                        result_message = future.result(timeout=TIMEOUT_SECONDS)
                        duration = time.time() - item_start_time
                        logger.info(f"{result_message} (Duration: {duration:.2f} seconds)")
                    except concurrent.futures.TimeoutError:
                        duration = time.time() - item_start_time
                        if is_retry_pass:
                            logger.error(f"[ERROR] Final Timeout! Item '{item.title}' failed again (ran for {duration:.2f}s).")
                        else:
                            logger.warning(f"[TIMEOUT] Item '{item.title}' took longer than {TIMEOUT_MINUTES} minutes.")
                            logger.warning("   Adding to retry queue.")
                            retry_queue.append(item)
                    except Exception:
                        duration = time.time() - item_start_time
                        if is_retry_pass:
                            logger.error(f"[ERROR] Final Error! Item '{item.title}' failed on retry (ran for {duration:.2f}s):", exc_info=True)
                        else:
                            logger.error(f"[ERROR] An error occurred while processing '{item.title}' (ran for {duration:.2f}s):", exc_info=True)
                            logger.warning("   Adding to retry queue.")
                            retry_queue.append(item)
                    finally:
                        #shut down the executor without waiting for the task to finish
                        executor.shutdown(wait=False)

            run_tasks(search_results)
            if retry_queue:
                logger.info(f"\n--- Starting retry pass for {len(retry_queue)} item(s) that timed out or failed ---")
                run_tasks(retry_queue, is_retry_pass=True)

    except Exception:
        logger.critical("An unhandled exception occurred, terminating script execution.", exc_info=True)
    
    finally:
        logger.info("Script execution finished or was interrupted. Finalizing process...")

        if CLEANUP_ENABLED:
            delete_old_files(OUTPUT_FOLDER, CLEANUP_DAYS_OLD)

        if os.path.exists(log_file_path):
            send_email_with_log(log_file_path)
        else:
            logger.error("Log file path not found, cannot send email.")

if __name__ == "__main__":

    main()
