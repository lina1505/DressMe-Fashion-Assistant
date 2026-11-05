"""Tests du chemin « lien produit » : sécurité réseau (SSRF), extraction HTML, prix, route + pipeline.
Aucun accès Internet, aucun modèle : le réseau est simulé, ou testé contre un petit serveur local.
Lancer :  cd dressmebackend && python -m pytest tests/test_purchase_link.py -q
"""
from __future__ import annotations

import gzip
import io
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit

import numpy as np
import pytest

from app.contracts.purchase import ShouldIBuyError
from app.modules.purchase import link_import as li
from app.modules.purchase import provider as provider_mod
from app.modules.purchase import service
from app.modules.purchase.provider import PhotoAnalysis
from test_purchase import UID, FakeBackends, _unit, _vec, require_user          # noqa: E402  (fixtures du fichier voisin)


def code_of(fn, *a, **kw):
    with pytest.raises(ShouldIBuyError) as e:
        fn(*a, **kw)
    return e.value.code


# =============================================================== 1. URL + réseau
@pytest.mark.parametrize("raw", [
    "https://www.zara.com/tn/fr/robe-p123.html", "boutique.tn/produit/robe", "http://shop.example.com:80/x?y=1#frag",
])
def test_valid_links(raw):
    p = li.parse_link(raw)
    assert p.scheme in ("http", "https") and p.fragment == ""


@pytest.mark.parametrize("raw", [
    "", "   ", "javascript:alert(1)", "file:///etc/passwd", "ftp://x.com/a", "https://user:pw@shop.com/a",
    "https://shop.com:8080/a", "http://localhost/admin", "http://foo.localhost/", "http://printer.local/", "https://a b.com/",
    "http://x/" + "a" * 3000,
])
def test_invalid_links_are_rejected(raw):
    assert code_of(li.parse_link, raw) == "bad_link"


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "172.16.0.9", "169.254.169.254", "100.64.0.1",
                                  "0.0.0.0", "::1", "fe80::1", "fd00::1", "::ffff:127.0.0.1"])
def test_private_addresses_are_blocked(host):
    assert code_of(li.resolve_public, host, 80) == "bad_link"


def test_decimal_ip_and_dns_to_private_are_blocked(monkeypatch):
    import socket
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p, **k: [(2, 1, 6, "", ("127.0.0.1", p))])      # « 2130706433 », DNS piégé
    assert code_of(li.resolve_public, "2130706433", 80) == "bad_link"
    assert code_of(li.resolve_public, "evil.example.com", 80) == "bad_link"
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p, **k: [(2, 1, 6, "", ("93.184.216.34", p)), (2, 1, 6, "", ("10.0.0.1", p))])
    assert code_of(li.resolve_public, "mixed.example.com", 80) == "bad_link"          # UNE adresse privée suffit à refuser
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p, **k: [(2, 1, 6, "", ("93.184.216.34", p))])
    assert li.resolve_public("ok.example.com", 80) == ["93.184.216.34"]


def test_redirect_to_internal_address_is_blocked(monkeypatch):
    calls = []

    def fake(p, ip, headers, deadline, max_bytes):
        calls.append(ip)
        return 302, {"Location": "http://169.254.169.254/latest/meta-data"}, b"", False
    monkeypatch.setattr(li, "_request_once", fake)
    assert code_of(li.safe_get, "http://93.184.216.34/p", max_bytes=1000, accept="*/*") == "bad_link"
    assert calls == ["93.184.216.34"]                                                 # la 2e requête n'a JAMAIS été envoyée


