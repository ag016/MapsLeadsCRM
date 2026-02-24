from playwright.sync_api import sync_playwright
import time
import random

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

def find_businesses(location, radius, search_queries):
    """
    Searches for businesses near a location using Playwright.
    Returns a list of dictionaries with info.
    """
    results = []
    
    with sync_playwright() as p:
        # browser = p.chromium.launch(headless=False) # Headless for production
        # Use headless=False for debugging if needed, but standard is True
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )
        page = context.new_page()

        for query_type in search_queries:
            query = f"{query_type} near {location}"
            print(f"Searching for: {query}")
            
            try:
                # Use direct search URL
                import urllib.parse
                encoded_query = urllib.parse.quote(query)
                search_url = f"https://www.google.com/maps/search/{encoded_query}"
                
                page.goto(search_url, timeout=60000)
                
                # Check for consent screen
                try:
                    consent_button = page.query_selector('button[aria-label="Accept all"]')
                    if consent_button:
                        consent_button.click()
                        time.sleep(2)
                    
                    form_consent = page.query_selector('form[action*="consent"] button')
                    if form_consent:
                         form_consent.click()
                         time.sleep(2)
                except:
                    pass

                # Wait for results feed
                try:
                    page.wait_for_selector('div[role="feed"]', timeout=20000)
                except:
                    print(f"No results feed found for {query_type}")
                    continue

                # Scroll to load more results
                feed_selector = 'div[role="feed"]'
                # Scroll more times to load > 20 results
                for _ in range(10):
                    page.hover(feed_selector)
                    page.mouse.wheel(0, 5000)
                    time.sleep(1) # Faster scroll
                
                # Get the result links/cards
                # Subagent found 'a.hfpxzc' is the class for result links
                elements = page.query_selector_all('a.hfpxzc')
                
                # Fallback
                if not elements:
                    elements = page.query_selector_all(f'{feed_selector} div > a')
                
                clean_links = []
                for el in elements:
                    href = el.get_attribute('href')
                    if href and '/maps/place/' in href:
                        if href not in clean_links:
                            clean_links.append(href)
                
                print(f"Found {len(clean_links)} potential results for {query_type}")
                
                limit = 50 
                urls = clean_links[:limit]
                
                for url in urls:
                    try:
                        page.goto(url, timeout=30000)
                        # Wait for detail panel
                        page.wait_for_selector('h1', timeout=15000)
                        
                        name = get_text_safe(page, 'h1')
                        
                        phone = ""
                        website = ""
                        address = ""
                        
                        # Use button checks
                        buttons = page.query_selector_all('button')
                        for btn in buttons:
                            aria = btn.get_attribute('aria-label')
                            if not aria:
                                continue
                            
                            if "phone:" in aria.lower():
                                phone = aria.split(":")[-1].strip()
                            elif "website:" in aria.lower():
                                # Sometimes website is in aria-label or just the button click
                                pass
                        
                        # Website often in 'a' tag with data-item-id="authority"
                        if not website:
                            web_links = page.query_selector_all('a[data-item-id="authority"]')
                            if web_links:
                                website = web_links[0].get_attribute('href')
                        
                        # If phone still empty, look for buttons with specific icon classes or structures
                        if not phone:
                            # Try simple text search in buttons? No, too risky.
                            # Just rely on aria-labels for now as they are most reliable in Maps.
                            pass

                        # Address lookup
                        address_btn = page.query_selector('button[data-item-id="address"]')
                        if address_btn:
                            aria = address_btn.get_attribute('aria-label')
                            if aria and "Address:" in aria:
                                address = aria.replace("Address:", "").strip()
                            else:
                                address = address_btn.inner_text().strip()
                        else:
                            # Fallback: try finding text that looks like an address in the panel?
                            # Or check for aria-label="Address" on any element
                            addr_el = page.query_selector('[aria-label*="Address: "]')
                            if addr_el:
                                address = addr_el.get_attribute('aria-label').replace("Address:", "").strip()
                            else:
                                address = location # Final fallback using search query
                        
                        # If phone still empty, look for buttons with specific icon classes or structures
                        if not phone:
                            pass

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
                page.screenshot(path=f"error_top_{query_type.replace(' ', '_')}.png")
                
        browser.close()
        
    return results

import math
import re

def parse_coords_from_url(url):
    """
    Extracts lat, lng from a Google Maps URL.
    Patterns:
    1. @lat,lng,z
    2. !3dlat!4dlng
    """
    if not url:
        return None
    
    # Try @lat,lng pattern
    match = re.search(r'@(-?\d+\.\d+),(-?\d+\.\d+)', url)
    if match:
        return float(match.group(1)), float(match.group(2))
        
    # Try data param pattern !3d...!4d...
    # checking for !3d and !4d
    try:
        if '!3d' in url and '!4d' in url:
            lat = float(url.split('!3d')[1].split('!')[0])
            lng = float(url.split('!4d')[1].split('!')[0].split('?')[0])
            return lat, lng
    except:
        pass
        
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
    
    # Radius of earth in meters
    R = 6371000
    
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    
    a = math.sin(delta_phi / 2.0) ** 2 + \
        math.cos(phi1) * math.cos(phi2) * \
        math.sin(delta_lambda / 2.0) ** 2
    
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    
    return R * c

