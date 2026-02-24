import streamlit as st
import pandas as pd
import datetime
import urllib.parse
import re
from search_logic import find_businesses
from enrichment_logic import get_owner_name, check_meta_ads, get_instagram_handle, detect_premium_status
from google_sheets_sync import sync_lead_to_sheet, fetch_interactions_from_sheet

# HARDCODE YOUR GOOGLE APPS SCRIPT WEB APP URL HERE
G_SHEET_URL = "https://script.google.com/macros/s/AKfycbxhdC0Qi-x-cx7K2Cp3z597ajdLATDnuWoevckbVrE6VzDgH0ACWQ8Df2PBqVtxOj6T6A/exec"

st.set_page_config(page_title="Clinic Lead Generator", layout="wide")

import os
@st.cache_resource
def install_playwright():
    os.system("playwright install chromium")
    os.system("playwright install-deps chromium")
install_playwright()

def generate_wa_link(phone, owner_name, clinic_name):
    if not phone or pd.isna(phone):
        return None
    clean_phone = re.sub(r'\D', '', str(phone))
    if not clean_phone:
        return None
        
    # Remove leading zero if present
    if clean_phone.startswith('0'):
        clean_phone = clean_phone[1:]
        
    if len(clean_phone) == 10:
        clean_phone = "91" + clean_phone
        
    owner = str(owner_name).strip() if pd.notna(owner_name) else ""
    if owner.lower() == "not found" or not owner:
        last_name = ""
    else:
        last_name = owner.split()[-1]
        
    if last_name:
        greeting = f"Hi Dr. {last_name}"
    else:
        greeting = f"Hi"
        
    msg = f"""{greeting} — Vishrut from Thought Bistro here.

Many premium clinics either get no meaningful patient inquiries from ads, or spend time filtering through low-intent leads that don’t convert.

For clinics where this is a good fit, we let them place ads in partnership with our channel, giving access to a shared HNI/UHNI customer data pool. Based on your practice, this felt relevant to reach out.

We offer a 7-day 100% money-back guarantee if lead quality doesn’t improve.

Open to a quick 5-min call?"""
    
    encoded_msg = urllib.parse.quote(msg)
    return f"https://api.whatsapp.com/send?phone={clean_phone}&text={encoded_msg}"

st.title("🏥 Clinic Lead Generator")
st.markdown("Find clinics, enrich data, and manage your outreach — all in one place.")

# ──────────────────────────────────────────────
# SIDEBAR
# ──────────────────────────────────────────────
with st.sidebar:
    st.header("🔎 Search Parameters")
    location = st.text_input("Location", placeholder="e.g. Austin, TX")
    
    radius_options = [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 1500, 2000, 2500, 3000, 3500, 4000, 4500, 5000]
    radius = st.select_slider("Radius (meters)", options=radius_options, value=1000)

    selected_types = st.multiselect(
        "Clinic Types",
        ["Dentist", "Dermatologist", "Chiropractor", "Physiotherapist", "Psychologist", "Weight Loss", "Med Spa"],
        default=["Dentist"]
    )
    custom_types = st.text_input("Other (comma separated)", placeholder="e.g. Orthodontist, ENT")
    
    clinic_types = selected_types
    if custom_types:
        extras = [t.strip() for t in custom_types.split(',') if t.strip()]
        clinic_types.extend(extras)

    st.caption("⏱ Uses browser automation. May take 1-2 mins.")

    # ── Data Sync ──
    if G_SHEET_URL:
        st.markdown("---")
        if st.button("🔄 Reload CRM from Sheet", use_container_width=True):
            # Only clear interactions & CRM cache. Preserve leads_data!
            if 'interactions' in st.session_state:
                del st.session_state['interactions']
            if 'crm_data_frozen' in st.session_state:
                del st.session_state['crm_data_frozen']
            st.rerun()

    st.markdown("---")
    show_scripts = st.toggle("📜 Show Sales Scripts", value=False)


# ──────────────────────────────────────────────
# INITIALIZE DATA (runs once on startup)
# ──────────────────────────────────────────────
if 'interactions' not in st.session_state:
    st.session_state['interactions'] = {}
    if G_SHEET_URL:
        with st.spinner("Syncing with Google Sheets..."):
            sheet_data = fetch_interactions_from_sheet(G_SHEET_URL)
            for item in sheet_data:
                phone = str(item.get('Phone'))
                if phone:
                    st.session_state['interactions'][phone] = item

