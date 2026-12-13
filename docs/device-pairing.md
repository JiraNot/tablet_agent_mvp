# Device pairing on an existing Cloudflare Tunnel

1. Test against an isolated Bridge before switching your active workspace. When switching, keep the current Cloudflare Tunnel route to `127.0.0.1:8765` and set `TABLET_PAIRING_ORIGIN` on the WSL Bridge service to its current public HTTPS URL without a trailing slash. Pairing and OIDC are alternative Bridge login modes. Using pairing preserves the current Cloudflare Access policy and existing Android Access headers.
2. In the WSL terminal of the Bridge operator, run `python3 bridge/pairing.py`. It uses the running Bridge's data directory and pairing origin from `TABLET_AGENT_HOME` and `TABLET_PAIRING_ORIGIN`. Pass `--home` and `--origin` if your terminal uses different values. Read its output locally and enter the code only in OmniDev. The code is valid once for five minutes.
3. On a browser open the existing Bridge HTTPS URL and choose **Pair device**. In Android Settings save the same **Remote Bridge URL**, then open **Sign in to OmniDev → Pair device**. Keep any Cloudflare Access configuration already used by the APK.
4. Use **Account → Add device** on an authorized device for the next browser or tablet. Under **Account** you can sign out another device. Sessions expire after 30 days. If all devices expire, issue a fresh code from WSL.

No external identity provider or Android App Link hostname is required for pairing. Each paired device has operator access to the shared workspace, including terminal and project tools. Local Bridge connections remain loopback-only and remote pairing is intended for the existing TLS route.

If a temporary tunnel URL changes, update the configured origin and pair devices at the new URL. Existing pairing sessions are bound to their original HTTPS origin.

For account-mode Live Preview, configure the separate preview hostname described in [Account login](account-login.md). GitHub repository permissions continue to be configured separately through the GitHub App.
