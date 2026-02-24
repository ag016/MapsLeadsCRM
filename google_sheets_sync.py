import requests
import json
import threading

def sync_lead_to_sheet(lead_data, web_app_url):
    """
    Sends lead data to Google Sheets via Apps Script Web App.
    Run in a separate thread to avoid blocking the UI.
    """
    if not web_app_url:
        return

    def _send():
        try:
            # Prepare payload
            # Ensure all values are strings to avoid JSON serialization issues
            payload = {k: str(v) if v is not None else "" for k, v in lead_data.items()}
            
            headers = {'Content-Type': 'application/json'}
            response = requests.post(web_app_url, data=json.dumps(payload), headers=headers)
            
            if response.status_code == 200:
                print(f"Successfully synced lead {lead_data.get('Phone')} to sheet.")
            else:
                print(f"Failed to sync lead. Status: {response.status_code}, Response: {response.text}")
        except Exception as e:
            print(f"Error syncing to sheet: {e}")

    # Fire and forget
    thread = threading.Thread(target=_send)
    thread.start()

def fetch_interactions_from_sheet(web_app_url):
    """
    Fetches lead data from Google Sheets via Apps Script Web App.
    Returns a list of dictionaries.
    Blocking call (run in main thread or handle accordingly).
    """
    if not web_app_url:
        return []

    try:
        response = requests.get(web_app_url)
        if response.status_code == 200:
            return response.json()
        else:
            print(f"Failed to fetch from sheet. Status: {response.status_code}")
            return []
    except Exception as e:
        print(f"Error fetching from sheet: {e}")
        return []
