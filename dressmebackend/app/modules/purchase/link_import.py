"""Lien d'une fiche produit web -> titre, prix, images (entrée du chemin « link » de Should I Buy).

Ce module ne note rien et n'appelle aucun autre module du dépôt : il transforme une URL en `ProductPage` (texte) et
en octets d'image. Le reste du pipeline (P1 -> P2 -> M3 -> M4 -> verdict) est exactement celui de la photo.

SÉCURITÉ (le serveur ouvre une URL choisie par l'utilisateur = risque SSRF) :
  * http/https seulement, ports 80/443 seulement, pas d'identifiants dans l'URL, pas de `localhost`/`.local`/... ;
  * le nom d'hôte est résolu ICI, TOUTES les adresses doivent être publiques (`ip.is_global`) ; on se connecte
    ensuite directement à l'adresse validée (aucune seconde résolution -> pas de DNS rebinding) ;
  * les redirections sont suivies à la main (4 max) et chaque saut repasse par les mêmes contrôles ;
  * taille (HTML 3 Mo, image 10 Mo, décompression gzip bornée), délai global et nombre de redirections bornés ;
  * seul du texte/des octets d'image sont lus ; rien n'est exécuté (pas de JavaScript) ni enregistré.
Limite assumée : une page rendue 100 % en JavaScript, ou qui bloque les robots, ne donnera rien -> erreur claire,
l'utilisateur peut alors envoyer une capture/photo.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import re
import socket
import ssl
import time
import unicodedata
import zlib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Optional
from urllib.parse import urljoin, urlsplit

from app.contracts.purchase import ShouldIBuyError

log = logging.getLogger("dressme.p6")

MAX_HTML = 3 * 1024 * 1024
MAX_IMAGE = 10 * 1024 * 1024
MAX_REDIRECTS = 4
SOCKET_TIMEOUT = 8.0
TOTAL_DEADLINE = 20.0
USER_AGENT = "Mozilla/5.0 (compatible; DressMe-ProductPreview/1.0)"
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet", ".corp")


def _err(code: str, message: str, **extra) -> ShouldIBuyError:
    return ShouldIBuyError(code, message, extra or None)


# =============================================================== 1. URL + réseau sûrs
def parse_link(raw: str):
    """Valide/normalise le lien saisi. Lève `bad_link`. Retourne un `SplitResult` http(s) sans fragment."""
    raw = (raw or "").strip()
    if not raw or len(raw) > 2048 or any(c.isspace() or ord(c) < 32 for c in raw):
        raise _err("bad_link", "This does not look like a valid link.")
    if "://" not in raw:
        raw = "https://" + raw                                     # tolère « www.boutique.tn/produit »
    try:
        p = urlsplit(raw)
        port = p.port
        host = (p.hostname or "").rstrip(".").lower()
    except ValueError:
        raise _err("bad_link", "This does not look like a valid link.")
    if p.scheme not in ("http", "https") or not host:
        raise _err("bad_link", "Only web links (http or https) are supported.")
    if p.username or p.password:
        raise _err("bad_link", "Links containing a username or password are not supported.")
    if port not in (None, 80, 443):
        raise _err("bad_link", "This link uses an unsupported port.")
    if host == "localhost" or host.endswith(_BLOCKED_SUFFIXES):
        raise _err("bad_link", "This link points to a private address, not a public website.")
    try:
        host.encode("idna")
    except UnicodeError:
        raise _err("bad_link", "This does not look like a valid link.")
    return p._replace(fragment="")


def _ascii_host(p) -> str:
    return (p.hostname or "").rstrip(".").lower().encode("idna").decode("ascii")


def resolve_public(host: str, port: int) -> list[str]:
    """Résout `host` et exige que TOUTES les adresses soient publiques. Retourne les IP validées."""
    try:
        found = [ipaddress.ip_address(host)]                       # littéral IPv4/IPv6
    except ValueError:
        try:
            found = [ipaddress.ip_address(i[4][0].split("%")[0])
                     for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
        except (socket.gaierror, UnicodeError, OSError):
            raise _err("link_unreachable", "We could not find this website.")
    if not found:
        raise _err("link_unreachable", "We could not find this website.")
    out = []
    for ip in found:
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global:
            raise _err("bad_link", "This link points to a private address, not a public website.")
        out.append(str(ip))
    return list(dict.fromkeys(out))


class _PinnedHTTP(http.client.HTTPConnection):
    """Se connecte à l'IP déjà validée ; `host` ne sert qu'à l'en-tête Host (et à SNI/certificat en HTTPS)."""
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())   # certificat vérifié
        self._ip = ip

    def connect(self):
        raw = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


