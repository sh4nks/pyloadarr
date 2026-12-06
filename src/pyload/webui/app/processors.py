import flask

from .helpers import parse_permissions, parse_userdata


#: do we really need this?!
def pre_processor():
    user = parse_userdata()
    perms = parse_permissions()
    status = {}
    update = False
    plugins = False

    api = flask.current_app.config["PYLOAD_API"]

    if user["is_authenticated"]:
        status = api.status_server()

        # check if update check is available
        info = api.get_info_by_plugin("UpdateManager")
        if info:
            update = info["pyload"] == "True"
            plugins = info["plugins"] == "True"

    return {
        "user": user,
        "status": status,
        "perms": perms,
        "update": update,
        "plugins": plugins,
    }


CONTEXT_PROCESSORS = [pre_processor]