interactions = st.session_state['interactions']

# Build CRM cache immediately after interactions are ready
if 'crm_data_frozen' not in st.session_state and interactions:
    crm_data = list(interactions.values())
    crm_frozen = pd.DataFrame(crm_data)
    for col in ['Notes', 'Lead Owner', 'Owner', 'Phone', 'Name']:
        if col not in crm_frozen.columns:
            crm_frozen[col] = ""
    if not crm_frozen.empty:
        crm_frozen['Notes'] = crm_frozen['Notes'].fillna("").astype(str)
        crm_frozen['Lead Owner'] = crm_frozen['Lead Owner'].fillna("").astype(str)
        crm_frozen['Owner'] = crm_frozen['Owner'].fillna("").astype(str)
        
        if 'WhatsApp' not in crm_frozen.columns:
            crm_frozen['WhatsApp'] = crm_frozen.apply(lambda row: generate_wa_link(row.get('Phone'), row.get('Owner'), row.get('Name')), axis=1)
            
        cols = ['WhatsApp'] + [c for c in crm_frozen.columns if c != 'WhatsApp']
        crm_frozen = crm_frozen[cols]
        
    st.session_state['crm_data_frozen'] = crm_frozen

# ──────────────────────────────────────────────
# LAYOUT: Main Content + Optional Scripts Panel
# ──────────────────────────────────────────────
if show_scripts:
    main_col, script_col = st.columns([3, 1])
else:
    main_col = st.container()
    script_col = None

status_options = ["⚪ New", "📞 Contacted", "🟢 Interested", "🔴 Not Interested", "🟡 Follow Up", "🏆 Closed"]

with main_col:
    tabs = st.tabs(["🔍 Lead Search", "✅ My CRM"])