def test_redirect_loop_and_http_errors(monkeypatch):
    monkeypatch.setattr(li, "_request_once", lambda *a: (301, {"Location": "/again"}, b"", False))
    assert code_of(li.safe_get, "http://93.184.216.34/p", max_bytes=1000, accept="*/*") == "link_unreachable"
    monkeypatch.setattr(li, "_request_once", lambda *a: (403, {}, b"", False))
    with pytest.raises(ShouldIBuyError) as e:
        li.safe_get("http://93.184.216.34/p", max_bytes=1000, accept="*/*")
    assert e.value.code == "link_unreachable" and "photo" in e.value.message


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        if self.path == "/gz":
            body = gzip.compress(b"<html>" + b"A" * 5000 + b"</html>")
            self.send_response(200); self.send_header("Content-Encoding", "gzip")
        elif self.path == "/bomb":                                                     # 60 Mo décompressés, ~60 Ko compressés
            body = gzip.compress(b"\0" * (60 * 1024 * 1024), 9)
            self.send_response(200); self.send_header("Content-Encoding", "gzip")
        elif self.path == "/big":
            body = b"B" * 400_000
            self.send_response(200)
        elif self.path == "/br":
            body = b"x"
            self.send_response(200); self.send_header("Content-Encoding", "br")
        else:
            body = b"hello"
            self.send_response(200)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)


@pytest.fixture(scope="module")
def local_server():
    srv = HTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


def _get(port, path, max_bytes):
    return li._request_once(urlsplit(f"http://shop.test:{port}{path}"), "127.0.0.1", {"User-Agent": "t", "Accept-Encoding": "gzip"},
                            time.monotonic() + 10, max_bytes)


def test_real_socket_gzip_and_limits(local_server):
    st, _, body, trunc = _get(local_server, "/gz", 100_000)
    assert st == 200 and body.startswith(b"<html>A") and not trunc
    st, _, body, trunc = _get(local_server, "/big", 1000)
    assert len(body) == 1000 and trunc
    t0 = time.monotonic()
    st, _, body, trunc = _get(local_server, "/bomb", 1_000_000)
    assert len(body) == 1_000_000 and trunc and time.monotonic() - t0 < 3              # borné, pas de 60 Mo en mémoire
    assert code_of(_get, local_server, "/br", 1000) == "link_unreachable"
    with pytest.raises(ShouldIBuyError):                                                # port fermé
        li._request_once(urlsplit("http://shop.test:1/"), "127.0.0.1", {}, time.monotonic() + 3, 100)


# =============================================================== 2. prix
@pytest.mark.parametrize("value,cur,expected", [
    ("129.000", "TND", 129.0), ("129,000 DT", "TND", 129.0), ("1 299,500 TND", "TND", 1299.5), ("89.90", "TND", 89.9),
    ("1.299", "EUR", 1299.0), ("1,299.00", "USD", 1299.0), ("1.299,90", "EUR", 1299.9), ("49,99 €", "EUR", 49.99),
    (35, "TND", 35.0), (35.5, None, 35.5), ("", None, None), ("gratuit", None, None), (0, None, None), ("-5", None, 5.0),
    (True, None, None), (None, None, None),
])
def test_parse_amount(value, cur, expected):
    assert li.parse_amount(value, cur) == expected


def test_currency_detection():
    assert [li.currency_in_text(t) for t in ("129 DT", "129,000 TND", "49 €", "$19.99", "199 د.ت", "129")] == ["TND", "TND", "EUR", "USD", "TND", None]
    assert [li.norm_currency(c) for c in ("tnd", "DT", "eur", "€", "xx", None, "")] == ["TND", "TND", "EUR", "EUR", None, None, None]


def test_to_tnd_never_invents_a_rate():
    assert li.to_tnd(100.0, "TND", "a.com", {}) == (100.0, None)
    assert li.to_tnd(50.0, "EUR", "a.com", {}) == (None, None)
    v, note = li.to_tnd(50.0, "EUR", "a.com", {"EUR": 3.0})
    assert v == 150.0 and "EUR" in note
    v, note = li.to_tnd(80.0, None, "shop.tn", {})
    assert v == 80.0 and "assumed TND" in note
    assert li.to_tnd(80.0, None, "shop.com", {}) == (None, None)


# =============================================================== 3. extraction (formes réelles de boutiques)
LD_WOO = """<html><head><title>Robe longue noire - Boutique</title>
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"WebSite","name":"Boutique"},
{"@type":"Product","name":"Robe longue noire","brand":{"@type":"Brand","name":"Zena"},"category":"Robes",
 "image":["/img/robe1.jpg","//cdn.shop.tn/img/robe2.jpg"],
 "offers":{"@type":"Offer","price":"129.000","priceCurrency":"TND","availability":"https://schema.org/InStock"}}]}</script></head><body></body></html>"""

