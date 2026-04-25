import requests
from bs4 import BeautifulSoup
import urllib.parse
import urllib3

# Disable SSL warnings
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

def test_naver_fetch():
    # Final Attempt: Search via non-AJAX endpoint or less restricted area
    # Or just use the RSS feed if Naver has one (they deprecated most)
    # Let's try "News Search" but with a different User Agent or logic
    
    # Try fetching a specific breaking news list which is often static HTML
    # "Flash News" list
    url = "https://news.naver.com/main/list.naver?mode=LSD&mid=sec&sid1=106" # 106 is Entertain
    
    print(f"Testing URL: {url}")
    
    headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
    }
    
    try:
        response = requests.get(url, headers=headers, timeout=10, verify=False)
        print(f"Status Code: {response.status_code}")
        
        if response.status_code == 200:
            soup = BeautifulSoup(response.text, 'lxml')
            
            # This page usually has a simple structure
            # .type06_headline li, .type06 li
            items = soup.select('.type06_headline li, .type06 li')
            print(f"Found {len(items)} items")
            
            if items:
                for item in items[:3]:
                    a_tag = item.select_one('dt:not(.photo) a') or item.select_one('a')
                    if a_tag:
                         print(f"Title: {a_tag.get_text(strip=True)}")
                         print(f"Link: {a_tag['href']}")
            else:
                print("No items found. Saving HTML...")
                with open("naver_list_debug.html", "w", encoding="utf-8") as f:
                    f.write(response.text)

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    test_naver_fetch()
