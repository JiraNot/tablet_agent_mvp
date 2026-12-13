# Account login on Windows / WSL

Enable account mode on a test Bridge before migrating an existing workspace. Keep the Bridge listening on 127.0.0.1 and route HTTPS through the existing tunnel.

1. Install the optional Python dependency with `python -m pip install -r bridge/requirements-oidc.txt` in the Python environment that runs the Bridge.
2. Register a confidential OpenID Connect Web client. This version uses Authorization Code, PKCE S256, `client_secret_basic`, and RS256 ID tokens. Register exactly `https://<workspace-host>/auth/callback`. Supply the issuer and client configuration through the WSL service environment.
3. Add the exact provider subjects of trusted operators to the allowlist. The current Bridge shares one workspace. An invited user can execute commands and access its projects, so invite only people trusted with that workspace.
4. Build Android with `./gradlew :app:assembleDebug -PomnidevAccountHost=<workspace-host>`. Set the server-side Android fingerprint list to the SHA-256 **public signing certificate** fingerprints of your distributable APK. Check the asset links endpoint from the open internet and verify Android associates the hostname with package `com.tabletagent.local`. Then save the HTTPS Bridge URL in Android Settings and select **Sign in to OmniDev**.
5. For Live Preview, route a second HTTPS hostname on the same site to the Bridge. Preserve the original HTTP Host through the tunnel. The preview hostname accepts scoped preview requests only. Configure any outer proxy to allow the browser to reach the login and App Links endpoints. If Cloudflare Access protects the workspace, its login requirements still apply at the edge.

| Server setting | Purpose |
| --- | --- |
| `TABLET_OIDC_ISSUER` | Issuer from the provider discovery document |
| `TABLET_OIDC_ORIGIN` | Public HTTPS workspace origin, without a trailing slash |
| `TABLET_OIDC_CLIENT_ID` and `TABLET_OIDC_CLIENT_SECRET` | Confidential client registration values. Supply the secret through your service configuration |
| `TABLET_OIDC_SUBJECTS` | Comma-separated exact provider subject IDs |
| `TABLET_ANDROID_CERT_FINGERPRINTS` | Comma-separated public SHA-256 signing certificate fingerprints, with colon-separated bytes |
| `TABLET_PREVIEW_ORIGIN` | Separate HTTPS origin, for example a sibling subdomain served by the same tunnel |

Without OIDC configuration the existing Device Token flow works. Once OIDC is enabled, legacy shared token and legacy preview cookies no longer grant access.

## GitHub Push

Register a GitHub App with **Contents: read and write**, install it only on the intended existing repositories, and supply the following server settings through the WSL service. The workspace **Account → Connect GitHub** link opens the app installation page. The Bridge uses the operator-configured installation ID and repo allowlist.

- `TABLET_GITHUB_APP_SLUG` and `TABLET_GITHUB_APP_ID`
- `TABLET_GITHUB_APP_INSTALLATION_ID`
- `TABLET_GITHUB_APP_PRIVATE_KEY` supplied by secure service configuration
- `TABLET_GITHUB_APP_REPOSITORIES` as a JSON map from `owner/repo` to its numeric repository ID

Push from the workspace Git panel. The Bridge requests a separate installation token scoped to the selected repository. GitHub branch protections still apply. This configuration applies to the Bridge push endpoint. Shell `git push` uses its Git credential helper.

## Acceptance before rollout

Sign in on a browser and an installed Android build against the test hostname with the same invited user. Verify the same project, the preview, and session revocation for one device. Try an uninvited account and an expired sign-in. Push a branch to one permitted test repository and confirm a second repository is rejected.