LD_SHOPIFY = """<html><head><meta property="og:image" content="https://cdn.shopify.com/a.jpg">
<script type="application/ld+json">{"@type":"Product","name":"Slim Jeans","image":"https://cdn.shopify.com/b.jpg",
"offers":[{"@type":"Offer","price":"59.00","priceCurrency":"EUR","availability":"OutOfStock"},
          {"@type":"Offer","price":"64.00","priceCurrency":"EUR","availability":"InStock"}]}</script></head></html>"""

OG_PRESTA = """<html><head><title>Veste en jean</title><meta property="og:type" content="product">
<meta property="og:title" content="Veste en jean oversize"><meta property="og:image" content="https://shop.tn/v.jpg">
<meta property="product:price:amount" content="189.000"><meta property="product:price:currency" content="TND"></head></html>"""

MICRODATA = """<html><head><title>Sandales</title></head><body><div itemscope itemtype="https://schema.org/Product">
<h1 itemprop="name">Sandales cuir</h1><img itemprop="image" src="/s.jpg"><span itemprop="price">79,500</span> <small>DT</small>
<meta itemprop="priceCurrency" content="TND"></div></body></html>"""

ARTICLE = """<html><head><title>10 looks de l'été</title><meta property="og:type" content="article">
<meta property="og:image" content="https://blog.com/x.jpg"></head><body>no product</body></html>"""

JS_SHELL = """<html><head><title>Loading</title></head><body><div id="root"></div><script src="/app.js"></script></body></html>"""


def test_extract_jsonld_graph_with_relative_and_protocol_relative_images():
    p = li.extract_product(LD_WOO, "https://shop.tn/produit/robe")
    assert (p.title, p.brand, p.price, p.currency, p.price_tnd) == ("Robe longue noire", "Zena", 129.0, "TND", 129.0)
    assert p.image_urls == ["https://shop.tn/img/robe1.jpg", "https://cdn.shop.tn/img/robe2.jpg"] and p.availability
    assert p.category_text == "Robes" and p.host == "shop.tn"


def test_extract_prefers_in_stock_offer_and_dedups_images():
    p = li.extract_product(LD_SHOPIFY, "https://x.myshopify.com/p")
    assert p.price == 64.0 and p.currency == "EUR" and p.price_tnd is None and p.availability
    assert p.image_urls == ["https://cdn.shopify.com/b.jpg", "https://cdn.shopify.com/a.jpg"]
    p = li.extract_product(LD_SHOPIFY, "https://x.myshopify.com/p", fx={"EUR": 3.5})
    assert p.price_tnd == 224.0 and "Converted" in p.price_note


def test_extract_out_of_stock_only():
    html = LD_SHOPIFY.replace('"InStock"', '"OutOfStock"')
    assert li.extract_product(html, "https://a.com/p").availability is False


def test_extract_opengraph_product_meta():
    p = li.extract_product(OG_PRESTA, "https://shop.tn/veste")
    assert (p.title, p.price, p.price_tnd, p.image_urls) == ("Veste en jean oversize", 189.0, 189.0, ["https://shop.tn/v.jpg"])


def test_extract_microdata_text_price():
    p = li.extract_product(MICRODATA, "https://shop.tn/s")
    assert p.title == "Sandales cuir" and p.price == 79.5 and p.currency == "TND" and p.image_urls == ["https://shop.tn/s.jpg"]


@pytest.mark.parametrize("html", [ARTICLE, JS_SHELL, "", "<html>", "\x00\x01 garbage <<<"])
def test_non_product_pages_raise_no_product_found(html):
    assert code_of(li.extract_product, html, "https://a.com/x") == "no_product_found"


