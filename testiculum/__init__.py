"""
testiculum — Black-box integration testing for Reticulum networks.

Spawns real daemon processes (rsticulumd, Python RNS), connects them
over real UDP/TCP, and verifies full-stack behaviour through the daemon
JSON-line API and raw packet capture.
"""

__version__ = "0.1.0"
