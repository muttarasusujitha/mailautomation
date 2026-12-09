#!/usr/bin/env python3
"""Convert trainer_profile_leads to trainer_profiles.

This script takes the 205 leads found by search engines and converts them
into usable trainer profiles.
"""
import pymongo
from datetime import datetime
import re

# Connect to MongoDB
client = pymongo.MongoClient("mongodb://mongo:27017")
db = client.trainersync

def clean_name(raw_name):
    """Clean trainer name from search result."""
    # Remove "Linkedin ", "LinkedIn ", etc.
    name = re.sub(r'^(Linkedin|LinkedIn)\s+', '', raw_name)
    # Remove trailing " - LinkedIn"
    name = re.sub(r'\s*-\s*LinkedIn.*$', '', name, flags=re.IGNORECASE)
    # Remove extra titles at end
    name = re.sub(r'\s*-\s*.*$', '', name)
    return name.strip()

def extract_domains_from_name(name):
    """Extract skill domains from trainer name/title."""
    domains = []
    keywords = {
        "DevOps": ["devops", "dev ops"],
        "AWS": ["aws", "amazon web services"],
        "Azure": ["azure", "microsoft azure"],
        "Docker": ["docker", "container"],
        "Kubernetes": ["kubernetes", "k8s"],
        "Python": ["python"],
        "Java": ["java"],
        "Agile": ["agile", "scrum"],
        "Cloud": ["cloud"],
        "CI/CD": ["ci/cd", "jenkins", "gitlab"],
    }
    
    name_lower = name.lower()
    for domain, terms in keywords.items():
        if any(term in name_lower for term in terms):
            domains.append(domain)
    
    return domains if domains else ["General IT"]

def main():
    print("=" * 60)
    print("CONVERTING TRAINER PROFILE LEADS TO PROFILES")
    print("=" * 60)
    
    # Get all leads
    leads_collection = db.trainer_profile_leads
    profiles_collection = db.trainer_profiles
    
    total_leads = leads_collection.count_documents({})
    print(f"\nTotal leads in database: {total_leads}")
    
    if total_leads == 0:
        print("❌ No leads found. Run a search first!")
        return
    
    # Process each lead
    converted = 0
    skipped = 0
    errors = 0
    
    for lead in leads_collection.find({}):
        try:
            linkedin_url = lead.get("linkedin_url", "")
            if not linkedin_url:
                skipped += 1
                continue
            
            # Check if already exists
            existing = profiles_collection.find_one({"linkedin_url": linkedin_url})
            if existing:
                skipped += 1
                continue
            
            # Clean and extract data
            raw_name = lead.get("name", lead.get("raw_name", "Unknown"))
            clean_name_str = clean_name(raw_name)
            domains = extract_domains_from_name(raw_name)
            
            # Create profile
            profile = {
                "name": clean_name_str,
                "linkedin_url": linkedin_url,
                "raw_name": raw_name,
                "domains": domains,
                "source": "linkedin_search",
                "search_engine": lead.get("source", "unknown"),
                "status": "lead",
                "enriched": False,
                "needs_enrichment": True,
                "created_at": lead.get("created_at", datetime.utcnow()),
                "updated_at": datetime.utcnow()
            }
            
            # Insert
            profiles_collection.insert_one(profile)
            converted += 1
            
            if converted % 10 == 0:
                print(f"  Converted {converted} profiles...")
        
        except Exception as e:
            errors += 1
            print(f"  ❌ Error processing lead: {e}")
    
    print(f"\n" + "=" * 60)
    print(f"✅ CONVERSION COMPLETE")
    print(f"=" * 60)
    print(f"Total leads: {total_leads}")
    print(f"Converted: {converted}")
    print(f"Skipped (duplicates): {skipped}")
    print(f"Errors: {errors}")
    print(f"\nProfiles now available: {profiles_collection.count_documents({})}")
    
    # Show sample
    print(f"\n" + "=" * 60)
    print("SAMPLE DEVOPS TRAINERS:")
    print("=" * 60)
    
    devops_profiles = profiles_collection.find(
        {"domains": "DevOps"}
    ).limit(10)
    
    for i, profile in enumerate(devops_profiles, 1):
        print(f"{i}. {profile['name']}")
        print(f"   Domains: {', '.join(profile['domains'])}")
        print(f"   URL: {profile['linkedin_url']}")
        print()

if __name__ == "__main__":
    main()