# ──────────────────────────────────────────────
# TAB 1: LEAD SEARCH
# ──────────────────────────────────────────────
with tabs[0]:
    if st.button("🔍 Find Leads", use_container_width=True, type="primary"):
        if not location:
            st.error("Please enter a location.")
        elif not clinic_types:
             st.error("Please select or enter at least one clinic type.")
        else:
            with st.spinner(f"Searching for {', '.join(clinic_types)} near {location}..."):
                results = find_businesses(location, radius, clinic_types)
                
                if not results:
                    st.warning("No clinics found. Try a different location or type.")
                else:
                    progress_bar = st.progress(0)
                    st.info(f"Found {len(results)} clinics. Enriching data...")
                    
                    for i, clinic in enumerate(results):
                        handle = None
                        text_content = ""
                        
                        if clinic.get('Website'):
                            owner, text_content = get_owner_name(clinic['Website'])
                            clinic['Owner'] = owner if owner else "Not Found"
                            handle = get_instagram_handle(clinic['Website'])
                        
                        clinic['Tier'] = detect_premium_status(text_content) if text_content else "Standard"
                        clinic['Ads Status'] = check_meta_ads(clinic['Name'], handle)
                        progress_bar.progress((i + 1) / len(results))
                    
                    df = pd.DataFrame(results)

                    # Apply saved interactions to the new search results
                    def get_status(row):
                        phone = str(row.get('Phone', ''))
                        return interactions.get(phone, {}).get('Status', '⚪ New')
                    def get_notes(row):
                        phone = str(row.get('Phone', ''))
                        return interactions.get(phone, {}).get('Notes', '')
                    def get_lead_owner(row):
                        phone = str(row.get('Phone', ''))
                        return interactions.get(phone, {}).get('Lead Owner', '')
                    def get_owner(row):
                        phone = str(row.get('Phone', ''))
                        saved = interactions.get(phone, {}).get('Owner', '')
                        return saved if saved else row.get('Owner', '')

                    df['Status'] = df.apply(get_status, axis=1)
                    df['Notes'] = df.apply(get_notes, axis=1)
                    df['Lead Owner'] = df.apply(get_lead_owner, axis=1)
                    df['Owner'] = df.apply(get_owner, axis=1)
                    df['WhatsApp'] = df.apply(lambda row: generate_wa_link(row.get('Phone'), row.get('Owner'), row.get('Name')), axis=1)
                    
                    # Sort: Premium first
                    df['Tier_Rank'] = df['Tier'].apply(lambda x: 1 if isinstance(x, str) and 'Premium' in x else 0)
                    df = df.sort_values(by='Tier_Rank', ascending=False).drop(columns=['Tier_Rank'])
                    
                    # Reorder columns
                    desired_cols = ["WhatsApp", "Name", "Phone", "Type", "Tier", "Owner", "Lead Owner", "Status", "Notes", "Website", "Ads Status", "Address"]
                    df = df[[c for c in desired_cols if c in df.columns]]
                    
                    st.session_state['leads_data'] = df
                    st.rerun()

    # Display Results from Session State
    if 'leads_data' in st.session_state and st.session_state['leads_data'] is not None:
        df = st.session_state['leads_data']
        st.success(f"✅ {len(df)} clinics loaded from search.")

        # Callback for lead edits
        def handle_leadedits():
            changes = st.session_state.get("data_editor", {})
            edited_rows = changes.get("edited_rows", {})
            
            for idx, updates in edited_rows.items():
                idx = int(idx)
                original_row = st.session_state['leads_data'].iloc[idx].to_dict()
                updated_row = original_row.copy()
                updated_row.update(updates)
                
                phone = str(updated_row.get('Phone', ''))
                if phone:
                    for k, v in updated_row.items():
                        if pd.isna(v): updated_row[k] = ""
                        else: updated_row[k] = str(v)
                    st.session_state['interactions'][phone] = updated_row
                    if G_SHEET_URL:
                        sync_lead_to_sheet(updated_row, G_SHEET_URL)
            
            if edited_rows:
                st.toast("✅ Changes saved to Google Sheet!")

        st.data_editor(
            st.session_state['leads_data'], 
            use_container_width=True,
            column_config={
                "WhatsApp": st.column_config.LinkColumn("WhatsApp", display_text="Message"),
                "Website": st.column_config.LinkColumn("Website"),
                "Ads Status": st.column_config.LinkColumn("Ads Status", display_text="Check Ads"),
                "Status": st.column_config.SelectboxColumn("Status", options=status_options, required=True, width=180),
                "Notes": st.column_config.TextColumn("Notes", width="large"),
                "Lead Owner": st.column_config.TextColumn("Lead Owner", width="medium"),
                "Owner": st.column_config.TextColumn("Owner (Editable)", width="medium")
            },
            key="data_editor",
            num_rows="dynamic",
            on_change=handle_leadedits
        )
        
        # Download button
        csv = df.to_csv(index=False).encode('utf-8')
        st.download_button("⬇️ Download CSV", csv, "leads.csv", "text/csv", key='download-csv')

# ──────────────────────────────────────────────
# TAB 2: MY CRM
# ──────────────────────────────────────────────
with tabs[1]:
    st.header("🗂️ My CRM")
    
    if 'crm_data_frozen' not in st.session_state or st.session_state['crm_data_frozen'].empty:
        st.info("No interactions logged yet. Search for leads and update their status to see them here, or click **Reload CRM from Sheet** in the sidebar.")
    else:
        crm_df = st.session_state['crm_data_frozen']
        st.success(f"📋 {len(crm_df)} leads in your CRM.")

        # Callback for CRM edits
        def handle_crm_edits():
            changes = st.session_state.get("crm_editor", {})
            edited_rows = changes.get("edited_rows", {})
            frozen_df = st.session_state['crm_data_frozen']
            
            for idx, updates in edited_rows.items():
                idx = int(idx)
                if idx in frozen_df.index:
                    original_row = frozen_df.loc[idx].to_dict()
                    updated_row = original_row.copy()
                    updated_row.update(updates)
                    
                    phone = str(updated_row.get('Phone', ''))
                    if phone:
                        for k, v in updated_row.items():
                            if pd.isna(v): updated_row[k] = ""
                            else: updated_row[k] = str(v)
                        st.session_state['interactions'][phone] = updated_row
                        if G_SHEET_URL:
                            sync_lead_to_sheet(updated_row, G_SHEET_URL)
            
            if edited_rows:
                st.toast("✅ CRM Updated!")

        st.data_editor(
            crm_df,
            use_container_width=True,
            column_config={
                "WhatsApp": st.column_config.LinkColumn("WhatsApp", display_text="Message"),
                "Website": st.column_config.LinkColumn("Website"),
                "Ads Status": st.column_config.LinkColumn("Ads Status", display_text="Check Ads"),
                "Status": st.column_config.SelectboxColumn("Status", options=status_options, required=True, width=180),
                "Notes": st.column_config.TextColumn("Notes", width="large"),
                "Lead Owner": st.column_config.TextColumn("Lead Owner", width="medium"),
                "Owner": st.column_config.TextColumn("Owner (Editable)", width="medium")
            },
            key="crm_editor",
            num_rows="dynamic",
            on_change=handle_crm_edits
        )

