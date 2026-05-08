"""
Pytest configuration and shared fixtures for business_service tests.
"""

import os
import sys

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest


def pytest_configure(config):
	"""Configure pytest."""
	# Add custom markers
	config.addinivalue_line("markers", "integration: mark test as integration test (requires MongoDB)")
	config.addinivalue_line("markers", "legacy_api: legacy /v1/business API tests quarantined from default suite")
	config.addinivalue_line("markers", "unit: mark test as unit test (no external dependencies)")


def pytest_collection_modifyitems(config, items):
	"""Modify test collection."""
	run_legacy_api = os.environ.get("RUN_LEGACY_BUSINESS_API_TESTS") == "1"
	legacy_api_files = {
		"test_api_integration.py",
		"test_api_simple.py",
		"test_live_api.py",
		"test_real_integration.py",
	}
	legacy_api_skip = pytest.mark.skip(
		reason=(
			"BS-019: legacy /v1/business API suite is quarantined; current "
			"contract is auth-backed /v1/businesses/* plus internal /v1/business/{id} routes"
		)
	)

	for item in items:
		file_name = item.path.name
		if file_name in legacy_api_files:
			item.add_marker(pytest.mark.legacy_api)
			if not run_legacy_api:
				item.add_marker(legacy_api_skip)

		# Add integration marker to tests in test_real_integration.py
		if "test_real_integration" in item.nodeid:
			item.add_marker(pytest.mark.integration)
		elif "test_registration" in item.nodeid:
			item.add_marker(pytest.mark.unit)
