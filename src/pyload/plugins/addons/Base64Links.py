import base64
import re

from ..base.addon import BaseAddon, expose


def decode_links(text):
    """
    Returns the links a text stands for that is base64 encoded once or twice, and the
    text itself when it stands for anything else.
    """
    decoded = text
    for _ in range(2):
        if not re.fullmatch(r"[A-Za-z0-9+/_-]+={0,2}", decoded):
            break
        try:
            padded = decoded.translate(str.maketrans("-_", "+/")) + "=" * (-len(decoded) % 4)
            decoded = base64.b64decode(padded, validate=True).decode().strip()
        except ValueError:
            break
        #: The schemes the API's `parse_urls` looks for in a text
        link = r"(?:(?:https?|ftps?|sftp|xdccs?)://|magnet:\?)\S+"
        if re.fullmatch(rf"{link}(?:\s+{link})*", decoded, re.I):
            return decoded.split()

    return [text]


class Base64Links(BaseAddon):
    __name__ = "Base64Links"
    __type__ = "addon"
    __version__ = "0.02"
    __status__ = "testing"

    __config__ = [("enabled", "bool", "Activated", True)]

    __description__ = """Decode links that are added base64 encoded"""
    __license__ = "GPLv3"
    __authors__ = [("Peter Justin", "")]

    def init(self):
        #: Ahead of the addons that filter the added links, they have to see the decoded ones
        self.m.events.setdefault("links_added", []).insert(0, self.links_added)

    def deactivate(self):
        self.m.remove_event("links_added", self.links_added)

    def links_added(self, links, pid):
        links[:] = [decoded for link in links for decoded in decode_links(link)]

    @expose
    def decode(self, text):
        """
        Returns the links a base64 encoded text stands for, one in each line.
        """
        return "\n".join(decode_links(text))
