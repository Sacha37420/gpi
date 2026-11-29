# -*- coding: utf-8 -*-
"""
Endpoints organization for API v1
Centralizes all endpoint imports by functional domains
"""

# Import all endpoint modules to make them available
from . import auth
from . import groups
from . import buildings
from . import calculations
from . import values
from . import maps
from . import files
from . import async_dispatch

# Re-export all endpoints for easy access
__all__ = [
    'auth',
    'groups',
    'buildings',
    'calculations',
    'values',
    'maps',
    'files',
    'async_dispatch'
]
