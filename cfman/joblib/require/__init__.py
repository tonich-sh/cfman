
"""
Ensures that target context requires something stuff.
Raises exception if failed
"""


from .file import directory, file
from . import deb
from . import iptables
from . import nft
from .user import user, group, not_user
from . import rabbitmq