def test_broken_jsonld_is_ignored_not_fatal():
    html = '<html><head><script type="application/ld+json">{not json</script><meta property="og:type" content="product">' \
           '<meta property="og:title" content="T"><meta property="product:price:amount" content="10"><meta property="product:price:currency" content="TND"></head></html>'
    assert li.extract_product(html, "https://a.com/x").price_tnd == 10.0


def test_product_without_price_is_still_a_product():
    html = '<html><head><meta property="og:type" content="product"><meta property="og:title" content="Chemise"><meta property="og:image" content="/c.jpg"></head></html>'
    p = li.extract_product(html, "https://shop.com/c")
    assert p.price is None and p.price_tnd is None and p.title == "Chemise"


def test_hostile_page_content_stays_plain_text():
    html = LD_WOO.replace("Robe longue noire", "<img src=x onerror=alert(1)>").replace('"/img/robe1.jpg"', '"javascript:alert(1)"')
    p = li.extract_product(html, "https://shop.tn/p")
    assert all(u.startswith(("http://", "https://")) for u in p.image_urls)           # pas d'URL javascript:


# =============================================================== 4. indice de catégorie
@pytest.mark.parametrize("text,slot", [
    ("Robe longue noire", "DRESS"), ("Slim Jeans homme", "BOTTOM"), ("Short en lin", "BOTTOM"), ("Chemise à manches courtes", "TOP"),
    ("T-shirt short sleeve", "TOP"), ("Sneakers blanches", "SHOES"), ("Veste en jean oversize", "OUTERWEAR"), ("Denim jacket", "OUTERWEAR"),
    ("Sac à main cuir", "ACCESSORY"), ("Montre classique", "ACCESSORY"), ("فستان سهرة", "DRESS"), ("حذاء رياضي", "SHOES"),
    ("Jean jacket", "OUTERWEAR"), ("Pantalon en jean", "BOTTOM"), ("Jeans slim", "BOTTOM"), ("Jean shorts", "BOTTOM"), ("Dress shirt", None), ("Ensemble veste + pantalon", None), ("Produit mystère", None), ("", None),
    ("Cap sleeve top", "TOP"),
])
def test_guess_slot(text, slot):
    assert li.guess_slot(text) == slot


# =============================================================== 5. fetch_image
def test_fetch_image_checks_magic_and_size(monkeypatch):
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 2000
    def mk(body, trunc=False): return lambda *a, **k: ("u", {}, body, trunc)
    monkeypatch.setattr(li, "safe_get", mk(png)); assert li.fetch_image("http://x/a.png") == png
    monkeypatch.setattr(li, "safe_get", mk(b"<html>" + b"0" * 2000)); assert li.fetch_image("http://x/a") is None
    monkeypatch.setattr(li, "safe_get", mk(b"RIFF1234AVI " + b"0" * 2000)); assert li.fetch_image("http://x/a") is None
    monkeypatch.setattr(li, "safe_get", mk(b"RIFF1234WEBP" + b"0" * 2000)); assert li.fetch_image("http://x/a") is not None
    monkeypatch.setattr(li, "safe_get", mk(png, True)); assert li.fetch_image("http://x/a") is None          # trop gros
    monkeypatch.setattr(li, "safe_get", mk(b"\xff\xd8\xff")); assert li.fetch_image("http://x/a") is None     # trop petit
    def boom(*a, **k): raise ShouldIBuyError("link_unreachable", "x")
    monkeypatch.setattr(li, "safe_get", boom); assert li.fetch_image("http://x/a") is None


# =============================================================== 6. service + route (pipeline complet, réseau simulé)
class FakeImporter:
    """Remplace link_import pour le service : mêmes 3 fonctions, pages/images en mémoire."""
    def __init__(self, pages, images):
        self.pages, self.images, self.fetched = pages, images, []
    def fetch_product_page(self, url, fx=None):
        if url not in self.pages:
            raise ShouldIBuyError("link_unreachable", "nope")
        return self.pages[url]
    def fetch_image(self, image_url, referer=None):
        self.fetched.append(image_url)
        return self.images.get(image_url)
    guess_slot = staticmethod(li.guess_slot)


