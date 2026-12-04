"""Historical module path for the relocated paper_relay adapter."""

import sys

from ...decoders.adapters import paper_relay

sys.modules[__name__] = paper_relay
