"""
Pytest configuration and shared fixtures for business_service tests.
"""

import sys
import os

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest


def pytest_configure(config):
    """Configure pytest."""
    # Add custom markers
    config.addinivalue_line(
        "markers", "integration: mark test as integration test (requires MongoDB)"
    )
    config.addinivalue_line(
        "markers", "unit: mark test as unit test (no external dependencies)"
    )


def pytest_collection_modifyitems(config, items):
    """Modify test collection."""
    # Add integration marker to tests in test_real_integration.py
    for item in items:
        if "test_real_integration" in item.nodeid:
            item.add_marker(pytest.mark.integration)
        elif "test_registration" in item.nodeid:
            item.add_marker(pytest.mark.unit)
