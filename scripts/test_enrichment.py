#!/usr/bin/env python3
"""
Test script for the enrichment module.

Run with: python3 scripts/test_enrichment.py
"""

import asyncio
import os
import sys

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from enrichment.crawler import WebsiteCrawler
from enrichment.google_parser import GoogleBusinessParser
from enrichment.orchestrator import enrich_business
from enrichment.models import EnrichmentStatus


async def test_website_crawler():
    """Test website crawling."""
    print("\n=== Testing Website Crawler ===")
    
    crawler = WebsiteCrawler(max_pages=2, timeout=15)
    
    # Test with a simple website
    test_url = "https://example.com"
    print(f"Crawling: {test_url}")
    
    result = await crawler.crawl(test_url)
    
    print(f"Status: {result.status.value}")
    print(f"Pages crawled: {result.pages_crawled}")
    if result.raw_content:
        print(f"Content length: {len(result.raw_content)} chars")
        print(f"Content preview: {result.raw_content[:200]}...")
    if result.error:
        print(f"Error: {result.error}")
    
    return result.status.value == "completed"


async def test_google_parser():
    """Test Google Business parsing."""
    print("\n=== Testing Google Parser ===")
    
    parser = GoogleBusinessParser(timeout=15)
    
    # Test with a Google search URL
    test_url = "https://www.google.com/search?q=starbucks+hyderabad"
    print(f"Parsing: {test_url}")
    
    result = await parser.parse(test_url)
    
    print(f"Status: {result.status.value}")
    if result.extracted_data:
        print(f"Extracted data keys: {list(result.extracted_data.keys())}")
    if result.raw_content:
        print(f"Content preview: {result.raw_content[:300]}...")
    if result.error:
        print(f"Error: {result.error}")
    
    return result.status.value in ["completed", "failed"]  # Google may block


async def test_full_enrichment():
    """Test full enrichment flow (requires OpenAI API key)."""
    print("\n=== Testing Full Enrichment ===")
    
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("⚠️  OPENAI_API_KEY not set, skipping AI enrichment test")
        return True
    
    print("Running full enrichment (this may take a minute)...")
    
    try:
        result = await enrich_business(
            business_id="test_business_001",
            website_url="https://example.com",
            google_url=None,  # Skip Google to avoid blocking
            documents=None,
            domain="food_beverage",
            subdomain="cafe",
            business_name="Test Cafe",
        )
        
        print(f"Status: {result.status.value}")
        print(f"Progress: {result.progress.to_dict()}")
        
        if result.ai_data:
            print(f"Description: {result.ai_data.description[:100] if result.ai_data.description else 'None'}...")
            print(f"Services: {len(result.ai_data.services)}")
            print(f"FAQs: {len(result.ai_data.faqs)}")
        
        if result.error:
            print(f"Error: {result.error}")
        
        return result.status == EnrichmentStatus.COMPLETED
        
    except Exception as e:
        print(f"Error: {e}")
        return False


async def main():
    """Run all tests."""
    print("=" * 60)
    print("ENRICHMENT MODULE TESTS")
    print("=" * 60)
    
    results = {}
    
    # Test 1: Website Crawler
    try:
        results["Website Crawler"] = await test_website_crawler()
    except Exception as e:
        print(f"Error: {e}")
        results["Website Crawler"] = False
    
    # Test 2: Google Parser
    try:
        results["Google Parser"] = await test_google_parser()
    except Exception as e:
        print(f"Error: {e}")
        results["Google Parser"] = False
    
    # Test 3: Full Enrichment (optional)
    try:
        results["Full Enrichment"] = await test_full_enrichment()
    except Exception as e:
        print(f"Error: {e}")
        results["Full Enrichment"] = False
    
    # Summary
    print("\n" + "=" * 60)
    print("TEST RESULTS")
    print("=" * 60)
    
    for test_name, passed in results.items():
        status = "✓ PASS" if passed else "✗ FAIL"
        print(f"{status}: {test_name}")
    
    all_passed = all(results.values())
    print("\n" + ("All tests passed!" if all_passed else "Some tests failed."))
    
    return 0 if all_passed else 1


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
