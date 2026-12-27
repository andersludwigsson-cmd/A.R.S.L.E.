"""Run the integration tests against the installed Home Assistant version."""
import sys
import homeassistant  # must come before pytest plugins: HA aliases httpx
from homeassistant.const import __version__
# Newest published test framework targets 2026.10; this private helper has moved since.
from homeassistant.components import logger
from homeassistant.components.logger import helpers
logger._clear_logger_overwrites = helpers._clear_logger_overwrites
import pytest
print("Home Assistant", __version__)
sys.exit(pytest.main(["-q", "-p", "no:cacheprovider", "--asyncio-mode=auto", *sys.argv[1:]]))
