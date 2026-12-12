"""Tests run without the network: KiTherm doesn't fetch SPARTA by itself
here (tests/test_sparta_bundled.py checks that path with a fake release)."""
import os

os.environ.setdefault("KT_SPARTA_AUTOFETCH", "0")
