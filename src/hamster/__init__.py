import gi
gi.require_version('Gtk', '4.0')  # noqa: E402
gi.require_version('PangoCairo', '1.0')  # noqa: E402
# for some reason performance is improved by importing Gtk early
from gi.repository import Gtk as gtk

from hamster.lib import default_logger
from hamster.version import get_version


logger = default_logger(__name__)

(__version__, installed) = get_version()

if not installed:
    # Running from a source checkout: make the local GSettings schema
    # available before anything looks up a schema.
    from hamster.lib.schemas import setup_source_schema
    setup_source_schema()
    del setup_source_schema

# cleanup namespace
del get_version
del default_logger
del gtk  # performance is retained
