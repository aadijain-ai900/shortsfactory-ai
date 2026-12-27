#!/usr/bin/env python3
"""Interactive helper to mint a YouTube Data API v3 OAuth refresh token for cloud env vars.

NOTE: Run this ONCE on a local machine with a browser (NEVER commit client_secrets.json or token.json).
Copy the printed JSON string into Antigravity Project Settings > Environment / GitHub Actions Secrets
as YOUTUBE_TOKEN_JSON.
"""

from __future__ import annotations

import argparse
import sys

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate YouTube OAuth token JSON for env var storage.")
    parser.add_argument(
        "--client-secrets",
        required=True,
        help="Path to downloaded Google Cloud OAuth Desktop App client_secrets.json (outside git repo!).",
    )
    args = parser.parse_args()

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print("Install dependencies first: python3 -m pip install -r requirements.txt", file=sys.stderr)
        return 1

    flow = InstalledAppFlow.from_client_secrets_file(args.client_secrets, scopes=SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    print("\nCopy the JSON below into secret env var YOUTUBE_TOKEN_JSON (DO NOT commit to git):\n")
    print(creds.to_json())
    print("\nAnd delete any local client_secrets.json copy inside this repo if present.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
