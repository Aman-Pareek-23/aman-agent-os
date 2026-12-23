from playwright.sync_api import sync_playwright

def run():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        
        # Navigate to the site
        page.goto("https://aman-pareek-23.github.io/aman-agent-os/")
        
        # Wait for login form
        page.wait_for_selector('input[type="text"]')
        
        # Fill credentials
        page.fill('input[type="text"]', 'testuser')
        page.fill('input[type="password"]', 'password123')
        
        # Listen for console errors and network responses
        page.on("console", lambda msg: print(f"Console: {msg.text}"))
        page.on("response", lambda response: print(f"Response: {response.url} - {response.status}") if "login" in response.url else None)
        
        # Click login
        page.click('button:has-text("Login")')
        
        # Wait for potential error message
        try:
            page.wait_for_selector('.error-message', timeout=5000)
            print("Error message found: " + page.inner_text('.error-message'))
        except:
            print("No error message found within timeout")
            
        browser.close()

run()
