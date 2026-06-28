import os
import re
import time
import sys
import imaplib
import email
import requests
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

def main():
    agent_email = os.getenv('AGENT_EMAIL')
    agent_app_password = os.getenv('AGENT_APP_PASSWORD')
    if not agent_email or not agent_app_password:
        print('ERROR: Missing AGENT_EMAIL or AGENT_APP_PASSWORD environment variables')
        sys.exit(1)

    # ---------- Playwright ----------
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
            page.goto('https://newsapi.org/register', timeout=60000)

            # Detect CAPTCHA before interacting
            if (page.query_selector('iframe[src*="captcha"]')
                or page.query_selector('div.g-recaptcha')
                or page.query_selector('input[name*="captcha"]')):
                print('CAPTCHA_BLOCKED')
                return

            # Fill email field
            email_sel = 'input[type="email"], input[name="email"], #email'
            email_field = page.query_selector(email_sel)
            if email_field:
                email_field.fill(agent_email)

            # Fill name field if present
            name_sel = 'input[name="name"], input[type="text"], #name'
            name_field = page.query_selector(name_sel)
            if name_field:
                name_field.fill('Agent Bot')

            # Submit the form
            submit_btn = page.query_selector('button[type="submit"], input[type="submit"]')
            if submit_btn:
                submit_btn.click()
            elif email_field:
                email_field.press('Enter')
            else:
                print('ERROR: Unable to locate submit control')
                return

            # Wait a moment for possible post‑submit CAPTCHA
            time.sleep(2)
            if (page.query_selector('iframe[src*="captcha"]')
                or page.query_selector('div.g-recaptcha')
                or page.query_selector('input[name*="captcha"]')):
                print('CAPTCHA_BLOCKED')
                return

            # Give the page some time to process
            try:
                page.wait_for_load_state('networkidle', timeout=15000)
            except PlaywrightTimeoutError:
                pass

            context.close()
            browser.close()
    except Exception as e:
        print(f'ERROR: Playwright failed - {e}')
        sys.exit(1)

    # ---------- Wait for email ----------
    time.sleep(30)

    # ---------- IMAP ----------
    try:
        imap = imaplib.IMAP4_SSL('imap.gmail.com')
        imap.login(agent_email, agent_app_password)
        imap.select('INBOX')
        status, data = imap.search(None, 'FROM', 'newsapi.org')
        if status != 'OK' or not data or not data[0]:
            print('NO_KEY_FOUND')
            return

        ids = data[0].split()
        if not ids:
            print('NO_KEY_FOUND')
            return
        latest_id = ids[-1]
        status, msg_data = imap.fetch(latest_id, '(RFC822)')
        if status != 'OK':
            print('NO_KEY_FOUND')
            return

        raw_email = msg_data[0][1]
        message = email.message_from_bytes(raw_email)

        # Extract plain‑text body
        body = ''
        if message.is_multipart():
            for part in message.walk():
                if part.get_content_type() == 'text/plain' and 'attachment' not in str(part.get('Content-Disposition')):
                    charset = part.get_content_charset() or 'utf-8'
                    body += part.get_payload(decode=True).decode(charset, errors='replace')
        else:
            charset = message.get_content_charset() or 'utf-8'
            body = message.get_payload(decode=True).decode(charset, errors='replace')

        # Look for API key patterns
        key_regex = re.compile(
            r'(API\s*Key|Your\s*key|Access\s*token|Secret|Token)\s*[:=]\s*([A-Za-z0-9\-_]{20,})',
            re.IGNORECASE)
        match = key_regex.search(body)
        if match:
            print(f'API_KEY_FOUND:{match.group(2)}')
            return

        # Look for a verification URL
        url_match = re.search(r'https?://[^\s\'"]+', body)
        if url_match:
            url = url_match.group(0)
            try:
                requests.get(url, timeout=10)
                print('VERIFICATION_CLICKED_NO_KEY')
                return
            except Exception as e:
                print(f'ERROR: Verification request failed - {e}')
                return

        print('NO_KEY_FOUND')
    except Exception as e:
        print(f'ERROR: IMAP processing failed - {e}')
        sys.exit(1)
    finally:
        try:
            imap.logout()
        except Exception:
            pass

if __name__ == '__main__':
    main()