def _request_once(p, ip: str, headers: dict, deadline: float, max_bytes: int):
    """Un seul GET vers `ip`. Retourne (status, headers, body, truncated). Lève `link_unreachable`."""
    https = p.scheme == "https"
    port = p.port or (443 if https else 80)
    conn = (_PinnedHTTPS if https else _PinnedHTTP)(_ascii_host(p), port, ip, SOCKET_TIMEOUT)
    path = (p.path or "/") + (f"?{p.query}" if p.query else "")
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        if 300 <= resp.status < 400:
            return resp.status, resp.headers, b"", False
        enc = (resp.headers.get("Content-Encoding") or "identity").lower()
        if enc not in ("identity", "gzip", "x-gzip"):
            raise _err("link_unreachable", "This website answered in a format we do not support.")
        dec = zlib.decompressobj(31) if "gzip" in enc else None
        out, truncated = bytearray(), False
        while True:
            if time.monotonic() > deadline:
                raise _err("link_unreachable", "This website took too long to answer.")
            chunk = resp.read(65536)
            if not chunk:
                break
            if dec:
                chunk = dec.decompress(chunk, max_bytes - len(out) + 1)     # borne anti « zip bomb »
            out += chunk
            if len(out) > max_bytes:
                del out[max_bytes:]
                truncated = True
                break
        return resp.status, resp.headers, bytes(out), truncated
    except ShouldIBuyError:
        raise
    except (OSError, ssl.SSLError, http.client.HTTPException, zlib.error):   # timeout, refus, TLS, flux invalide
        raise _err("link_unreachable", "We could not open this link.")
    finally:
        conn.close()


def safe_get(url: str, *, max_bytes: int, accept: str, referer: Optional[str] = None,
             deadline: Optional[float] = None) -> tuple[str, Any, bytes, bool]:
    """GET sécurisé avec redirections contrôlées. Retourne (url_finale, headers, body, truncated)."""
    deadline = deadline or time.monotonic() + TOTAL_DEADLINE
    headers = {"User-Agent": USER_AGENT, "Accept": accept, "Accept-Language": "fr,en;q=0.8,ar;q=0.6",
               "Accept-Encoding": "gzip", "Connection": "close"}
    if referer:
        headers["Referer"] = referer
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        p = parse_link(current)
        port = p.port or (443 if p.scheme == "https" else 80)
        ips = resolve_public(_ascii_host(p), port)
        last: Optional[ShouldIBuyError] = None
        for ip in ips[:3]:                                           # IPv4/IPv6 : on essaie les adresses validées
            try:
                status, hdrs, body, truncated = _request_once(p, ip, headers, deadline, max_bytes)
                break
            except ShouldIBuyError as e:
                last = e
        else:
            raise last or _err("link_unreachable", "We could not open this link.")
        if status in (301, 302, 303, 307, 308):
            loc = hdrs.get("Location")
            if not loc:
                raise _err("link_unreachable", "This link redirects nowhere.")
            current = urljoin(current, loc)
            continue
        if status >= 400:
            hint = " It may block automated access: try a photo or screenshot instead." if status in (401, 403, 429, 503) else ""
            raise _err("link_unreachable", f"The website answered with an error ({status}).{hint}")
        return current, hdrs, body, truncated
    raise _err("link_unreachable", "This link redirects too many times.")