# ──────────────────────────────────────────────
# RIGHT PANEL: SALES SCRIPTS (when toggled)
# ──────────────────────────────────────────────
if script_col:
    with script_col:
        scripts_container = st.container(height=700)
        with scripts_container:
            st.markdown("### 📞 Cold Call: DOCTOR")
            
            st.markdown("**🔹 Opening**")
            st.info("**You:** Hi Dr. ___, this is Vishrut from Thought Bistro.\n\nI’m calling because, based on your practice and how you’re positioned, this is something that usually works well for clinics like yours. Just wanted to check — is now a bad time to talk?")
            
            st.warning("**If yes / they have a minute:**")
            st.info("**You:** Thanks — I’ll be quick.\n\nMany premium clinics tell us they either get no meaningful patient inquiries from ads, or end up filtering through poorly qualified leads that drain front-desk time without converting.")
            
            st.markdown("**🔹 The Pitch**")
            st.success("**You:** When it’s a good fit, we work with a small number of clinics and let them connect their ads to our channel, so they benefit from shared data across similar premium clinics and attract higher-intent, HNI patients.")
            
            st.caption("*(Pause)*")
            
            st.markdown("**🔹 Call to Action**")
            st.info("**You:** If this sounds relevant, we usually start with a short 5-minute call just to see if there’s a fit at all. Would it be okay to schedule that?")

            st.markdown("---")
            
            st.markdown("### 🛡️ Cold Call: GATEKEEPER")
            
            st.markdown("**🔹 Opening**")
            st.info("**You:** Hi — this is Vishrut from Thought Bistro.\n\nI’m calling regarding a lead quality issue related to Dr. ___’s ads. Could you help me with the best way to reach them?")

            st.warning("**If asked what it’s about:**")
            st.info("**You:** We help premium clinics reduce poorly qualified ad inquiries by connecting their ads to a partner channel that brings in more serious patients.")

            st.warning("**If doctor is busy:**")
            st.info("**You:** Of course — I expected that. Is there a better time, or would it make sense to schedule a short 5-minute call later this week?")

            st.warning("**If asked whether we’re an ad agency:**")
            st.info("**You:** No — we’re not an agency. Clinics usually already have one. We just act as the partner channel their ads connect to.")

            st.warning("**If blocked:**")
            st.info("**You:** Got it — thanks for letting me know. If this becomes relevant later, what’s the best way to reconnect?")

            st.markdown("---")
            st.markdown("### 💬 WhatsApp Messages")
            st.caption("Click copy icon to copy.")
            
            st.markdown("**A) Cold — Safest**")
            st.code("""Hi {{Name}}, this is {{Your Name}} from Thought Bistro.
We are a data company & work with clinics to improve the quality of patients coming from Meta ads.
Quick question — are you currently running ads?""", language='text')

            st.markdown("**A) Cold — Bolder**")
            st.code("""Hi {{Name}}, {{Your Name}} here from Thought Bistro.
We are a data company that helps clinics stop wasting ad spend on low-intent leads by improving who Meta shows their ads to.
Are ads something you're running right now?""", language='text')

            st.markdown("**B) Form fill — Clean**")
            st.code("""Hi {{Name}}, this is {{Your Name}} from Thought Bistro — you recently filled out a form about improving ad performance.
Just wanted to check: are you currently running Meta ads for your clinic?""", language='text')

            st.markdown("**B) Form fill — Value-led**")
            st.code("""Hi {{Name}}, {{Your Name}} from Thought Bistro here.
You reached out about improving lead quality from ads — before I explain anything, are you currently running Meta ads?""", language='text')

