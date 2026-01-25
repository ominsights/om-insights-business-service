#!/usr/bin/env python3
"""
Test Script for Business Service Pivot API
==========================================

Tests the new pivot endpoints.

Usage:
    python scripts/test_pivot_api.py
"""

import asyncio
import sys
import os

# Add parent to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_pivot_models():
    """Test pivot models."""
    print("\n" + "="*60)
    print("TEST 1: Pivot Models")
    print("="*60)
    
    from models.pivot.user import User, UserRole, UserStatus, Subscription, SubscriptionTier, Usage
    from models.pivot.document import Document, DocumentChunk, DocumentStatus, DocumentMetadata
    from models.pivot.tool_request import ToolRequest, ToolRequestStatus
    
    # Test User model
    user = User(
        user_id="user_test123",
        email="test@example.com",
        phone="+919876543210",
        password_hash="bcrypt_hash",
        name="Test User",
        vertical="legal",
        practice_area="litigation",
    )
    
    print(f"✓ User created: {user.user_id}")
    assert user.role == UserRole.PROFESSIONAL
    assert user.status == UserStatus.PENDING_VERIFICATION
    assert user.subscription.tier == SubscriptionTier.FREE
    
    # Test tier access
    assert user.can_use_tool("free") == True
    assert user.can_use_tool("pro") == False
    
    # Test pro user
    user.subscription.tier = SubscriptionTier.PRO
    assert user.can_use_tool("pro") == True
    
    print(f"✓ Tier access works correctly")
    
    # Test Document model
    doc = Document(
        document_id="doc_test123",
        user_id="user_test123",
        filename="test.pdf",
        original_filename="Test Document.pdf",
        mime_type="application/pdf",
        size_bytes=1024000,
        s3_key="documents/user_test123/doc_test123.pdf",
    )
    
    print(f"✓ Document created: {doc.document_id}")
    assert doc.processing_status == DocumentStatus.PENDING
    assert doc.size_mb == 1024000 / (1024 * 1024)
    
    # Test DocumentChunk model
    chunk = DocumentChunk(
        chunk_id="chunk_test123_001",
        document_id="doc_test123",
        user_id="user_test123",
        chunk_index=0,
        content="This is test content...",
        content_length=23,
        start_char=0,
        end_char=23,
        document_filename="test.pdf",
    )
    
    print(f"✓ DocumentChunk created: {chunk.chunk_id}")
    
    # Test ToolRequest model
    request = ToolRequest(
        request_id="req_test123",
        user_id="user_test123",
        request_text="I need a tool to compare contracts",
        use_case="Compare old and new versions",
        frequency="weekly",
    )
    
    print(f"✓ ToolRequest created: {request.request_id}")
    assert request.status == ToolRequestStatus.PENDING
    
    print("\n✅ Pivot models tests passed!")
    return True


def test_jwt_payload():
    """Test JWT payload includes pivot fields."""
    print("\n" + "="*60)
    print("TEST 2: JWT Payload (Pivot Fields)")
    print("="*60)
    
    from models.pivot.user import User, Subscription, SubscriptionTier
    
    # Create user with subscription
    user = User(
        user_id="user_test123",
        email="test@example.com",
        phone="+919876543210",
        password_hash="bcrypt_hash",
        name="Test User",
        vertical="legal",
    )
    user.subscription = Subscription(tier=SubscriptionTier.PRO)
    
    # Simulate JWT payload creation
    payload = {
        "sub": user.user_id,
        "email": user.email,
        "tier": user.subscription.tier.value,
        "vertical": user.vertical,
    }
    
    print(f"✓ JWT payload: {payload}")
    assert payload["tier"] == "pro"
    assert payload["vertical"] == "legal"
    
    print("\n✅ JWT payload tests passed!")
    return True


