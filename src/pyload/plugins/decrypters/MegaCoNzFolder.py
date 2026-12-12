from pyload.core.network.http.http_request import HTTPRequest
from pyload.core.utils import fs, parse

from ..base.decrypter import BaseDecrypter
from ..downloaders.MegaCoNz import MegaClient, MegaCrypto


class MegaCoNzFolder(BaseDecrypter):
    __name__ = "MegaCoNzFolder"
    __type__ = "decrypter"
    __version__ = "0.30"
    __status__ = "testing"

    __pattern__ = r"https?://(?:www\.)?mega(?:\.co)?\.nz/folder/(?P<ID>[\w^_]+)#(?P<KEY>[\w,\-=]+)(?:/folder/(?P<SUBDIR>[\w]+))?/?$"
    __config__ = [
        ("enabled", "bool", "Activated", True),
        ("use_premium", "bool", "Use premium account if available", True),
        (
            "folder_per_package",
            "Default;Yes;No",
            "Create folder for each package",
            "Default",
        ),
    ]

    __description__ = """Mega.co.nz folder decrypter plugin"""
    __license__ = "GPLv3"
    __authors__ = [
        ("Walter Purcaro", "vuolter@gmail.com"),
        ("GammaC0de", "nitzo2001[AT]yahoo[DOT]com"),
    ]

    #: pyLoad link status "queued"
    STATUS_QUEUED = 3

    def setup(self):
        try:
            self.req.http.close()
        except Exception:
            pass

        self.req.http = HTTPRequest(
            cookies=self.req.cj,
            options=self.pyload.request_factory.get_options(),
            limit=10_000_000,
        )

        #: url -> (name, size), filled by decrypt() and written to the links after they are added
        self.file_info = {}

    @staticmethod
    def find_root_node(nodes):
        """
        Return the handle of the top-most folder node of a public folder listing.
        """
        tree = {n["h"]: n["p"] for n in nodes if n["t"] == 1 and n.get("h") and n.get("p")}
        for handle, parent in tree.items():
            if parent not in tree:
                return handle

    @staticmethod
    def build_key_dict(node_k):
        return dict(part.split(":", 1) for part in node_k.split("/") if ":" in part)

    def node_info(self, node, folder_key, root_handle):
        """
        Decrypt a file node's attributes. Returns (name, size) or None.
        """
        try:
            keys = self.build_key_dict(node["k"])
            enc_key = keys.get(root_handle) or (
                next(iter(keys.values())) if len(keys) == 1 else None
            )
            if not enc_key:
                return None

            file_key = MegaCrypto.decrypt_key(enc_key, folder_key)
            attr = MegaCrypto.decrypt_attr(node["a"], file_key)
            if not attr or not attr.get("n"):
                return None

            return attr["n"], int(node.get("s", 0))

        except Exception as exc:
            self.log_debug(f"Could not decrypt attributes of node {node.get('h')}: {exc}")
            return None

    def decrypt(self, pyfile):
        id = self.info["pattern"]["ID"]
        master_key = self.info["pattern"]["KEY"]
        subdir = self.info["pattern"]["SUBDIR"]

        self.log_debug(
            "ID: {}".format(id), "Key: {}".format(master_key), "Type: public folder"
        )

        mega = MegaClient(self, id)

        #: F is for requesting folder listing (kind like a `ls` command)
        res = mega.api_request(a="f", c=1, r=1, ca=1, ssl=1)
        if isinstance(res, int):
            mega.check_error(res)
        elif "e" in res:
            mega.check_error(res["e"])

        folder_key = MegaCrypto.base64_to_a32(master_key)
        root_handle = self.find_root_node(res["f"])
        self.log_debug("Root Folder Handle: {}".format(root_handle))

        urls = []
        for node in res["f"]:
            if node["t"] != 0 or ":" not in node["k"]:
                continue
            if subdir is not None and node["p"] != subdir:
                continue

            url = "https://mega.co.nz/folder/{}#{}/file/{}".format(id, master_key, node["h"])
            urls.append(url)

            info = self.node_info(node, folder_key, root_handle)
            if info:
                self.file_info[self.fixurl(url)] = info

        self.log_debug(f"Resolved names for {len(self.file_info)} of {len(urls)} files")

        if urls:
            #: (name, links, folder), see BaseDecrypter._create_packages (fixes #4444)
            self.packages = [(pyfile.package().name, urls, pyfile.package().folder)]
        else:
            self.fail(self._("Folder has no files"))

    def _create_packages(self):
        """
        Same as BaseDecrypter._create_packages, but afterwards sets the real file
        names and sizes on the new links, so they don't show up as raw URLs.
        """
        pack_folder = self.pyfile.package().folder
        pack_password = self.pyfile.package().password
        pack_queue = self.pyfile.package().queue

        folder_per_package = self.config.get("folder_per_package", "Default")

        if folder_per_package == "Default":
            folder_per_package = self.pyload.config.get("general", "folder_per_package")
        else:
            folder_per_package = folder_per_package == "Yes"

        for name, links, folder in self.packages:
            self.log_info(
                self._("Create package: {}").format(name),
                self._("{} links").format(len(links)),
            )

            links = [self.fixurl(url) for url in links]
            self.log_debug("LINKS for package " + name, links)

            pid = self.pyload.api.add_package(name, links, pack_queue)

            if pack_password:
                self.pyload.api.set_package_data(pid, {"password": pack_password})

            if not folder_per_package:
                folder = pack_folder

            elif not folder or folder == name:
                folder = parse.name(name)

            self.log_info(
                self._("Save package `{name}` to folder: {folder}").format(
                    name=name, folder=folder
                )
            )

            self.pyload.api.set_package_data(pid, {"_folder": fs.safename(folder or "")})

            data = [
                (self.file_info[url][0], self.file_info[url][1], self.STATUS_QUEUED, url)
                for url in links
                if url in self.file_info
            ]
            if data:
                try:
                    self.pyload.files.update_file_info(data, pid)
                except Exception as exc:
                    self.log_warning(self._("Could not set file names"), exc)
