"""Used by the scripts that talk to the API. Logs in and stays logged in."""

import getpass
import sys

import httpx


class StayLoggedIn(httpx.Auth):
    """Gets new tokens when the access token ends after 15 minutes."""

    requires_response_body = True

    def __init__(self, url: str, tokens: dict):
        self.url, self.tokens = url, tokens

    def auth_flow(self, request):
        request.headers["Authorization"] = f"Bearer {self.tokens['access_token']}"
        response = yield request
        if response.status_code == 401:
            body = {"refresh_token": self.tokens["refresh_token"]}
            answer = yield httpx.Request("POST", f"{self.url}/auth/refresh", json=body)
            if answer.is_success:
                self.tokens = answer.json()
                token = self.tokens["access_token"]
                request.headers["Authorization"] = f"Bearer {token}"
                yield request


def log_in(server: str, email: str | None) -> httpx.Client:
    email = email or input("Email: ")
    password = getpass.getpass("Password (not shown while you type): ")
    url = f"{server}/api/v1"
    r = httpx.post(
        f"{url}/auth/login", json={"email": email, "password": password}, timeout=60
    )
    if r.is_error:
        sys.exit(f"Error {r.status_code}: {r.text}")
    return httpx.Client(base_url=url, timeout=60, auth=StayLoggedIn(url, r.json()))
