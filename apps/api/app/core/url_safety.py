import ipaddress
import socket
from urllib.parse import urlparse

from app.core.config import get_settings, is_strict_environment

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata.internal",
        "metadata.azure.com",
    }
)


class UnsafeEndpointUrlError(ValueError):
    """Raised when an external agent endpoint URL fails SSRF safety checks."""


def _is_always_forbidden_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """IP ranges that are never permitted even if allowlisted (metadata, link-local, etc.)."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _is_always_forbidden_ip(ip.ipv4_mapped)
    return ip.is_link_local or ip.is_multicast or ip.is_unspecified


def _is_forbidden_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _is_forbidden_ip(ip.ipv4_mapped)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _is_allowlisted_host_or_ip(
    hostname: str,
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None,
    allowlist: list[str],
) -> bool:
    if not allowlist:
        return False
    normalized_host = hostname.strip().lower().rstrip(".")
    for raw_entry in allowlist:
        entry = raw_entry.strip().lower().rstrip(".")
        if not entry:
            continue
        if entry == normalized_host:
            return True
        if ip is not None and "/" in entry:
            try:
                net = ipaddress.ip_network(entry, strict=False)
                check_ip = (
                    ip.ipv4_mapped
                    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None
                    else ip
                )
                if check_ip in net:
                    return True
            except ValueError:
                continue
    return False


def validate_external_endpoint_url(
    url: str,
    *,
    environment: str | None = None,
    resolve_dns: bool = True,
    allowed_internal_hosts: list[str] | None = None,
) -> str:
    """Validate an external agent endpoint URL against SSRF and insecure-scheme risks.

    - Enforces ``https://`` in staging/production (``http://`` allowed only in dev/test).
    - Rejects embedded URL credentials (``user:pass@host``).
    - Rejects localhost, cloud metadata hostnames, and loopback/private/link-local/
      multicast/reserved/unspecified IP addresses (including IPv4-mapped IPv6).
    - Allows explicit ops-configured ``allowed_internal_hosts`` (exact hostname or CIDR)
      to reach private/internal VPC agents while still blocking link-local/metadata IPs.
    """
    settings = get_settings()
    cleaned = url.strip()
    if not cleaned:
        raise UnsafeEndpointUrlError("Endpoint URL must not be empty.")

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    env = environment if environment is not None else settings.environment
    allowlist = (
        allowed_internal_hosts
        if allowed_internal_hosts is not None
        else settings.allowed_internal_agent_hosts
    )

    allowed_schemes = {"https"} if is_strict_environment(env) else {"http", "https"}
    if scheme not in allowed_schemes:
        if is_strict_environment(env):
            raise UnsafeEndpointUrlError(
                f"External agent endpoint must use https:// in {env.strip().lower()}."
            )
        raise UnsafeEndpointUrlError("External agent endpoint must use http:// or https://.")

    if parsed.username or parsed.password:
        raise UnsafeEndpointUrlError("Endpoint URL must not contain embedded credentials.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise UnsafeEndpointUrlError("Endpoint URL must include a valid hostname.")

    host_allowlisted = _is_allowlisted_host_or_ip(hostname, None, allowlist)
    if (hostname in _BLOCKED_HOSTNAMES or hostname.endswith(".localhost")) and not host_allowlisted:
        raise UnsafeEndpointUrlError(f"Endpoint hostname '{hostname}' is not allowed.")

    # Direct IP literal check (IPv4 or IPv6)
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_always_forbidden_ip(literal_ip):
            raise UnsafeEndpointUrlError(
                f"Endpoint IP address '{literal_ip}' is in a restricted network range."
            )
        if _is_forbidden_ip(literal_ip) and not _is_allowlisted_host_or_ip(
            hostname, literal_ip, allowlist
        ):
            raise UnsafeEndpointUrlError(
                f"Endpoint IP address '{literal_ip}' is in a restricted network range."
            )
        return cleaned

    if resolve_dns:
        port = parsed.port or (443 if scheme == "https" else 80)
        try:
            addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise UnsafeEndpointUrlError(
                f"Could not resolve endpoint hostname '{hostname}'."
            ) from exc

        if not addr_infos:
            raise UnsafeEndpointUrlError(
                f"Endpoint hostname '{hostname}' did not resolve to any IP address."
            )

        for info in addr_infos:
            raw_addr = info[4][0]
            try:
                resolved_ip = ipaddress.ip_address(raw_addr)
            except ValueError:
                continue
            if _is_always_forbidden_ip(resolved_ip):
                raise UnsafeEndpointUrlError(
                    f"Endpoint hostname '{hostname}' resolves to restricted IP '{resolved_ip}'."
                )
            if _is_forbidden_ip(resolved_ip) and not _is_allowlisted_host_or_ip(
                hostname, resolved_ip, allowlist
            ):
                raise UnsafeEndpointUrlError(
                    f"Endpoint hostname '{hostname}' resolves to restricted IP '{resolved_ip}'."
                )

    return cleaned
