"""Public, staging-only Stripe Checkout for test donations (no fulfillment)."""
import json
import os
import re
import secrets
from decimal import Decimal
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

_ORIGIN = "https://staging.graviquest.com"
_API = "https://api.stripe.com/v1/checkout/sessions"
_PURPOSE = "graviquest_staging_donation"
_SESSION_ID = re.compile(r"cs_test_[A-Za-z0-9_]{10,250}")
_TEST_KEY = re.compile(r"(?:sk|rk)_test_[A-Za-z0-9_]{10,250}")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _key(request):
    if not getattr(settings, "GRAVIQUEST_STAGING", False):
        return None
    if request.get_host() != "staging.graviquest.com":
        return None
    key = os.environ.get("GQ_STAGING_DONATION_STRIPE_KEY", "")
    return key if _TEST_KEY.fullmatch(key) else None


def _unavailable():
    return JsonResponse({"error": "Test checkout unavailable"}, status=503)


def _stripe(key, *, session_id=None, data=None):
    url = _API + ("/" + session_id if session_id else "")
    request = Request(url, data=urlencode(data).encode() if data else None,
                      headers={"Authorization": "Bearer " + key,
                               "Content-Type": "application/x-www-form-urlencoded"})
    with build_opener(_NoRedirect()).open(request, timeout=12) as response:
        return json.load(response)


def _limited(request, action, limit):
    # Bound anonymous traffic without trusting caller-supplied forwarding headers.
    bucket = "stage-donation:" + action + ":" + request.META.get("REMOTE_ADDR", "unknown")
    cache.add(bucket, 0, timeout=60)
    try:
        return cache.incr(bucket) > limit
    except ValueError:
        return False


@never_cache
@require_GET
def donation_csrf(request):
    if not _key(request):
        return _unavailable()
    if not request.session.get("stage_donation_nonce"):
        request.session["stage_donation_nonce"] = secrets.token_urlsafe(24)
    return JsonResponse({"csrfToken": get_token(request)})


@never_cache
@require_POST
@csrf_protect
def donation_checkout(request):
    key = _key(request)
    if not key:
        return _unavailable()
    if not request.session.get("stage_donation_nonce"):
        return JsonResponse({"error": "Start from the Support page"}, status=403)
    if _limited(request, "create", 30):
        return JsonResponse({"error": "Try again later"}, status=429)
    if request.content_type != "application/json" or len(request.body) > 1024:
        return JsonResponse({"error": "Invalid donation"}, status=400)
    try:
        form = json.loads(request.body)
        amount, frequency = form["amount"], form["frequency"]
        if (not isinstance(amount, str) or not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,2})?", amount)
                or frequency not in ("once", "monthly")):
            raise ValueError()
        cents = int(Decimal(amount) * 100)
        if not 100 <= cents <= 100000:
            raise ValueError()
    except (ValueError, TypeError, KeyError, UnicodeError):
        return JsonResponse({"error": "Invalid donation"}, status=400)
    data = {
        "mode": "subscription" if frequency == "monthly" else "payment",
        "payment_method_types[0]": "card",
        "line_items[0][price_data][currency]": "eur",
        "line_items[0][price_data][unit_amount]": str(cents),
        "line_items[0][price_data][product_data][name]": "GraviQuest test donation",
        "line_items[0][quantity]": "1",
        "success_url": _ORIGIN + "/support?checkout=success&session_id={CHECKOUT_SESSION_ID}",
        "cancel_url": _ORIGIN + "/support?checkout=cancel",
        "metadata[purpose]": _PURPOSE,
    }
    if frequency == "monthly":
        data["line_items[0][price_data][recurring][interval]"] = "month"
    try:
        result = _stripe(key, data=data)
        sid, url = result["id"], result["url"]
        target = urlsplit(url)
        if (result.get("livemode") is not False or not _SESSION_ID.fullmatch(sid)
                or target.scheme != "https" or target.netloc != "checkout.stripe.com"):
            return _unavailable()
    except (URLError, OSError, ValueError, TypeError, KeyError):
        return _unavailable()
    ids = request.session.get("stage_donation_sessions", [])
    request.session["stage_donation_sessions"] = (ids + [sid])[-10:]
    return JsonResponse({"url": url})


@never_cache
@require_GET
def donation_status(request):
    key = _key(request)
    if not key:
        return _unavailable()
    sid = request.GET.get("session_id", "")
    if not _SESSION_ID.fullmatch(sid) or sid not in request.session.get("stage_donation_sessions", []):
        return JsonResponse({"error": "Unknown test checkout"}, status=404)
    if _limited(request, "status", 60):
        return JsonResponse({"error": "Try again later"}, status=429)
    try:
        result = _stripe(key, session_id=sid)
        if (result.get("livemode") is not False or result.get("id") != sid
                or result.get("metadata", {}).get("purpose") != _PURPOSE
                or result.get("currency") != "eur"):
            return _unavailable()
        return JsonResponse({"paid": result.get("status") == "complete"
                             and result.get("payment_status") == "paid"})
    except (URLError, OSError, ValueError, TypeError, KeyError):
        return _unavailable()
