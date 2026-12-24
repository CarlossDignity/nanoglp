from ipaddress import ip_address, ip_network
from app.config import settings


def _address(value):
    try:
        value = (value or "").strip()
        if "%" in value:
            return None
        return ip_address(value)
    except ValueError:
        return None


def _trusted_networks():
    networks = []
    for value in settings.TRUSTED_PROXY_CIDRS.split(","):
        try:
            networks.append(ip_network(value.strip()))
        except ValueError:
            pass
    return networks


def is_trusted_proxy_peer(request) -> bool:
    peer = _address(request.client.host if request.client else None)
    if peer is None:
        return False
    return any(peer in net for net in _trusted_networks())


def is_https_request(request) -> bool:
    if request is None:
        return False
    if str(getattr(request.url, "scheme", "") or "").lower() == "https":
        return True
    if is_trusted_proxy_peer(request):
        raw_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        if raw_proto == "https":
            return True
    return False


def client_ip(request):
    peer = _address(request.client.host if request.client else None)
    fallback = str(peer) if peer else None
    networks = _trusted_networks()

    def trusted(address):
        return address is not None and any(address in n for n in networks)

    if not trusted(peer):
        return fallback
    for header in ("cf-connecting-ip", "x-real-ip"):
        address = _address(request.headers.get(header))
        if address is not None:
            return str(address)
    raw = request.headers.get("x-forwarded-for")
    if raw:
        chain = [_address(part) for part in raw.split(",")]
        if all(a is not None for a in chain):
            for address in reversed(chain):
                if not trusted(address):
                    return str(address)
            return str(chain[0])
    return fallback
