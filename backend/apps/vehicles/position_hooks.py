"""What happens after a position is saved: zone crossings, flood warnings, convoy checks. One entry point, so the two places that save
positions (a typed or phone report, and the tracker feed) cannot drift apart. The zone check keeps its old behaviour and may raise like
before; the wadi and convoy checks never raise (they log and carry on), so a problem in them cannot lose a position report."""
from . import convoys, geofences, wadis


def after_position(position):
    made = geofences.evaluate_position(position)
    wadis.evaluate_position(position)
    convoys.on_position(position)
    return made