# =============================================================== 2. extraction HTML
class _Scan(HTMLParser):
    """Collecte meta, JSON-LD, <title> et quelques `itemprop` (microdata). Aucun JavaScript n'est exécuté."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.jsonld: list[str] = []
        self.micro: dict[str, str] = {}
        self.title = ""
        self._title = False
        self._ld: Optional[list[str]] = None
        self._cap: Optional[tuple[str, str]] = None
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if key and "content" in a:
                self.meta.setdefault(key, a["content"].strip())
            return
        if tag == "title":
            self._title = True
        elif tag == "script" and "ld+json" in a.get("type", "").lower():
            self._ld = []
        ip = a.get("itemprop", "").lower()
        if ip and tag not in ("script", "meta"):
            val = a.get("content") or (a.get("src") or a.get("href") if ip == "image" else "")
            if val:
                self.micro.setdefault(ip, val.strip())
            elif ip in ("price", "pricecurrency", "name") and ip not in self.micro:
                self._cap, self._buf = (ip, tag), []

    def handle_data(self, data):
        if self._ld is not None:
            self._ld.append(data)
        elif self._title and len(self.title) < 300:
            self.title += data
        if self._cap:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if tag == "title":
            self._title = False
        elif tag == "script" and self._ld is not None:
            self.jsonld.append("".join(self._ld))
            self._ld = None
        if self._cap and self._cap[1] == tag:
            text = " ".join("".join(self._buf).split())
            if text:
                self.micro.setdefault(self._cap[0], text)
            self._cap = None


def _decode(body: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w\-]+)", content_type or "", re.I)
    enc = m.group(1) if m else None
    if not enc:
        m2 = re.search(rb"<meta[^>]+charset=[\"']?([\w\-]+)", body[:4096], re.I)
        enc = m2.group(1).decode("ascii", "ignore") if m2 else "utf-8"
    try:
        return body.decode(enc, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _jsonld_nodes(raw: str) -> list[Any]:
    raw = re.sub(r"^\s*<!--|-->\s*$|^\s*//<!\[CDATA\[|//\]\]>\s*$", "", raw.strip())
    try:
        return [json.loads(raw, strict=False)]
    except ValueError:
        return []


def _walk(node: Any, depth: int = 0):
    if depth > 8:
        return
    if isinstance(node, dict):
        yield node
        for v in node.values():
            if isinstance(v, (dict, list)):
                yield from _walk(v, depth + 1)
    elif isinstance(node, list):
        for v in node[:200]:
            yield from _walk(v, depth + 1)


def _types(d: dict) -> set[str]:
    t = d.get("@type")
    return {str(x).lower() for x in (t if isinstance(t, list) else [t])} if t else set()


def _text(v: Any) -> str:
    if isinstance(v, str):
        return " ".join(v.split())
    if isinstance(v, dict):
        return _text(v.get("name") or v.get("@value") or "")
    if isinstance(v, list):
        return ", ".join(x for x in (_text(i) for i in v) if x)
    return ""


def _ld_images(v: Any) -> list[str]:
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        return _ld_images(v.get("url") or v.get("contentUrl") or "")
    if isinstance(v, list):
        return [u for i in v[:8] for u in _ld_images(i)]
    return []


def _ld_offers(prod: dict) -> list[tuple[Any, Optional[str], bool]]:
    """(prix, devise, en_stock) de chaque offre (Offer, AggregateOffer, ProductGroup -> variantes)."""
    offers: list[tuple[Any, Optional[str], bool]] = []
    cands = [prod.get("offers")] + [v.get("offers") for v in (prod.get("hasVariant") or [])[:10] if isinstance(v, dict)]
    for block in cands:
        for o in (block if isinstance(block, list) else [block]):
            if not isinstance(o, dict):
                continue
            spec = o.get("priceSpecification")
            spec = spec[0] if isinstance(spec, list) and spec else spec
            spec = spec if isinstance(spec, dict) else {}
            price = o.get("price", o.get("lowPrice", spec.get("price")))
            cur = o.get("priceCurrency") or spec.get("priceCurrency")
            in_stock = "outofstock" not in str(o.get("availability", "")).lower().replace(" ", "")
            if price not in (None, ""):
                offers.append((price, cur, in_stock))
    return offers


# --- prix ---------------------------------------------------------------------------------------
_CUR_ALIASES = {"DT": "TND", "DNT": "TND", "TD": "TND", "TND": "TND", "€": "EUR", "$": "USD", "£": "GBP", "US$": "USD"}
_NUM = re.compile(r"\d[\d\s  .,']*\d|\d")


def norm_currency(c: Any) -> Optional[str]:
    if not c:
        return None
    s = str(c).strip().upper().replace(" ", "")
    if re.search(r"DINAR|د\.?ت|دينار", str(c), re.I):
        return "TND"
    if s in _CUR_ALIASES:
        return _CUR_ALIASES[s]
    return s if re.fullmatch(r"[A-Z]{3}", s) else None


def currency_in_text(text: str) -> Optional[str]:
    t = text or ""
    m = re.search(r"(?<![A-Za-z])(TND|DNT|DT|TD|EUR|USD|GBP|MAD|DZD|CHF|AED|SAR)(?![A-Za-z])|(€|£|\$)|(د\.ت|دينار)", t, re.I)
    return norm_currency(m.group(0)) if m else None


def parse_amount(value: Any, currency: Optional[str] = None) -> Optional[float]:
    """Nombre -> float > 0. Gère « 1 299,90 », « 129.000 » (TND : 3 décimales = millimes), « 1.299 » (autre devise : milliers)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        return v if 0 < v < 1e7 else None
    m = _NUM.search(str(value))
    if not m:
        return None
    tok = re.sub(r"[\s  ']", "", m.group(0))
    if "," in tok and "." in tok:
        dec = "," if tok.rfind(",") > tok.rfind(".") else "."
        tok = tok.replace("," if dec == "." else ".", "").replace(dec, ".")
    elif "," in tok or "." in tok:
        sep = "," if "," in tok else "."
        if tok.count(sep) > 1:
            tok = tok.replace(sep, "")
        else:
            whole, frac = tok.split(sep)
            tok = whole + frac if (len(frac) == 3 and currency != "TND" and whole not in ("", "0")) else f"{whole or '0'}.{frac}"
    try:
        v = float(tok)
    except ValueError:
        return None
    return v if 0 < v < 1e7 else None


