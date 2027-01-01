"""PyInstaller runtime hook included only by the full macOS build."""
import sys

sys._filesorter_mac_full = True