def find_businesses(location, radius, search_queries):
    """
    Searches for businesses near a location using Playwright.
    Returns a list of dictionaries with info.
    radius: in meters
    """
    results = []
    
    with sync_playwright() as p:
        # browser = p.chromium.launch(headless=False) # Headless for production
        # Use headless=False for debugging if needed, but standard is True
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )
        page = context.new_page()

        for query_type in search_queries:
            query = f"{query_type} near {location}"
            print(f"Searching for: {query}")
            
            try:
                # Use direct search URL
                import urllib.parse
                encoded_query = urllib.parse.quote(query)
                search_url = f"https://www.google.com/maps/search/{encoded_query}"
                
                page.goto(search_url, timeout=60000)
                
                # Check for consent screen
                try:
                    consent_button = page.query_selector('button[aria-label="Accept all"]')
                    if consent_button:
                        consent_button.click()
                        time.sleep(2)
                    
                    form_consent = page.query_selector('form[action*="consent"] button')
                    if form_consent:
                         form_consent.click()
                         time.sleep(2)
                except:
                    pass

                # Wait for results feed
                try:
                    page.wait_for_selector('div[role="feed"]', timeout=20000)
                except:
                    print(f"No results feed found for {query_type}")
                    continue

                # Get the map center coordinates from the URL after page load
                # This represents the "center" of our search area
                search_center_coords = parse_coords_from_url(page.url)
                print(f"Search Center Coords: {search_center_coords}")

                # ---------------------------------------------------------
                # NEW STRATEGY: Improve Scrolling & Handle Distance Safely
                # ---------------------------------------------------------
                # Scroll repeatedly using wheel and waiting for new items
                feed_selector = 'div[role="feed"]'
                page.hover(feed_selector)
                
                previous_count = 0
                retries = 0
                
                while retries < 5:
                    page.mouse.wheel(0, 10000)
                    time.sleep(2)
                    
                    elements = page.query_selector_all('a.hfpxzc')
                    current_count = len(elements)
                    
                    if current_count == previous_count:
                        retries += 1
                    else:
                        retries = 0
                        previous_count = current_count
                        
                    if current_count >= 120: # Cap to prevent infinite scrolling
                        break
                        
                # Fallback if no specific links found
                if not elements:
                    elements = page.query_selector_all(f'{feed_selector} div > a')
                
                clean_links = []
                for el in elements:
                    href = el.get_attribute('href')
                    if href and '/maps/place/' in href:
                        if href not in clean_links:
                            clean_links.append(href)
                
                print(f"Found {len(clean_links)} potential results for {query_type}")
                
                # Debug logging to file
                try:
                    with open("debug_search.log", "a") as f:
                        f.write(f"\n--- Search: {query} -- Radius: {radius}m ---\n")
                        f.write(f"URL Center (Before): {search_center_coords}\n")
                except: pass

                # Calculate Center from Results (Centroid) as URL center can lag
                valid_coords = []
                for link in clean_links:
                    c = parse_coords_from_url(link)
                    if c:
                        valid_coords.append(c)
                
                if valid_coords:
                    import statistics
                    avg_lat = statistics.mean([c[0] for c in valid_coords])
                    avg_lng = statistics.mean([c[1] for c in valid_coords])
                    effective_center = (avg_lat, avg_lng)
                    print(f"Calculated Centroid from {len(valid_coords)} results: {effective_center}")
                else:
                    effective_center = search_center_coords # Fallback to URL
                
                # Filter by distance using Effective Center
                filtered_links = []
                
                # Apply a safe buffer (e.g. +30%) because Google clusters results and true center varies map-to-map
                safe_radius = radius * 1.3 
                
                for link in clean_links:
                    link_coords = parse_coords_from_url(link)
                    
                    keep = True
                    dist = -1
                    
                    if effective_center and link_coords:
                        dist = haversine_distance(effective_center, link_coords)
                        if dist > safe_radius:
                            keep = False
                    
                    try:
                        with open("debug_search.log", "a") as f:
                            f.write(f"Link: {link[:50]}... | Coords: {link_coords} | Dist: {dist:.1f}m | Keep: {keep}\n")
                    except: pass
                    
                    if keep:
                        filtered_links.append(link)

                # If distance filter accidentally removed almost everything, fallback to returning all clean links
                if len(filtered_links) <= 2 and len(clean_links) > 2:
                    print(f"Warning: strict distance radius removed too many results. Falling back to all {len(clean_links)} found.")
                    filtered_links = clean_links
                    
                print(f"Filtered to {len(filtered_links)} results resolving within radius")
                
                limit = 50 
                urls = filtered_links[:limit]
                
                for url in urls:
                    try:
                        page.goto(url, timeout=30000)
                        # Wait for detail panel
                        page.wait_for_selector('h1', timeout=15000)
                        
                        name = get_text_safe(page, 'h1')
                        
                        phone = ""
                        website = ""
                        address = ""
                        
                        # Use button checks
                        buttons = page.query_selector_all('button')
                        for btn in buttons:
                            aria = btn.get_attribute('aria-label')
                            if not aria:
                                continue
                            
                            if "phone:" in aria.lower():
                                phone = aria.split(":")[-1].strip()
                            elif "website:" in aria.lower():
                                # Sometimes website is in aria-label or just the button click
                                pass
                        
                        # Website often in 'a' tag with data-item-id="authority"
                        if not website:
                            web_links = page.query_selector_all('a[data-item-id="authority"]')
                            if web_links:
                                website = web_links[0].get_attribute('href')
                        
                        # Address lookup
                        address_btn = page.query_selector('button[data-item-id="address"]')
                        if address_btn:
                            aria = address_btn.get_attribute('aria-label')
                            if aria and "Address:" in aria:
                                address = aria.replace("Address:", "").strip()
                            else:
                                address = address_btn.inner_text().strip()
                        else:
                            # Fallback
                            addr_el = page.query_selector('[aria-label*="Address: "]')
                            if addr_el:
                                address = addr_el.get_attribute('aria-label').replace("Address:", "").strip()
                            else:
                                address = location # Final fallback using search query
                        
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
    # Test run
    print(find_businesses("Austin, TX", 5, ["Dentist"]))