def to_tnd(amount: Optional[float], currency: Optional[str], host: str, fx: dict) -> tuple[Optional[float], Optional[str]]:
    """(prix en TND | None, note). Jamais de taux inventé : sans taux configuré -> None (la page demande le prix)."""
    if amount is None:
        return None, None
    if currency is None:
        if host.endswith(".tn"):
            return amount, "Currency not shown on the page; assumed TND because this is a .tn website."
        return None, None
    if currency == "TND":
        return amount, None
    rate = (fx or {}).get(currency)
    if rate and rate > 0:
        return round(amount * rate, 2), f"Converted from {amount:g} {currency} at {rate:g} TND per {currency}."
    return None, None


# --- catégorie d'après le titre (contrôle de cohérence avec P1, pas une prédiction) ---------------------
def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


_KW = {
    "SHOES": "shoe sneaker boot bottine sandal loafer moccasin mocassin escarpin ballerine chaussure slipper espadrille claquette mule sabot "
             "حذاء احذية أحذية صندل صباط",
    "OUTERWEAR": "jacket coat blazer parka trench windbreaker bomber puffer anorak veste manteau doudoune blouson impermeable جاكيت معطف سترة كبوت",
    "DRESS": "dress gown jumpsuit romper robe combinaison combishort abaya kaftan caftan فستان",
    "BOTTOM": "pant trouser jean short skirt legging jogger joggers sweatpants chino bermuda pantalon jupe سروال بنطلون تنورة",
    "TOP": "t-shirt tshirt tee shirt blouse top sweater sweatshirt hoodie pullover jumper polo tank cardigan pull chemise tricot debardeur "
           "sweat bodysuit تيشيرت قميص بلوزة كنزة بلوفر",
    "ACCESSORY": "bag handbag backpack purse wallet watch belt hat cap beanie scarf sunglasses glasses jewelry jewellery necklace bracelet earring "
                 "sac montre ceinture chapeau casquette echarpe lunettes bijou collier bague حقيبة ساعة حزام نظارة قبعة",
}
_KW_RE = {slot: re.compile(r"(?<!\w)(?:%s)(?:s|es|x)?(?!\w)" % "|".join(re.escape(_fold(k)) for k in words.split()))
          for slot, words in _KW.items()}
# expressions où un mot-clé n'est PAS le vêtement : manches courtes, « en jean » (matière), « jean jacket »...
_STRIP = re.compile(r"short[\s-]?sleeve\w*|cap[\s-]?sleeve\w*|manches?\s+courtes?|long[\s-]?sleeve\w*|manches?\s+longues?"
                    r"|(?:en|de|in|du)\s+jeans?(?!\w)|jeans?(?=\s+(?:jacket|coat|shirt|dress|vest|blazer|veste|chemise|robe)(?!\w))")


def guess_slot(text: str) -> Optional[str]:
    """TOP/BOTTOM/DRESS/OUTERWEAR/SHOES/ACCESSORY d'après titre/catégorie (FR/EN/AR), ou None si absent OU ambigu
    (« jean jacket », « dress shirt »...). None = on ne contredit pas P1."""
    t = _STRIP.sub(" ", _fold(text))
    hits = {slot for slot, rx in _KW_RE.items() if rx.search(t)}
    return next(iter(hits)) if len(hits) == 1 else None


# =============================================================== 3. page produit
@dataclass
class ProductPage:
    url: str
    host: str
    title: str = ""
    brand: str = ""
    price: Optional[float] = None            # prix tel qu'affiché (devise `currency`)
    currency: Optional[str] = None
    price_tnd: Optional[float] = None        # None : devise inconnue/sans taux
    price_note: Optional[str] = None
    availability: bool = True
    category_text: str = ""
    image_urls: list[str] = field(default_factory=list)

    def public(self) -> dict:
        """Ce qui est renvoyé au client quand il manque le prix (aucune URL d'image distante)."""
        return {"title": self.title, "brand": self.brand, "host": self.host, "price": self.price, "currency": self.currency}


