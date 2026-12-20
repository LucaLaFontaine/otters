"""
Any code written to connect to data repositories like BMS, EMISs, and other websites
"""

import base64
import os
import hashlib
import requests
import re
import urllib
from datetime import datetime, timedelta, timezone

import pandas as pd
from bs4 import BeautifulSoup

from otters.wrangle.time_tools import str2dt
from otters.wrangle.wrangler import _collect_children, resample_jool_data


def _reference_query(reference, start, end, config):
    def utc_string(value):
        ts = pd.Timestamp(value)
        if ts.tzinfo is None:
            ts = ts.tz_localize(config.get('timezone', 'UTC'), ambiguous='NaT', nonexistent='NaT')
        if pd.isna(ts):
            raise ValueError('Invalid or ambiguous local time; specify a UTC offset')
        return ts.tz_convert('UTC').strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'

    now = datetime.now(timezone.utc)
    return {'selection': [reference], 'from': utc_string(start or now - timedelta(days=365)),
            'to': utc_string(end or now)}


class JoolConnector:
    def __init__(self, USER=None, PASSWORD=None, root_url="", tenant_url="", token_url="", auth_url="", config=None):
        self.config = dict(config or {})
        user = self.config.pop('USER', None)
        password = self.config.pop('PASSWORD', None)
        self._user = USER if USER is not None else user
        self._password = PASSWORD if PASSWORD is not None else password
        endpoints = dict(root_url=root_url, tenant_url=tenant_url, token_url=token_url, auth_url=auth_url)
        self.config.update({k: v for k, v in endpoints.items() if v})

    def _resolve_credentials(self, USER=None, PASSWORD=None):
        username = USER if USER is not None else self._user or os.getenv('user')
        password = PASSWORD if PASSWORD is not None else self._password or os.getenv('password')
        if not username or not password:
            raise ValueError("JOOL requires USER/PASSWORD or the 'user'/'password' environment settings")
        return username, password

    def create_code_challenge(self) -> dict:
        """
        Create a sha256 code challenge to send as an authentification method.  

        This format was developed specifically for JOOL

        Parameters
        ----------
        None
        
        Returns
        -------
        Dict
            |challenge : The code challenge   
            |verifier : The code verifier
        """

        code_verifier = base64.urlsafe_b64encode(os.urandom(40)).decode('utf-8')
        code_verifier = re.sub('[^a-zA-Z0-9]+', '', code_verifier)
        code_verifier, len(code_verifier)

        code_challenge = hashlib.sha256(code_verifier.encode('utf-8')).digest()
        code_challenge = base64.urlsafe_b64encode(code_challenge).decode('utf-8')
        code_challenge = code_challenge.replace('=', '')
        code_challenge, len(code_challenge)

        return {"challenge":code_challenge, "verifier":code_verifier} 

    def get_bearer_auth(self, USER=None, PASSWORD=None, root_url="", tenant_url="", token_url="", auth_url="", *args, **kwargs):
        """Authenticate through the legacy JOOL form using the configured service and client."""
        username, password = self._resolve_credentials(USER, PASSWORD)
        root_url = root_url or self.config.get('root_url', '')
        tenant_url = tenant_url or self.config.get('tenant_url', '')
        token_url = token_url or self.config.get('token_url', '')
        auth_url = auth_url or self.config.get('auth_url', '')
        options = {**self.config, **kwargs}
        client_id = options.get('client_id', 'Frontend')
        code_challenge = self.create_code_challenge()

        # Deliver intent to connect to the site and collect the response
        data = {
            "client_id": client_id,
            "redirect_uri":tenant_url,
            "response_type":"code",
            "scope": options.get('scope', 'Web.Api.Display Web.Api.User offline_access openid'),
            "code_challenge": code_challenge["challenge"],
            "code_challenge_method": "S256",
            "acr_values": f"tenant:{tenant_url}",
        }

        r_auth = requests.get(root_url+auth_url, params=data)
        cookie = r_auth.headers.get('Set-Cookie')
        if not cookie:
            raise RuntimeError('JOOL login response is missing the session cookie')
        soup = BeautifulSoup(r_auth.content, features="html.parser")
        return_url = (soup.find('input', {'name': 'ReturnUrl'}) or {}).get('value')
        verificationToken = (soup.find('input', {'name': '__RequestVerificationToken'}) or {}).get('value')
        if not return_url or not verificationToken:
            raise RuntimeError('JOOL login form is missing required fields')
        return_url_encoded = requests.utils.quote(return_url, safe='')

        # Send credentials to the login form along with the return url and verification token. collect the response
        resp = requests.post(
            url=root_url+"/auth/Account/Login?ReturnUrl="+return_url_encoded,
            data={
                "Origin": tenant_url,
                "Tenant": tenant_url,
                "ReturnUrl":return_url,
                "username": username,
                "password": password,
                "__RequestVerificationToken": verificationToken,
            }, 
            headers={"Cookie": cookie},
        )
    
        redirect = resp.history[-1].headers.get('Location', '') if resp.history else ''
        query = urllib.parse.urlparse(redirect).query
        redirect_params = urllib.parse.parse_qs(query)
        if 'code' not in redirect_params:
            raise RuntimeError('JOOL login did not return an authorization code in the redirect')
        code = redirect_params['code'][0]

        resp = requests.post(
            url=root_url+token_url,
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "redirect_uri": tenant_url,
                "code": code,
                "code_verifier": code_challenge["verifier"],
            },
            allow_redirects=False
        )

        try:
            result = resp.json()
        except ValueError as exc:
            raise RuntimeError('JOOL returned an invalid token response') from exc
        bearer_auth = result.get('access_token') if isinstance(result, dict) else None
        if not bearer_auth:
            raise RuntimeError('JOOL response is missing an access token')
        return bearer_auth
    
    def data_call(self, data, bearer_auth, config=None, raw=False):
        """
        Makes a call to the jool system with 1 tag and a date range. 

        :param data: dict containing `from`, `to`, and  `tag`
        :type data: dict, required

        :param bearer_auth: string output of get_bearer_auth()
        :type bearer_auth: str, required

        :param config: The config for that site
        :type config: dict, optional

        :param raw: Set to `True` to keep all the metada for database updates. If not it will rerturn a clean version for direct analysis
        :type raw: bool, default: `False`

        :return: DataFrame
        """

        config = {**self.config, **(config or {})}
        headers = {"Authorization": f"Bearer {bearer_auth}"}
        url = config['api_url']+config['dataset']
        r = requests.post(url, json=data, headers=headers)
        if r.status_code != 200:
            raise RuntimeError(f"data_call: HTTP {r.status_code} from {url}. Response: {r.text[:1000]}")
        try:
            content = r.json()
        except Exception:
            raise RuntimeError(f"data_call: JSON decode failed from {url}. Status: {r.status_code}. Response: {r.text[:1000]}")
        rows = content['tables'][0]['rows']
        columns = content['tables'][0]['columns']
        columns = [col['reference'] for col in columns]
        df = pd.DataFrame.from_records(rows, columns=columns)
        if df.empty:
            return df
        if 'METER.REFERENCE' not in df:
            df['METER.REFERENCE'] = data['selection'][0]

        # JOOL's LOCAL_TIME_STAMP actually represents UTC. Keep both instants at DST fall-back.
        df = str2dt(df, timeCol='RAWDATA.LOCAL_TIME_STAMP', utc=True, format='ISO8601')

        df = df.loc[:, ['RAWDATA.VALUE', 'CHANNEL.REFERENCE', 'CHANNEL.CNL_DAC_UNIT', 'METER.REFERENCE']]

        if raw:
            return df
        
        return df.pivot(columns='CHANNEL.REFERENCE', values='RAWDATA.VALUE')
    
    def get_all_children(self, ref, df, recursive=False, connections=None):
        children = df.groupby('METER.REFERENCE', sort=False)['METER.PARENT_CHILD'].agg(list).to_dict()
        return _collect_children(ref, lambda parent: children.get(parent, ()), recursive, connections)

    def get_all_connections(self, ref, df, recursive=False, get_attachments=True, connections=None):
        connections = self.get_all_children(ref, df, recursive=recursive, connections=connections)
        attached = connections.setdefault('attached', [])
        if get_attachments:
            refs = df.loc[df['METER.REFERENCE'] == ref, 'METER.ATTACHED_SYSTEM'].dropna().unique()
            attached.extend(item for item in refs if item not in attached)
        return connections

    resample_jool_data = staticmethod(resample_jool_data)
    
    def get_reference_data(self, reference, start_date=None, end_date=None, config=None):
        """Fetch raw readings in UTC. Per-call settings override the instance configuration."""
        config = {**self.config, **(config or {})}
        if not config:
            raise ValueError('No JOOL configuration has been set')
        data = _reference_query(reference, start_date, end_date, config)
        bearer_auth = self.get_bearer_auth(**config)
        return self.data_call(data, bearer_auth, config, True)


