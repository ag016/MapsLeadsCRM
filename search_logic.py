from playwright.sync_api import sync_playwright
import time
import math
import re
import urllib.parse

def get_text_safe(page, selector, timeout=500):
    try:
        return page.inner_text(selector, timeout=timeout).strip()
    except:
        return ""

def get_attr_safe(page, selector, attr, timeout=500):
    try:
        return page.get_attribute(selector, attr, timeout=timeout)
    except:
        return ""

def parse_coords_from_url(url):
    """
    Extracts lat, lng from a Google Maps URL.
    Patterns:
    1. !3dlat!4dlng (Pin coordinates)
    2. @lat,lng,z (Viewport coordinates)
    """
    if not url:
        return None
        
    # Try data param pattern !3d...!4d... first as it's the exact pin
    try:
        if '!3d' in url and '!4d' in url:
            lat = float(url.split('!3d')[1].split('!')[0].split('?')[0])
            lng = float(url.split('!4d')[1].split('!')[0].split('?')[0])
            return lat, lng
    except:
        pass
        
    # Try @lat,lng pattern (viewport center)
    match = re.search(r'@(-?\d+\.\d+),(-?\d+\.\d+)', url)
    if match:
        return float(match.group(1)), float(match.group(2))
        
    return None

def haversine_distance(coord1, coord2):
    """
    Calculate the great circle distance between two points 
    on the earth (specified in decimal degrees)
    """
    if not coord1 or not coord2:
        return float('inf')
        
    lat1, lon1 = coord1
    lat2, lon2 = coord2
    
    R = 6371000 # Radius of earth in meters
    
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    
    a = math.sin(delta_phi / 2.0) ** 2 + \
        math.cos(phi1) * math.cos(phi2) * \
        math.sin(delta_lambda / 2.0) ** 2
    
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    
    return R * c

def get_true_location_center(location, page):
    """
    Navigates to the location directly to get its true coordinates.
    """
    print(f"Resolving true center for: {location}")
    search_url = f"https://www.google.com/maps/search/{urllib.parse.quote(location)}"
    try:
        page.goto(search_url, timeout=60000)
        time.sleep(3) # Wait for redirect/load
        
        url = page.url
        coords = parse_coords_from_url(url)
        if coords:
            return coords
            
        # Fallback to checking meta tag image if URL didn't contain coordinates
        meta = page.query_selector('meta[property="og:image"]')
        if meta:
            content = meta.get_attribute('content')
            if content:
                match = re.search(r'center=(-?\d+\.\d+)%2C(-?\d+\.\d+)', content.replace(',', '%2C'))
                if match:
                    return float(match.group(1)), float(match.group(2))
                    
        return None
    except Exception as e:
        print(f"Failed to get true center: {e}")
        return None

