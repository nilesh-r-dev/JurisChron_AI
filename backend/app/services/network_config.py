"""Explicit single origin. Off-device HTTP is never accepted."""
import ipaddress, os, re
from urllib.parse import urlsplit

DEFAULT='http://127.0.0.1:5173'
def validate_origin(value):
    if not isinstance(value,str) or len(value)>250 or re.search(r'[^a-zA-Z0-9.:/\-]',value):
        raise ValueError('Invalid JurisChron origin')
    u=urlsplit(value)
    if not u.hostname or u.path or u.query or u.fragment or u.username or u.password or u.port is None and ':' in u.netloc:
        raise ValueError('Set an exact origin, without a path, query or fragment')
    if value==DEFAULT:return value
    if u.scheme!='https':raise ValueError('Remote JurisChron requires HTTPS')
    host=u.hostname
    try:
        ip=ipaddress.ip_address(host)
        if ip.version!=4 or ip.is_multicast or ip.is_unspecified:raise ValueError('Unsupported address')
    except ValueError:
        if not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?',host):raise ValueError('Use a valid hostname or IPv4 address')
    if value!='https://'+host+((':'+str(u.port)) if u.port and u.port!=443 else ''):
        raise ValueError('Use the canonical HTTPS origin (omit default port 443)')
    return value

PUBLIC_ORIGIN=validate_origin(os.environ.get('JC_PUBLIC_ORIGIN',DEFAULT))
SECURE_COOKIE=PUBLIC_ORIGIN.startswith('https://')
def google_allowed(origin):
    if origin==DEFAULT:return True
    host=urlsplit(origin).hostname
    try:ipaddress.ip_address(host);return False
    except ValueError:return not host.endswith(('.local','.lan','.internal','.home.arpa','.localhost')) and host!='localhost'
GOOGLE_AVAILABLE=google_allowed(PUBLIC_ORIGIN)
