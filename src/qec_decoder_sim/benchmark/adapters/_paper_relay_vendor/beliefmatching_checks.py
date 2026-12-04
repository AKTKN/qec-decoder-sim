"""Historical module path for the paper Relay beliefmatching_checks helper."""

import sys

from ....decoders.adapters._paper_relay_vendor import beliefmatching_checks

sys.modules[__name__] = beliefmatching_checks
