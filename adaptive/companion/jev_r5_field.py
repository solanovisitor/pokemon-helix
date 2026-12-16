"""The frozen 64-byte field tail cannot carry v3 public battle facts."""
from .jev_field import decode_battle_tail, decode_snapshot, make_request, FieldServer

# The imported strict v1/v2 decoder deliberately rejects policy3. The native
# v3 owner does not submit through this tail. Full public snapshots use the
# separate jev_r5_snapshot/coach adapter; no inferred type or ability is sent.
TRAINING_AVAILABLE = False
TRAINING_UNAVAILABLE_REASON = 'Field tail lacks actual types, ability and Protect history.'