class JoolConnectorV2(JoolConnector):
    """
    Version 2 of the JoolConnector designed for the new federated OIDC login flow.

    The JOOL platform moved from a server-rendered ASP.NET login form to a federated
    architecture: IdentityServer (api-auth host) delegates authentication to Keycloak
    (external IdP). The old ``get_bearer_auth`` scraped ``__RequestVerificationToken``
    and ``ReturnUrl`` from the IdentityServer HTML form, which no longer exists.

    This class preserves the same public interface (``get_bearer_auth``, ``data_call``,
    ``get_reference_data``) so that callers in ``otters.model.jool_data`` and elsewhere
    can switch from ``JoolConnector`` to ``JoolConnectorV2`` with no other changes.

    Auth strategy (in order of preference):
        1. Cached access token that has not yet expired.
        2. Refresh-token exchange (avoids a full re-login).
        3. Resource Owner Password Credentials (ROPC) grant — a single token-endpoint
           POST, no browser-form scraping required.
        4. Full Authorization Code + PKCE flow following the IdentityServer → Keycloak
           redirect chain with ``requests.Session`` (browser-equivalent, resilient to
           Keycloak form field name changes).
    """

    def __init__(self, USER=None, PASSWORD=None, root_url="", tenant_url="", token_url="", auth_url="", config=None):
        super().__init__(USER=USER, PASSWORD=PASSWORD, root_url=root_url, tenant_url=tenant_url, token_url=token_url, auth_url=auth_url, config=config)
        self._access_token = None
        self._token_expiry = None
        self.refresh_token = None
        self._auth_context = None

    def _store_tokens(self, token_response):
        """Cache access token, refresh token, and expiry from a token-endpoint JSON response."""
        self._access_token = token_response.get('access_token')
        expires_in = token_response.get('expires_in', 3600)
        self._token_expiry = datetime.now() + timedelta(seconds=expires_in)
        if 'refresh_token' in token_response:
            self.refresh_token = token_response['refresh_token']

    def _token_is_valid(self):
        """True if a cached access token exists and has more than 60s of life left."""
        return (
            self._access_token is not None
            and self._token_expiry is not None
            and datetime.now() < self._token_expiry - timedelta(seconds=60)
        )

    def refresh_bearer_auth(self, root_url="", token_url="", refresh_token=None, client_id=None):
        """
        Exchange a refresh token for a new access token.

        :param root_url: Base URL of the IdentityServer (e.g. ``https://...api-auth...``).
        :param token_url: Token endpoint path (default ``/token``).
        :param refresh_token: A refresh token string. If omitted, uses ``self.refresh_token``.
        :return: New access token string.
        :raises RuntimeError: If no refresh token is available or the exchange fails.
        """
        root_url = root_url or self.config.get('root_url', '')
        token_url = token_url or self.config.get('token_url') or '/token'
        client_id = client_id or self.config.get('client_id', 'frontend')
        if refresh_token is None and self._auth_context and self._auth_context[:3] != (root_url, token_url, client_id):
            raise RuntimeError('JOOL refresh requires the original service and client')
        rt = refresh_token if refresh_token is not None else self.refresh_token
        if not rt:
            raise RuntimeError("No refresh token available — call get_bearer_auth() first.")

        resp = requests.post(
            url=root_url + token_url,
            data={
                "grant_type": "refresh_token",
                "client_id": client_id,
                "refresh_token": rt,
            },
        )
        if resp.status_code != 200 or 'access_token' not in resp.json():
            self.refresh_token = None
            raise RuntimeError(f"JOOL token refresh failed: HTTP {resp.status_code}")

        self._store_tokens(resp.json())
        return self._access_token

    def get_bearer_auth(self, USER=None, PASSWORD=None, root_url="", tenant_url="", token_url="", auth_url="", *args, **kwargs):
        """
        Get a bearer access token from the JOOL/Keycloak OIDC login flow.

        Use a matching cached token, refresh when available, then the existing
        Keycloak direct grant and Authorization Code + PKCE fallback.

        Parameters
        ----------
        USER : str, optional
            Username. Falls back to ``os.getenv('user')``.
        PASSWORD : str, optional
            Password. Falls back to ``os.getenv('password')``.
        root_url : str
            OIDC provider base URL (e.g. Keycloak openid-connect base
            ``https://auth.prod.emm.metronlab.tech/auth/realms/PublinergieCanada/protocol/openid-connect``).
        tenant_url : str
            Tenant / redirect URI (e.g. ``https://publinergie-ca.jool.energy``).
        token_url : str
            Token endpoint path (e.g. ``/token``).
        auth_url : str
            Authorize endpoint path (e.g. ``/auth``).
        client_id : str, optional
            OIDC client_id (default ``frontend``).
        scope : str, optional
            OIDC scope (default ``openid offline_access``).

        Returns
        -------
        str
            The bearer access token.
        """
        username, password = self._resolve_credentials(USER, PASSWORD)
        options = {**self.config, **kwargs}
        root_url = root_url or options.get('root_url', '')
        tenant_url = tenant_url or options.get('tenant_url', '')
        token_url = token_url or options.get('token_url') or '/token'
        auth_url = auth_url or options.get('auth_url') or '/auth'
        client_id = options.get('client_id', 'frontend')
        scope = options.get('scope', 'openid offline_access')
        if not root_url:
            raise ValueError('JOOL authentication requires a configured root_url')

        # Do not reuse access or refresh tokens across services, clients or identities.
        context = (root_url, token_url, client_id, tenant_url, auth_url, options.get('api_url'), username, scope)
        if context != self._auth_context:
            self._access_token = self.refresh_token = None
            self._auth_context = context
        if self._token_is_valid():
            return self._access_token
        if self.refresh_token:
            try:
                return self.refresh_bearer_auth(root_url, token_url, client_id=client_id)
            except RuntimeError:
                pass

        errors = []

        # Strategy 1: Keycloak Direct Access Grant (ROPC against Keycloak's token endpoint)
        token, kc_err = self._get_bearer_keycloak_ropec(username, password, root_url + token_url, client_id, scope)
        if token:
            return token
        if kc_err:
            errors.append(f"KeycloakROPC: {kc_err}")

        # Strategy 2: Full Authorization Code + PKCE (browser-equivalent redirect chain)
        token, authcode_err = self._get_bearer_auth_code(username, password, root_url, tenant_url, token_url, auth_url, client_id, scope)
        if token:
            return token
        if authcode_err:
            errors.append(f"AuthCode: {authcode_err}")

        raise RuntimeError(
            "All authentication strategies failed. Check credentials, config URLs, and network access.\n"
            + "\n".join(f"  - {e}" for e in errors)
        )

    def _get_bearer_keycloak_ropec(self, username, password, keycloak_token_url, client_id, scope):
        """
        Attempt Keycloak Direct Access Grant (ROPC) against Keycloak's token endpoint.

        Returns (token, error_str).
        """
        try:
            resp = requests.post(
                url=keycloak_token_url,
                data={
                    "grant_type": "password",
                    "client_id": client_id,
                    "username": username,
                    "password": password,
                    "scope": scope,
                },
            )
            if resp.status_code == 200 and 'access_token' in resp.json():
                self._store_tokens(resp.json())
                return self._access_token, None
            return None, f"HTTP {resp.status_code} from {keycloak_token_url}: {resp.text[:500]}"
        except requests.RequestException as e:
            return None, f"RequestException: {e}"

    def _get_bearer_auth_code(self, username, password, root_url, tenant_url, token_url, auth_url, client_id="frontend", scope="openid offline_access"):
        """
        Full Authorization Code + PKCE flow through Keycloak's login page.
        Uses ``requests.Session`` to maintain cookies across the redirect chain.

        Returns (access_token, error_str).
        """
        session = requests.Session()
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36",
        })

        code_challenge = self.create_code_challenge()

        auth_params = {
            "client_id": client_id,
            "redirect_uri": tenant_url,
            "response_type": "code",
            "scope": scope,
            "code_challenge": code_challenge["challenge"],
            "code_challenge_method": "S256",
        }

        # Follow the redirect chain: Keycloak authorize → login page (HTML form)
        try:
            r_auth = session.get(root_url + auth_url, params=auth_params, allow_redirects=True)
        except requests.RequestException as e:
            return None, f"GET {root_url + auth_url} failed: {e}"

        # Parse the final login form (Keycloak or IdentityServer, depending on redirect chain).
        soup = BeautifulSoup(r_auth.content, features="html.parser")

        # Keycloak pages often have multiple <form> elements (language selector, SSO, etc.).
        # Find the one that has username/password inputs — that's the login form.
        forms = soup.find_all("form")
        if not forms:
            # Dump full page HTML for diagnostics — the form might be in a <template> or JS-rendered
            page_html = r_auth.text[:8000]
            return None, f"No <form> found at {r_auth.url} (status {r_auth.status_code}, content-type {r_auth.headers.get('content-type','?')}, len {len(r_auth.content)}). Page HTML:\n{page_html}"

        form = None
        for f in forms:
            if f.find("input", {"name": "username"}) or f.find("input", {"type": "password"}):
                form = f
                break
        if not form:
            # Fallback: last form on the page (login form is usually last in Keycloak)
            form = forms[-1]

        action = form.get("action")
        if not action:
            return None, f"Login <form> at {r_auth.url} has no action attribute. Forms found: {len(forms)}"
        # Resolve relative action URLs against the page we landed on
        login_post_url = urllib.parse.urljoin(r_auth.url, action)

        # Collect ALL named inputs and buttons (no type filter — hidden inputs may lack type attr)
        form_data = {}
        for inp in form.find_all("input"):
            name = inp.get("name")
            if name:
                form_data[name] = inp.get("value", "")
        # Also collect <button> elements with name attributes (Keycloak submit button)
        for btn in form.find_all("button"):
            name = btn.get("name")
            if name:
                form_data[name] = btn.get("value", "")

        # Detect the username field — Keycloak themes may use "username", "email", etc.
        username_field = None
        for inp in form.find_all("input"):
            name = inp.get("name")
            if not name:
                continue
            inp_type = inp.get("type", "").lower()
            if name in ("username", "email") or (inp_type == "text" and "password" not in name):
                username_field = name
                break
        if not username_field:
            username_field = "username"

        # Check if this form has a password input (single-step) or not (two-step: username first)
        has_password_input = form.find("input", {"type": "password"}) is not None or "password" in form_data

        form_data[username_field] = username
        if has_password_input:
            form_data["password"] = password
        # Keycloak requires the submit button field to be present in the POST body
        if "login" not in form_data:
            form_data["login"] = ""

        # Debug info for diagnostics (mask password)
        debug_fields = {k: (v if k != "password" else "***") for k, v in form_data.items()}
        form_html = str(form)[:5000]
        debug_info = (
            f"POST to {login_post_url} with fields: {sorted(debug_fields.keys())}, values: {debug_fields}\n"
            f"Form HTML:\n{form_html}"
        )

        # Submit credentials to Keycloak's login form
        try:
            resp = session.post(login_post_url, data=form_data, allow_redirects=True)
        except requests.RequestException as e:
            return None, f"POST {login_post_url} failed: {e}"

        # Two-step login: if the first form had no password input, the response should
        # contain a second form with a password field. Parse and submit it.
        if not has_password_input:
            resp_soup = BeautifulSoup(resp.content, features="html.parser")
            resp_forms = resp_soup.find_all("form")
            pw_form = None
            for f in resp_forms:
                if f.find("input", {"type": "password"}) or f.find("input", {"name": "password"}):
                    pw_form = f
                    break
            if not pw_form:
                # No password form found — could be a login error or unexpected response
                pw_debug = f"Step 2: No password form found. Forms: {len(resp_forms)}, status: {resp.status_code}, URL: {resp.url}"
                if resp_forms:
                    pw_debug += f"\nFirst form HTML: {str(resp_forms[0])[:3000]}"
                return None, f"{debug_info}\n{pw_debug}"

            pw_action = pw_form.get("action")
            if not pw_action:
                return None, f"{debug_info}\nStep 2: Password form has no action attribute"
            pw_post_url = urllib.parse.urljoin(resp.url, pw_action)

            # Collect all inputs from the password form
            pw_data = {}
            for inp in pw_form.find_all("input"):
                name = inp.get("name")
                if name:
                    pw_data[name] = inp.get("value", "")
            for btn in pw_form.find_all("button"):
                name = btn.get("name")
                if name:
                    pw_data[name] = btn.get("value", "")
            pw_data["password"] = password
            # Also send username in step 2 — some Keycloak flows expect it even if not in the form
            if username_field and username_field not in pw_data:
                pw_data[username_field] = username
            if "login" not in pw_data:
                pw_data["login"] = ""

            pw_debug_fields = {k: (v if k != "password" else "***") for k, v in pw_data.items()}
            pw_form_html = str(pw_form)[:5000]
            debug_info += (
                f"\nStep 2 POST to {pw_post_url} with fields: {sorted(pw_debug_fields.keys())}, values: {pw_debug_fields}"
                f"\nStep 2 Form HTML:\n{pw_form_html}"
            )

            try:
                resp = session.post(pw_post_url, data=pw_data, allow_redirects=True)
            except requests.RequestException as e:
                return None, f"{debug_info}\nStep 2 POST {pw_post_url} failed: {e}"

            # Check for Keycloak error messages in the response (e.g. "Invalid username or password")
            err_soup = BeautifulSoup(resp.content, features="html.parser")
            error_divs = err_soup.find_all("div", class_=lambda c: c and "red" in c.lower())
            error_msgs = [d.get_text(strip=True) for d in error_divs if d.get_text(strip=True)]
            if error_msgs:
                debug_info += f"\nKeycloak error messages: {error_msgs}"

        # Follow the response chain: HTTP redirects + auto-submitting forms (form_post mode)
        code, err = self._follow_response_chain(session, resp)
        if not code:
            return None, f"{debug_info}\n{err}"

        # Exchange the authorization code for tokens at the token endpoint.
        try:
            token_resp = requests.post(
                url=root_url + token_url,
                data={
                    "grant_type": "authorization_code",
                    "client_id": client_id,
                    "redirect_uri": tenant_url,
                    "code": code,
                    "code_verifier": code_challenge["verifier"],
                },
                allow_redirects=False,
            )
        except requests.RequestException as e:
            return None, f"Token exchange POST {root_url + token_url} failed: {e}"

        if token_resp.status_code == 200 and 'access_token' in token_resp.json():
            self._store_tokens(token_resp.json())
            return self._access_token, None
        return None, f"Token exchange returned HTTP {token_resp.status_code}: {token_resp.text[:500]}"

    def _follow_response_chain(self, session, resp, max_hops=10):
        """
        Follow HTTP redirects AND auto-submitting HTML forms (Keycloak form_post
        response mode) until we find an authorization code or exhaust all hops.

        Keycloak returns a 200 HTML page with an auto-submitting <form> that POSTs
        ``code``/``state``/``iss``/``session_state`` to IdentityServer's signin endpoint.
        ``requests`` doesn't execute JavaScript, so we detect and submit these forms
        manually to continue the redirect chain.

        Returns (code, error_str).
        """
        visited = set()
        hop_log = []

        for hop in range(max_hops):
            # 1. Check if code is in the current URL or any redirect Location headers
            code = self._extract_auth_code(resp)
            if code:
                return code, None

            # 2. Check if the response body contains an auto-submitting form
            #    (form_post response mode: Keycloak → IdentityServer signin endpoint)
            form_found = False
            if resp.status_code == 200 and 'text/html' in resp.headers.get('content-type', ''):
                soup = BeautifulSoup(resp.content, features="html.parser")
                form = soup.find("form")
                if form and form.get("action"):
                    action = urllib.parse.urljoin(resp.url, form.get("action"))
                    form_data = {}
                    for inp in form.find_all("input"):
                        name = inp.get("name")
                        if name:
                            form_data[name] = inp.get("value", "")

                    # Only auto-submit OIDC form_post responses:
                    # must contain 'code' field and at least one other OIDC field
                    oidc_fields = {'code', 'state', 'iss', 'session_state'}
                    if form_data and 'code' in form_data and (oidc_fields & set(form_data.keys())):
                        if action in visited:
                            hop_log.append(f"hop {hop}: LOOP DETECTED — already submitted to {action}")
                            return None, "Loop detected in redirect/form chain:\n" + "\n".join(hop_log)
                        visited.add(action)
                        hop_log.append(f"hop {hop}: auto-submitting form to {action} (fields: {sorted(form_data.keys())})")
                        try:
                            resp = session.post(action, data=form_data, allow_redirects=True)
                            continue
                        except requests.RequestException as e:
                            return None, f"Auto-submit POST to {action} failed: {e}\n" + "\n".join(hop_log)
                    else:
                        hop_log.append(f"hop {hop}: form at {resp.url} skipped (not OIDC form_post: fields={sorted(form_data.keys())})")
                        form_found = True

            # 3. No code found and no qualifying auto-submit form — capture diagnostics
            body_snippet = resp.text[:3000] if hasattr(resp, 'text') else "<no body>"
            hop_log.append(f"hop {hop}: url={resp.url}, status={resp.status_code}, form_found={form_found}")
            return None, (
                f"No 'code' found after {hop+1} hops.\n"
                + "\n".join(hop_log)
                + f"\nLast URL: {resp.url}, status: {resp.status_code}. "
                f"Body: {body_snippet}"
            )

        return None, f"Exceeded {max_hops} hops following redirect/form chain:\n" + "\n".join(hop_log)

    def _extract_auth_code(self, resp):
        """
        Extract the ``code`` query parameter from a redirect response.

        Checks the final response URL and every ``Location`` header in the redirect
        history, since the code may appear in any hop.
        """
        candidates = []
        if resp.url:
            candidates.append(resp.url)
        for r in resp.history:
            loc = r.headers.get('Location')
            if loc:
                candidates.append(loc)

        for url in candidates:
            parsed = urllib.parse.urlparse(url)
            params = urllib.parse.parse_qs(parsed.query)
            if 'code' in params:
                return params['code'][0]
        return None
