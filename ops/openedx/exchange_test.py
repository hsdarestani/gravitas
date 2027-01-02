from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qsl, urlparse

import graviquest_identity as adapter
import requests
from core import openedx_sso
from core import test_oidc_sso as base
from core.email_verification import mark_email_verified
from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.test import override_settings
from social_core.backends.open_id_connect import OpenIdConnectAuth
from social_core.tests.models import TestStorage
from social_core.tests.strategy import TestStrategy


class EdxExchange(base.NextcloudOIDCSSOTests):
    @override_settings(
        PUBLIC_BASE_URL="https://graviquest.com",
        GRAVIQUEST_STAGING=False,
        OPENEDX_ENABLED=True,
        OPENEDX_LMS_URL="https://learn.graviquest.com",
        OPENEDX_OIDC_CLIENT_SECRET="m" * 48,
    )
    def test_learner(self):
        mark_email_verified(self.user)
        client, callback, secret = openedx_sso.registration()
        self.assertFalse(self.user.is_staff)
        self.client.force_login(self.user)
        strategy = TestStrategy(TestStorage)
        strategy.set_settings(
            {
                "SOCIAL_AUTH_OIDC_KEY": client,
                "SOCIAL_AUTH_OIDC_SECRET": secret,
                "SOCIAL_AUTH_OIDC_OIDC_ENDPOINT": "https://graviquest.com/api/oidc",
                "SOCIAL_AUTH_OIDC_USE_PKCE": True,
                "SOCIAL_AUTH_OIDC_JWT_ALGORITHMS": ["RS256"],
            }
        )

        def transport(method, url, **kwargs):
            self.assertEqual(urlparse(url).netloc, "graviquest.com")
            req = requests.Request(
                method,
                url,
                data=kwargs.get("data"),
                headers=kwargs.get("headers"),
                auth=kwargs.get("auth"),
            ).prepare()
            if method.upper() == "POST":
                result = self.client.post(
                    urlparse(url).path,
                    dict(parse_qsl(req.body)),
                    HTTP_AUTHORIZATION=req.headers.get("Authorization", ""),
                )
            else:
                result = self.client.get(
                    urlparse(url).path,
                    HTTP_AUTHORIZATION=req.headers.get("Authorization", ""),
                )
            self.assertEqual(result.status_code, 200, urlparse(url).path)
            resp = requests.Response()
            resp.status_code = result.status_code
            resp._content = result.content
            resp.url = url
            return resp

        with (
            patch("requests.request", side_effect=transport),
            patch(
                "requests.post",
                side_effect=lambda url, **kw: transport("POST", url, **kw),
            ),
            patch(
                "requests.sessions.Session.send",
                side_effect=AssertionError("unexpected external request"),
            ),
        ):
            auth = OpenIdConnectAuth(strategy, callback)
            url = urlparse(auth.auth_url())
            response = self.client.get(url.path + "?" + url.query)
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response.url.startswith(callback + "?"))
            strategy._request_data = dict(parse_qsl(urlparse(response.url).query))
            auth = OpenIdConnectAuth(strategy, callback)
            with patch.object(
                strategy, "authenticate", side_effect=lambda **kw: kw["response"]
            ):
                claims = auth.auth_complete()
            self.assertEqual(claims["sub"], f"gravitas:{self.user.pk}")
            self.assertEqual(auth.id_token["sub"], claims["sub"])
            self.assertEqual(auth.id_token["aud"], client)
            self.assertNotIn("is_staff", claims)
            # Exact client and callback paths, one session bound to the social record.
            namespace = {
                "LMS_ROOT_URL": "https://learn.graviquest.com",
                "ENABLE_THIRD_PARTY_AUTH": True,
                "AUTHENTICATION_BACKENDS": ["existing"],
                "MIDDLEWARE": [
                    "django.contrib.auth.middleware.AuthenticationMiddleware"
                ],
                "SOCIAL_AUTH_PIPELINE": [
                    "social_core.pipeline.social_auth.social_user",
                    "common.djangoapps.third_party_auth.pipeline.associate_by_email_if_oauth",
                    "social_core.pipeline.social_auth.associate_user",
                ],
            }
            cfg = dict(
                lms_host="learn.graviquest.com",
                issuer="https://graviquest.com/api/oidc",
                client_id=client,
                secret=secret,
            )
            with self.assertRaises(ImproperlyConfigured):
                adapter.configure(
                    namespace,
                    **{**cfg, "issuer": "https://staging.graviquest.com/api/oidc"},
                )
            adapter.configure(namespace, **cfg)
            self.assertEqual(
                namespace["SOCIAL_AUTH_PIPELINE"][1], "graviquest_identity.protect_link"
            )
            self.assertEqual(namespace["AUTHENTICATION_BACKENDS"][0], "existing")
            social = SimpleNamespace(
                user_id=self.user.pk, uid=claims["sub"], provider="oidc"
            )
            with override_settings(
                SOCIAL_AUTH_OIDC_KEY=client,
                SOCIAL_AUTH_OIDC_OIDC_ENDPOINT=cfg["issuer"],
                SOCIAL_AUTH_OAUTH_SECRETS={"oidc": secret},
            ):
                # A first link is permitted only from the authenticated learner
                # Account Settings flow. The ordinary login entry cannot attach
                # a GraviQuest subject to an LMS account.
                auth.strategy.request = SimpleNamespace(user=self.user)
                with self.assertRaises(PermissionDenied):
                    adapter.protect_link(
                        auth, claims["sub"], claims, user=self.user, auth_entry="login"
                    )
                first_link = adapter.protect_link(
                    auth, claims["sub"], claims, user=self.user, auth_entry="account_settings"
                )
                self.assertEqual(
                    first_link, {"gq_verified_session": (claims["sub"], claims["sid"])}
                )
                adapter.bind_session(auth, self.user, social, **first_link)
                self.assertEqual(
                    strategy._session[adapter.SESSION],
                    [self.user.pk, claims["sub"], claims["sid"]],
                )
                with self.assertRaises(PermissionDenied):
                    adapter.protect_link(
                        auth, claims["sub"], claims, user=self.user,
                        social=SimpleNamespace(
                            user_id=self.user.pk + 1, uid=claims["sub"], provider="oidc"
                        ),
                    )
                with self.assertRaises(PermissionDenied):
                    adapter.protect_link(auth, claims["sub"], claims)
                proof = adapter.protect_link(
                    auth, claims["sub"], claims, user=self.user, social=social
                )
                adapter.bind_session(auth, self.user, social, **proof)
                request = SimpleNamespace(
                    session=strategy._session,
                    user=self.user,
                    path="/dashboard",
                    get_host=lambda: "learn.graviquest.com",
                )
                check = adapter.SessionCheck(lambda _: "ok")
                self.assertEqual(check(request), "ok")
                self.client.logout()
                with patch.object(adapter, "logout") as end:
                    self.assertEqual(check(request).status_code, 401)
                    end.assert_called_once_with(request)