def extract_product(html: str, final_url: str, fx: Optional[dict] = None) -> ProductPage:
    """JSON-LD Product > OpenGraph/`product:*` > microdata. Lève `no_product_found` si la page n'est pas une fiche produit."""
    scan = _Scan()
    try:
        scan.feed(html)
        scan.close()
    except Exception:                                                       # HTML cassé : on garde ce qui a été lu
        log.debug("html parse stopped early", exc_info=True)
    host = (urlsplit(final_url).hostname or "").lower()
    tld_default = "TND" if host.endswith(".tn") else None                  # « 79,500 » = 79.5 dinars sur un site .tn sans devise
    m = scan.meta

    prods = [n for raw in scan.jsonld for root in _jsonld_nodes(raw) for n in _walk(root)
             if _types(n) & {"product", "productgroup"} and n.get("name")]
    prods.sort(key=lambda n: 0 if n.get("offers") or n.get("hasVariant") else 1)       # celui qui a une offre d'abord
    prod = prods[0] if prods else {}

    title = _text(prod.get("name")) or m.get("og:title") or scan.micro.get("name") or " ".join(scan.title.split())
    brand = _text(prod.get("brand")) or m.get("product:brand") or m.get("og:brand") or ""
    category_text = _text(prod.get("category")) or m.get("product:category", "")

    amount, cur, in_stock = None, None, True
    offers = _ld_offers(prod) if prod else []
    if offers:
        pick = next((o for o in offers if o[2]), offers[0])
        in_stock = pick[2]
        cur = norm_currency(pick[1])
        amount = parse_amount(pick[0], cur or tld_default)
    if amount is None:                                                       # OpenGraph / microdata
        raw = m.get("product:price:amount") or m.get("og:price:amount") or scan.micro.get("price") or m.get("price")
        cur = norm_currency(m.get("product:price:currency") or m.get("og:price:currency") or scan.micro.get("pricecurrency")
                            or m.get("pricecurrency")) or currency_in_text(str(raw or ""))
        amount = parse_amount(raw, cur or tld_default)
        avail = (m.get("product:availability") or m.get("og:availability") or "").lower().replace(" ", "")
        in_stock = "outofstock" not in avail

    is_product = bool(prod) or amount is not None or "product" in m.get("og:type", "").lower()
    if not is_product or not title:
        raise _err("no_product_found", "We could not find a product on this page. Open the product's own page (the one showing "
                                       "its price) and copy that link, or upload a photo instead.")

    imgs: list[str] = []
    for u in _ld_images(prod.get("image")) + [m.get("og:image:secure_url", ""), m.get("og:image", ""), m.get("twitter:image", ""),
                                               m.get("image", ""), scan.micro.get("image", "")]:
        if u:
            full = urljoin(final_url, u.strip())
            if urlsplit(full).scheme in ("http", "https") and full not in imgs:
                imgs.append(full)

    price_tnd, note = to_tnd(amount, cur, host, fx or {})
    return ProductPage(url=final_url, host=host, title=title[:200], brand=brand[:80], price=amount, currency=cur, price_tnd=price_tnd,
                       price_note=note, availability=in_stock, category_text=category_text[:200], image_urls=imgs[:8])


def fetch_product_page(url: str, fx: Optional[dict] = None) -> ProductPage:
    """URL -> ProductPage. Lève ShouldIBuyError(bad_link | link_unreachable | no_product_found)."""
    final_url, hdrs, body, _ = safe_get(url, max_bytes=MAX_HTML, accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.5")
    ctype = hdrs.get("Content-Type", "")
    if "html" not in ctype.lower() and b"<html" not in body[:2048].lower():
        raise _err("no_product_found", "This link is not a web page. Open the product's own page and copy that link.")
    return extract_product(_decode(body, ctype), final_url, fx)


_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF", b"GIF8")        # JPEG, PNG, WebP (RIFF....WEBP), GIF


def fetch_image(image_url: str, referer: Optional[str] = None) -> Optional[bytes]:
    """Octets d'une image JPEG/PNG/WebP/GIF, ou None (échec, trop grosse, pas une image). Même contrôles réseau."""
    try:
        _, hdrs, body, truncated = safe_get(image_url, max_bytes=MAX_IMAGE, accept="image/jpeg,image/png,image/webp,image/*;q=0.5",
                                            referer=referer)
    except ShouldIBuyError as e:
        log.info("image import skipped: %s", e.code)
        return None
    if truncated or len(body) < 1024 or not body.startswith(_MAGIC) or (body[:4] == b"RIFF" and body[8:12] != b"WEBP"):
        return None
    return body