def test_route_models():
    """Test route request/response models."""
    print("\n" + "="*60)
    print("TEST 3: Route Models")
    print("="*60)
    
    from api.v1.pivot.routes import (
        DocumentUploadResponse,
        DocumentResponse,
        ToolResponse,
        ToolCatalogResponse,
        UsageResponse,
    )
    from datetime import datetime
    
    # Test DocumentUploadResponse
    upload_resp = DocumentUploadResponse(
        success=True,
        document_id="doc_test123",
        filename="test.pdf",
        size_bytes=1024000,
        processing_status="pending",
        message="Upload successful"
    )
    print(f"✓ DocumentUploadResponse: {upload_resp.document_id}")
    
    # Test ToolResponse
    tool_resp = ToolResponse(
        tool_id="tool_test",
        name="Test Tool",
        slug="test_tool",
        description="A test tool",
        short_description="Test",
        category="search",
        tier="free",
        icon="search",
        is_featured=True,
        available=True
    )
    print(f"✓ ToolResponse: {tool_resp.slug}")
    
    # Test ToolCatalogResponse
    catalog_resp = ToolCatalogResponse(
        success=True,
        tools=[tool_resp],
        user_tier="free",
        total_available=1,
        total_locked=0
    )
    print(f"✓ ToolCatalogResponse: {catalog_resp.total_available} available")
    
    # Test UsageResponse
    usage_resp = UsageResponse(
        success=True,
        queries_this_month=10,
        queries_limit=50,
        queries_remaining=40,
        storage_used_mb=100.5,
        storage_limit_mb=500.0,
        storage_remaining_mb=399.5,
        documents_count=5,
        subscription_tier="free",
        subscription_expires_at=None
    )
    print(f"✓ UsageResponse: {usage_resp.queries_remaining} queries remaining")
    
    print("\n✅ Route models tests passed!")
    return True


def test_document_service():
    """Test document service (mock)."""
    print("\n" + "="*60)
    print("TEST 4: Document Service")
    print("="*60)
    
    from services.document_service import DocumentService
    from unittest.mock import MagicMock, AsyncMock
    
    # Create mock MongoDB client
    mock_db = MagicMock()
    mock_db.__getitem__ = MagicMock(return_value=MagicMock())
    
    # Create mock S3 client
    mock_s3 = MagicMock()
    
    # Create service
    service = DocumentService(
        mongodb_client=mock_db,
        s3_client=mock_s3,
        cache_invalidation_url="http://localhost:8001/cache/invalidate"
    )
    
    print("✓ DocumentService initialized")
    
    # Test tier availability check (via tool catalog service)
    from services.tool_catalog_service import ToolCatalogService
    
    catalog_service = ToolCatalogService(mongodb_client=mock_db)
    
    assert catalog_service._is_tier_available("free", "free") == True
    assert catalog_service._is_tier_available("pro", "free") == False
    assert catalog_service._is_tier_available("pro", "pro") == True
    assert catalog_service._is_tier_available("enterprise", "pro") == False
    assert catalog_service._is_tier_available("enterprise", "enterprise") == True
    
    print("✓ Tier availability logic works correctly")
    
    print("\n✅ Document service tests passed!")
    return True


def main():
    """Run all tests."""
    print("\n" + "="*60)
    print("BUSINESS SERVICE PIVOT - API TESTS")
    print("="*60)
    
    tests = [
        ("Pivot Models", test_pivot_models),
        ("JWT Payload", test_jwt_payload),
        ("Route Models", test_route_models),
        ("Document Service", test_document_service),
    ]
    
    results = []
    
    for name, test_func in tests:
        try:
            result = test_func()
            results.append((name, result, None))
        except Exception as e:
            print(f"\n❌ {name} FAILED: {e}")
            import traceback
            traceback.print_exc()
            results.append((name, False, str(e)))
    
    # Summary
    print("\n" + "="*60)
    print("TEST SUMMARY")
    print("="*60)
    
    passed = sum(1 for _, r, _ in results if r)
    total = len(results)
    
    for name, result, error in results:
        status = "✅ PASS" if result else f"❌ FAIL: {error}"
        print(f"  {name}: {status}")
    
    print(f"\nTotal: {passed}/{total} tests passed")
    
    return passed == total


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