def page(**kw):
    base = dict(url="https://shop.tn/robe", host="shop.tn", title="Robe longue noire", brand="Zena", price=129.0, currency="TND",
                price_tnd=129.0, image_urls=["https://shop.tn/1.jpg"])
    base.update(kw)
    return li.ProductPage(**base)


class LinkBackends(FakeBackends):
    """analyze_photo choisit la catégorie d'après le contenu de l'image factice."""
    def analyze_photo(self, image_bytes):
        cat = {b"bottom": "BOTTOM", b"dress": "DRESS", b"bag": "ACCESSORY", b"junk": "BOOM"}.get(image_bytes, "TOP")
        if image_bytes == b"boom":
            raise RuntimeError("model crashed")
        return PhotoAnalysis(category=None if cat == "ACCESSORY" else cat, colors=["black"], embedding=_unit(_vec(55)),
                             confidence=0.2 if image_bytes == b"blurry" else 0.9)


@pytest.fixture
def lc(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.routes.purchase import register_purchase_errors, router
    fb = LinkBackends()
    monkeypatch.setattr(service, "RepoBackends", lambda: fb)
    monkeypatch.setattr(provider_mod, "RepoBackends", lambda: fb)
    service._cfg = service._scorer = None
    service._link_hits.clear()
    imp = FakeImporter({"https://shop.tn/robe": page(), "https://shop.tn/noprice": page(price=None, price_tnd=None),
                        "https://shop.com/eur": page(host="shop.com", price=50.0, currency="EUR", price_tnd=None),
                        "https://shop.tn/bag": page(title="Sac à main cuir"), "https://shop.tn/gone": page(availability=False),
                        "https://shop.tn/jeans": page(title="Slim Jeans", image_urls=["https://shop.tn/top.jpg", "https://shop.tn/bot.jpg"]),
                        "https://shop.tn/lies": page(title="Slim Jeans", image_urls=["https://shop.tn/top.jpg"]),
                        "https://shop.tn/noimg": page(image_urls=[]), "https://shop.tn/badimg": page(image_urls=["https://shop.tn/x.jpg"]),
                        "https://shop.tn/bagimg": page(title="Objet", image_urls=["https://shop.tn/bag.jpg"]),
                        "https://shop.tn/second": page(image_urls=["https://shop.tn/dead.jpg", "https://shop.tn/1.jpg"])},
                       {"https://shop.tn/1.jpg": b"top", "https://shop.tn/top.jpg": b"top", "https://shop.tn/bot.jpg": b"bottom",
                        "https://shop.tn/bag.jpg": b"bag"})
    monkeypatch.setattr(service, "link_import", imp)
    app = FastAPI(); register_purchase_errors(app); app.include_router(router)
    app.dependency_overrides[require_user] = lambda: uuid.UUID(UID)
    c = TestClient(app); c.fb, c.imp = fb, imp
    return c


def post(c, **body):
    return c.post("/api/purchase/should-i-buy", json=body)


def test_link_happy_path_runs_the_same_pipeline_and_saves_nothing(lc):
    before = list(lc.fb.items)
    r = post(lc, url="https://shop.tn/robe")
    assert r.status_code == 200, r.text
    j = r.json(); c = j["candidate"]
    assert j["path"] == "link" and c["source"] == "link" and c["title"] == "Robe longue noire" and c["price_tnd"] == 129
    assert c["url"] == "https://shop.tn/robe" and c["image_url"] and "embedding" not in c and "analysis" not in c
    assert j["decision"]["verdict"] in ("Recommended", "Think Twice", "Not Recommended") and j["decision"]["compatible_outfits"]
    assert lc.fb.items == before and lc.fb.saved == []


def test_price_typed_by_user_beats_page_price_and_gates_budget(lc):
    j = post(lc, url="https://shop.tn/robe", price_tnd=9999).json()
    assert j["candidate"]["price_tnd"] == 9999 and "budget_gate" in j["decision"]["rules_triggered"]
    assert j["candidate"]["price_note"] == "Price entered by you."


def test_missing_price_asks_for_it_then_succeeds(lc):
    r = post(lc, url="https://shop.tn/noprice")
    d = r.json()["detail"]
    assert r.status_code == 422 and d["code"] == "price_required" and d["extracted"]["title"] == "Robe longue noire" and d["request_id"]
    assert lc.imp.fetched == []                                                         # pas de téléchargement d'image avant d'avoir le prix
    assert post(lc, url="https://shop.tn/noprice", price_tnd=80).status_code == 200


def test_foreign_currency_without_rate_asks_in_tnd(lc):
    d = post(lc, url="https://shop.com/eur").json()["detail"]
    assert d["code"] == "price_required" and "50 EUR" in d["message"] and d["extracted"]["currency"] == "EUR"


def test_accessory_by_title_or_by_image_is_unsupported(lc):
    r = post(lc, url="https://shop.tn/bag"); assert r.json()["detail"]["code"] == "unsupported_category" and lc.imp.fetched == []
    assert post(lc, url="https://shop.tn/bagimg").json()["detail"]["code"] == "unsupported_category"


def test_picks_the_image_that_matches_the_title(lc):
    j = post(lc, url="https://shop.tn/jeans").json()                                    # 1re image = haut (modèle portant un t-shirt)
    assert j["candidate"]["category"] == "BOTTOM" and "low_photo_confidence_cap" not in j["decision"]["rules_triggered"]
    assert lc.imp.fetched == ["https://shop.tn/top.jpg", "https://shop.tn/bot.jpg"]


def test_title_image_contradiction_caps_the_verdict_and_says_why(lc):
    j = post(lc, url="https://shop.tn/lies").json()
    assert j["decision"]["verdict"] != "Recommended" and "low_photo_confidence_cap" in j["decision"]["rules_triggered"]
    assert any("product picture" in x for x in j["decision"]["reasons"])


def test_dead_first_image_falls_back_to_next(lc):
    assert post(lc, url="https://shop.tn/second").status_code == 200


def test_no_usable_image_is_a_clear_error(lc):
    assert post(lc, url="https://shop.tn/noimg").json()["detail"]["code"] == "link_image_unusable"
    assert post(lc, url="https://shop.tn/badimg").json()["detail"]["code"] == "link_image_unusable"


def test_unavailable_product_adds_heads_up(lc):
    assert any("unavailable" in x for x in post(lc, url="https://shop.tn/gone").json()["decision"]["reasons"])


def test_unreachable_page_error(lc):
    r = post(lc, url="https://shop.tn/unknown"); assert r.status_code == 422 and r.json()["detail"]["code"] == "link_unreachable"


def test_exactly_one_input(lc):
    assert post(lc, url="https://shop.tn/robe", product_id="fresh").json()["detail"]["code"] == "bad_request"
    assert post(lc, price_tnd=5).json()["detail"]["code"] == "bad_request"


@pytest.mark.parametrize("url", ["http://127.0.0.1/admin", "http://169.254.169.254/latest/meta-data", "http://[::1]/", "http://localhost:8000/docs",
                                 "file:///etc/passwd", "http://10.0.0.1/"])
def test_route_blocks_internal_targets_with_the_real_importer(lc, monkeypatch, url):
    monkeypatch.setattr(service, "link_import", li)                                     # vrai module, vrai garde SSRF, aucun réseau atteint
    r = post(lc, url=url)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_link"


def test_rate_limit(lc):
    service.get_runtime()[0].link_rate_limit = 2
    assert [post(lc, url="https://shop.tn/robe").status_code for _ in range(3)] == [200, 200, 429]
    assert post(lc, product_id="fresh").status_code == 200                              # le catalogue n'est pas concerné


def test_thumbnail_is_inline_jpeg_and_falls_back_on_junk():
    from PIL import Image
    buf = io.BytesIO(); Image.new("RGB", (900, 1200), (200, 30, 90)).save(buf, "PNG")
    out = service._thumbnail(buf.getvalue(), "https://remote/x.jpg")
    assert out.startswith("data:image/jpeg;base64,") and len(out) < 60_000
    assert service._thumbnail(b"not an image", "https://remote/x.jpg") == "https://remote/x.jpg"