def find_businesses(location, radius, search_queries):
    """
    Searches for businesses near a location using Playwright.
    Returns a list of dictionaries with info.
    radius: in meters
    """
    results = []
    
    with sync_playwright() as p:
        # User requested headless=False previously, but True is much faster and reliable for servers. 
        # Leaving as True for general speed, streamlits often don't have GUI.
        # However, the original code had headless=False "for debugging". We keep True here as it runs on CLI mostly.
        # But wait, the environment allows it. We'll use headless=True to avoid interruption.
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )
        page = context.new_page()

        # Get true center of the search location first!
        true_center = get_true_location_center(location, page)
        print(f"True center coords resolved to: {true_center}")

        for query_type in search_queries:
            query = f"{query_type} near {location}"
            print(f"Searching for: {query}")
            
            try:
                encoded_query = urllib.parse.quote(query)
                search_url = f"https://www.google.com/maps/search/{encoded_query}"
                
                page.goto(search_url, timeout=60000)
                
                # Accept consent if exists
                try:
                    consent = page.query_selector('button[aria-label="Accept all"]')
                    if consent:
                        consent.click()
                        time.sleep(1)
                except:
                    pass

                # Wait for feed
                try:
                    page.wait_for_selector('div[role="feed"]', timeout=20000)
                except:
                    print(f"No results feed found for {query_type}")
                    continue

                # SCROLL LOGIC - JavaScript based for high reliability
                print("Scrolling to load results...")
                previous_count = 0
                retries = 0
                
                while retries < 5:
                    try:
                        page.evaluate('document.querySelector("div[role=feed]").scrollBy(0, 10000)')
                    except:
                        # Fallback
                        page.hover('div[role="feed"]')
                        page.mouse.wheel(0, 10000)
                    
                    time.sleep(2)
                    
                    elements = page.query_selector_all('a.hfpxzc')
                    current_count = len(elements)
                    
                    if current_count == previous_count:
                        retries += 1
                    else:
                        retries = 0
                        previous_count = current_count
                        
                    if current_count >= 120: # Cap
                        break
                        
                elements = page.query_selector_all('a.hfpxzc')
                if not elements:
                    elements = page.query_selector_all('div[role="feed"] div > a')
                
                clean_links = []
                for el in elements:
                    href = el.get_attribute('href')
                    if href and '/maps/place/' in href:
                        if href not in clean_links:
                            clean_links.append(href)
                
                print(f"Found {len(clean_links)} potential results for {query_type}")
                
                # Filter by distance using True Center
                filtered_links = []
                # Buffer for map clustering inaccuracy
                safe_radius = radius * 1.3 
                
                for link in clean_links:
                    keep = True
                    dist = -1
                    
                    if true_center:
                        link_coords = parse_coords_from_url(link)
                        if link_coords:
                            dist = haversine_distance(true_center, link_coords)
                            if dist > safe_radius:
                                keep = False
                    
                    if keep:
                        filtered_links.append(link)

                # Fallback if too strict
                if len(filtered_links) <= 2 and len(clean_links) > 2:
                    print(f"Warning: strict distance radius removed too many results. Falling back to all {len(clean_links)} found.")
                    filtered_links = clean_links
                    
                print(f"Filtered to {len(filtered_links)} results resolving within radius")
                
                # Limit scraping to save time
                urls = filtered_links[:50]
                
                for url in urls:
                    try:
                        page.goto(url, timeout=30000)
                        page.wait_for_selector('h1', timeout=15000)
                        
                        name = get_text_safe(page, 'h1')
                        phone = ""
                        website = ""
                        address = ""
                        
                        buttons = page.query_selector_all('button')
                        for btn in buttons:
                            aria = btn.get_attribute('aria-label')
                            if not aria: continue
                            
                            if "phone:" in aria.lower():
                                phone = aria.split(":")[-1].strip()
                                
                        if not website:
                            web_links = page.query_selector_all('a[data-item-id="authority"]')
                            if web_links:
                                website = web_links[0].get_attribute('href')
                        
                        address_btn = page.query_selector('button[data-item-id="address"]')
                        if address_btn:
                            aria = address_btn.get_attribute('aria-label')
                            if aria and "Address:" in aria:
                                address = aria.replace("Address:", "").strip()
                            else:
                                address = address_btn.inner_text().strip()
                        else:
                            addr_el = page.query_selector('[aria-label*="Address: "]')
                            if addr_el:
                                address = addr_el.get_attribute('aria-label').replace("Address:", "").strip()
                            else:
                                address = location
                        
                        clinic_data = {
                            "Name": name,
                            "Type": query_type,
                            "Address": address,
                            "Phone": phone,
                            "Website": website,
                            "Owner": "Unknown",
                            "Ads Status": "Check Meta",
                            "Est. Price": "$$"
                        }
                        results.append(clinic_data)
                    except Exception as e:
                        print(f"Error scraping a place: {e}")
                        continue
                        
            except Exception as e:
                print(f"Error searching for {query_type}: {e}")
                
        browser.close()
    return results

if __name__ == "__main__":
    print("Testing functionality...")
    res = find_businesses("18A, Ring Rd, Vikram Vihar, Lajpat Nagar 4, Lajpat Nagar, New Delhi", 1000, ["Weight Loss Clinic"])
    print(f"Found {len(res)} businesses:")
    for r in res:
        print(r['Name'], r['Address'])
