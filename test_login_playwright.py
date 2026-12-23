from playwright.sync_api import sync_playwright
import time

def run():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        
        # Navigate to the site
        print("Navigating to site...")
        page.goto("https://aman-pareek-23.github.io/aman-agent-os/")
        
        # Wait for login form
        print("Waiting for login form...")
        page.wait_for_selector('input[type="email"]', timeout=10000)
        
        # Listen for console errors and network responses
        def on_console(msg):
            print(f"Console: {msg.type} - {msg.text}")
        
        def on_response(response):
            if "auth" in response.url:
                print(f"Response: {response.url} - {response.status}")
        
        page.on("console", on_console)
        page.on("response", on_response)
        
        # Fill credentials
        print("Filling credentials...")
        page.fill('input[type="email"]', 'playwright@test.com')
        page.fill('input[type="password"]', 'test123')
        
        # Click login
        print("Clicking login...")
        page.click('button:has-text("Login")')
        
        # Wait for navigation or error
        time.sleep(5)
        
        # Check current URL
        print(f"Current URL: {page.url}")
        
        # Check if we're on dashboard
        try:
            page.wait_for_selector('text=Welcome', timeout=3000)
            print("SUCCESS: Logged in and redirected to dashboard")
        except:
            print("FAILED: Still on login page or error occurred")
            # Take screenshot for debugging
            page.screenshot(path="login_error.png")
            print("Screenshot saved to login_error.png")
        
        browser.close()

if __name__ == "__main__":
    run()