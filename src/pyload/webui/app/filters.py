from pyload.core.utils import format


#: Use formatsize directly in 0.6.x
def formatsize(*args, **kwargs):
    return format.size(*args, **kwargs)


TEMPLATE_FILTERS = [formatsize]
